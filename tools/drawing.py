"""Рисованные кадры: описание сцены превращается в SVG."""
from __future__ import annotations

import argparse
import base64
import hashlib
import random
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Callable
from xml.sax.saxutils import escape

FRAME_W, FRAME_H = 1920, 1080
LIBRARY = Path("assets/drawing")
CHROME_APP = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
CHROME_TIMEOUT_SEC = 120
COLOR = re.compile(r"#[0-9a-fA-F]{3,8}")
INK = "#1b1712"
PAPER = "#f5efe0"
SCARF = "#e0a92e"
HERO_TUNIC = "#7d9a5b"
BELT = "#5a3a24"

HEAD_Y, HEAD_R = -330, 105
SHOULDER = (0, -205)
HIP = (0, -110)
BUBBLE_SIZE = 54
BOARD_SIZE = 62
BOARD_TITLE_RATIO = 1.22
TEXT_PADDING = 20
FRAME_EDGE_SHARE = 0.10  # столько ширины фигуры может уйти за край кадра
SHEET_COLUMNS, SHEET_ROWS, SHEET_W, SHEET_H, SHEET_LABEL_PX = 4, 3, 480, 270, 28
PANEL_TOP, PANEL_BOTTOM, PANEL_MARGIN, PANEL_GAP = 120, 1020, 40, 40

ARMS = {
    "down": ((-45, -150), (-58, -92)),
    "up": ((-130, -255), (-168, -345)),
    "shrug": ((-88, -168), (-132, -228)),
    "hips": ((-85, -165), (-26, -122)),
    "front": ((-62, -150), (-8, -168)),
    "reach": ((-80, -215), (-168, -255)),
    "reachup": ((-72, -268), (-150, -372)),
    "onknee_l": ((48, -150), (92, -95)),
    "onknee_r": ((-22, -140), (-68, -92)),
}
LEGS = {
    "stand": [((-22, -55), (-40, 0)), ((22, -55), (40, 0))],
    "walk": [((-30, -55), (-78, -4)), ((34, -60), (62, 0))],
    "run": [((-52, -62), (-120, -30)), ((60, -72), (84, 0))],
    "sit": [],
}
MOODS = ("neutral", "shock", "sad", "happy", "smug")
HATS = ("crown", "helmet", "hood", "cap")
ITEM_KINDS = ("hero", "person", "crowd", "prop", "bubble", "board", "svg")

CROWD_ROWS = ((710, .34, 15), (790, .44, 12), (880, .56, 10), (985, .72, 8))
CROWD_TUNICS = ("#b5533c", "#3f6b8f", "#6b8e4e", "#c49a3a", "#7c5a99", "#6d4c33", "#a3a3a3")
CROWD_HATS = (None, None, "hood", "cap", "helmet")


def _attr(value) -> str:
    return escape(str(value), {'"': "&quot;"})


def _need(value, allowed, what: str):
    if value not in allowed:
        raise ValueError(f"неизвестно: {what} {value!r}")
    return value


def _poly(pts, w=13, col=INK) -> str:
    p = " ".join(f"{x},{y}" for x, y in pts)
    return f'<polyline points="{p}" fill="none" stroke="{col}" stroke-width="{w}"/>'


def _face(mood: str, hero: bool, look) -> str:
    lx, ly = look
    e = []
    if hero:
        for ex in (-40, 40):
            e.append(f'<circle cx="{ex}" cy="{HEAD_Y-8}" r="35" fill="#fff" stroke="{INK}" stroke-width="7"/>')
        e.append(_poly([(-6, HEAD_Y-8), (6, HEAD_Y-8)], 7))
    pupil = 6 if mood == "shock" else 11
    for ex in (-40, 40):
        e.append(f'<circle cx="{ex+lx}" cy="{HEAD_Y-8+ly}" r="{pupil}" fill="{INK}"/>')
    my = HEAD_Y + 55
    if mood == "shock":
        e.append(f'<ellipse cx="0" cy="{my+5}" rx="24" ry="32" fill="#7a2b23" stroke="{INK}" stroke-width="7"/>')
    elif mood == "sad":
        e.append(f'<path d="M-30 {my+12}q30-30 60 0" fill="none" stroke="{INK}" stroke-width="8"/>')
        e.append(_poly([(-68, HEAD_Y-48), (-20, HEAD_Y-62)], 8))
        e.append(_poly([(68, HEAD_Y-48), (20, HEAD_Y-62)], 8))
    elif mood == "happy":
        e.append(f'<path d="M-44 {my-8}q44 52 88 0z" fill="#7a2b23" stroke="{INK}" stroke-width="7"/>')
    elif mood == "smug":
        e.append(f'<path d="M-34 {my}q40 24 70-14" fill="none" stroke="{INK}" stroke-width="8"/>')
        e.append(_poly([(-72, HEAD_Y-42), (-14, HEAD_Y-28)], 9))
        e.append(_poly([(72, HEAD_Y-42), (14, HEAD_Y-28)], 9))
    else:
        e.append(_poly([(-22, my+2), (24, my+2)], 8))
    return "".join(e)


def _hat(kind: str) -> str:
    t = HEAD_Y - HEAD_R
    s = f'stroke="{INK}" stroke-width="8"'
    if kind == "crown":
        return f'<path d="M-70 {t+28}l-14-70 42 34 42-54 42 54 42-34-14 70z" fill="#e8b92f" {s}/>'
    if kind == "helmet":
        return (f'<path d="M-108 {t+78}c0-110 216-110 216 0z" fill="#a9afb5" {s}/>'
                f'<path d="M-9 {t+78}h18v52h-18z" fill="#a9afb5" {s}/>')
    if kind == "hood":
        return (f'<path d="M-118 {HEAD_Y+40}c-20-190 256-190 236 0-30-60-40-110-118-112-78 2-88 52-118 112z" '
                f'fill="#6d4c33" {s}/>')
    return (f'<path d="M-100 {t+52}c10-90 190-90 200 0z" fill="#3f6b8f" {s}/>'
            f'<path d="M60 {t+20}l80-30-30 62z" fill="#d94a3a" {s}/>')


def _figure(item: dict, hero: bool) -> str:
    arms = item.get("arms") or ("down", "down")
    legs = _need(item.get("legs", "stand"), LEGS, "поза ног")
    mood = _need(item.get("mood", "neutral"), MOODS, "настроение")
    tunic, hat = item.get("tunic") or (HERO_TUNIC if hero else None), item.get("hat")
    g = ['<ellipse class="shadow" cx="0" cy="6" rx="86" ry="15" fill="#2a2018" opacity=".3"/>']
    if legs == "sit":
        g.append(_poly([SHOULDER, (0, -70), (98, -80), (108, 0), (140, 0)]))
        g.append(_poly([(0, -70), (64, -66), (72, 0), (104, 0)]))
    else:
        g.append(_poly([SHOULDER, HIP]))
        for knee, foot in LEGS[legs]:
            toe = 28 if foot[0] >= 0 else -28
            g.append(_poly([HIP, knee, foot, (foot[0]+toe, foot[1])]))
    if tunic:
        g.append(f'<path d="M-44-226h88l40 170c-30 16-138 16-168 0z" fill="{_attr(tunic)}" stroke="{INK}" stroke-width="7"/>'
                 '<path d="M6-224l28 168c18-2 32-6 50-12l-40-156z" fill="#000" opacity=".16"/>'
                 f'<path d="M-62-130q62 18 124 0" fill="none" stroke="{BELT}" stroke-width="12"/>'
                 f'<rect x="-11" y="-132" width="22" height="20" fill="#d8b24a" stroke="{INK}" stroke-width="3"/>')
    for side, name in zip((1, -1), arms):
        (ex, ey), (hx, hy) = ARMS[_need(name, ARMS, "поза руки")]
        g.append(_poly([SHOULDER, (ex * side, ey), (hx * side, hy)]))
        g.append(f'<circle cx="{hx * side}" cy="{hy}" r="15" fill="{INK}"/>')
    g.append(f'<circle cx="0" cy="{HEAD_Y}" r="{HEAD_R}" fill="#fff" stroke="{INK}" stroke-width="10"/>')
    g.append(f'<path d="M40 {HEAD_Y-100}a105 105 0 0 1 8 196c56-30 64-140-8-196z" fill="#c9c2b6" opacity=".55"/>')
    g.append(_face(mood, hero, item.get("look") or (0, 0)))
    if hero:
        g.append(f'<path d="M-82 -240c44 28 120 28 164 0l8 42c-54 28-126 26-178 0z" fill="{SCARF}" '
                 f'stroke="{INK}" stroke-width="8"/>')
        g.append(f'<path d="M-62 -204l-30 70 48-10 20-54z" fill="{SCARF}" stroke="{INK}" stroke-width="8"/>')
    if hat:
        g.append(_hat(_need(hat, HATS, "шапка")))
    scale = item.get("scale", 1)
    sx = -scale if item.get("flip") else scale
    return f'<g transform="translate({item["x"]} {item["y"]}) scale({sx} {scale})">{"".join(g)}</g>'


def _crowd(item: dict) -> str:
    rnd = random.Random(item.get("seed", 1))
    rows = CROWD_ROWS[:max(1, min(int(item.get("rows", 3)), len(CROWD_ROWS)))]
    gap = item.get("gap")
    people = []
    for row, (y, scale, count) in enumerate(rows):
        for i in range(count):
            x = (i + .5) * FRAME_W / count + rnd.randint(-40, 40)
            person = {"x": round(x), "y": y, "scale": scale,
                      "arms": (rnd.choice(("reachup", "up", "down")), rnd.choice(("up", "down"))),
                      "mood": rnd.choice(("shock", "shock", "sad", "neutral")), "tunic": rnd.choice(CROWD_TUNICS),
                      "hat": rnd.choice(CROWD_HATS), "flip": x > FRAME_W / 2, "look": (rnd.randint(-8, 0), -9)}
            if not (gap and row == len(rows) - 1 and gap[0] < x < gap[1]):
                people.append(_figure(person, False))
    return "".join(people)


def _text(x, y, size, value, anchor="middle", fill=None) -> str:
    color = f' fill="{_attr(fill)}"' if fill else ""
    return f'<text x="{x}" y="{y}" font-size="{size}" text-anchor="{anchor}"{color}>{escape(str(value))}</text>'


def _bubble(item: dict) -> tuple[str, str]:
    x, y, w, h = item["x"], item["y"], item["w"], item["h"]
    tx, ty = item["tip"]
    lines = item.get("lines") or []
    size = item.get("size", BUBBLE_SIZE)
    left, right = x + w * .35, x + w * .55
    shape = (f'<path d="M{left} {y+h-4}L{tx} {ty}L{right} {y+h-4}z" fill="#fff" stroke="{INK}" stroke-width="7"/>'
             f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="34" fill="#fff" stroke="{INK}" stroke-width="7"/>'
             f'<path d="M{left+6} {y+h-5}H{right-6}" stroke="#fff" stroke-width="10"/>')
    text = "".join(_text(x + w / 2, y + h / 2 + size * .35 + (i - (len(lines) - 1) / 2) * size * 1.22, size, line)
                   for i, line in enumerate(lines))
    return shape, text


def _board(item: dict) -> tuple[str, str]:
    x, y, w, h = item["x"], item["y"], item["w"], item["h"]
    size = item.get("size", BOARD_SIZE)
    title_size = round(size * BOARD_TITLE_RATIO)
    shape = f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="30" fill="#ecd9ac" stroke="{INK}" stroke-width="9"/>'
    text = _text(x + w / 2, y + title_size * 1.4, title_size, item.get("title", ""))
    for i, row in enumerate(item.get("rows") or []):
        line_y = y + title_size * 1.4 + size * 2.1 + i * size * 1.9
        text += _text(x + 60, line_y, size, row[0], "start")
        if len(row) > 1:
            text += _text(x + w - 60, line_y, size, row[1], "end", row[2] if len(row) > 2 else None)
    return shape, text


def _background(root: Path, name: str) -> tuple[str, str]:
    """Картинка и рисованная часть фона: картинке фильтр неровной линии не нужен."""
    picture = Path(root) / "backgrounds" / f"{name}.jpg"
    if picture.is_file():
        data = base64.b64encode(picture.read_bytes()).decode("ascii")
        return (f'<image href="data:image/jpeg;base64,{data}" width="{FRAME_W}" height="{FRAME_H}" '
                'preserveAspectRatio="xMidYMid slice"/>'), ""
    return "", _library_file(root, "backgrounds", name, "фон")


def _library_file(root: Path, folder: str, name: str, what: str) -> str:
    path = Path(root) / folder / f"{name}.svg"
    if not path.is_file():
        raise ValueError(f"неизвестно: {what} {name!r}")
    return path.read_text("utf-8")


def _prop(item: dict, root: Path) -> str:
    body = _library_file(root, "props", item["name"], "предмет")
    scale = item.get("scale", 1)
    sx = -scale if item.get("flip") else scale
    return f'<g transform="translate({item["x"]} {item["y"]}) scale({sx} {scale})">{body}</g>'


def _items(items: list, root: Path) -> tuple[str, str]:
    drawing, text = [], []
    for item in items or []:
        kind = _need(item.get("kind"), ITEM_KINDS, "элемент")
        if kind in ("hero", "person"):
            drawing.append(_figure(item, kind == "hero"))
        elif kind == "crowd":
            drawing.append(_crowd(item))
        elif kind == "prop":
            drawing.append(_prop(item, root))
        elif kind == "svg":
            drawing.append(item["markup"])
        else:
            shape, words = (_bubble if kind == "bubble" else _board)(item)
            drawing.append(shape)
            text.append(words)
    return "".join(drawing), "".join(text)


def panel_boxes(count: int) -> list[tuple[float, float]]:
    """Левый край и ширина панелей комикса."""
    w = (FRAME_W - 2 * PANEL_MARGIN - (count - 1) * PANEL_GAP) / count
    return [(PANEL_MARGIN + i * (w + PANEL_GAP), w) for i in range(count)]


def _panels(panels: list, root: Path) -> tuple[str, str]:
    drawing = [f'<rect width="{FRAME_W}" height="{FRAME_H}" fill="{PAPER}"/>']
    text = []
    h = PANEL_BOTTOM - PANEL_TOP
    for i, (panel, (x, w)) in enumerate(zip(panels, panel_boxes(len(panels)))):
        back = "".join(_background(root, panel.get("background", "plain")))
        body, words = _items(panel.get("items"), root)
        drawing.append(
            f'<clipPath id="panel{i}"><rect x="{x}" y="{PANEL_TOP}" width="{w}" height="{h}"/></clipPath>'
            f'<g clip-path="url(#panel{i})"><svg x="{x}" y="{PANEL_TOP}" width="{w}" height="{h}" '
            f'viewBox="0 0 {FRAME_W} {FRAME_H}" preserveAspectRatio="xMidYMid slice">{back}</svg>{body}</g>'
            f'<rect x="{x}" y="{PANEL_TOP}" width="{w}" height="{h}" fill="none" stroke="{INK}" stroke-width="10"/>')
        text.append(_text(x + w / 2, 88, 64, panel.get("title", "")) + words)
    return "".join(drawing), "".join(text)


def compile_svg(spec: dict, font: str, root: Path = LIBRARY) -> str:
    picture = ""
    if spec.get("panels"):
        drawing, text = _panels(spec["panels"], root)
    else:
        picture, back = _background(root, spec.get("background", "plain"))
        body, text = _items(spec.get("items"), root)
        drawing = back + body
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{FRAME_W}" height="{FRAME_H}" viewBox="0 0 {FRAME_W} {FRAME_H}"><defs>
<filter id="ink" x="-5%" y="-5%" width="110%" height="110%"><feTurbulence type="fractalNoise" baseFrequency="0.018" numOctaves="2" seed="7"/><feDisplacementMap in="SourceGraphic" scale="6"/></filter>
<filter id="paper"><feTurbulence type="fractalNoise" baseFrequency="0.8" numOctaves="3" seed="3"/><feColorMatrix values="0 0 0 0 0.3  0 0 0 0 0.25  0 0 0 0 0.15  0 0 0 0.09 0"/></filter>
</defs><rect width="{FRAME_W}" height="{FRAME_H}" fill="{PAPER}"/>{picture}
<g filter="url(#ink)" stroke-linejoin="round" stroke-linecap="round">{drawing}</g>
<g font-family="{_attr(font)}" fill="{INK}">{text}</g>
<rect width="{FRAME_W}" height="{FRAME_H}" filter="url(#paper)"/></svg>'''


def _used_files(spec: dict, root: Path) -> list[Path]:
    root = Path(root)
    used = []
    for block in spec.get("panels") or [spec]:
        name = block.get("background", "plain")
        used += [root / "backgrounds" / f"{name}.jpg", root / "backgrounds" / f"{name}.svg"]
        used += [root / "props" / f"{i['name']}.svg" for i in block.get("items") or [] if i.get("kind") == "prop"]
    return sorted(p for p in set(used) if p.is_file())


def library_digest(spec: dict, root: Path = LIBRARY) -> str:
    """Отпечаток кода и деталей кадра: правка детали перерисовывает только кадры с ней."""
    h = hashlib.sha256(Path(__file__).read_bytes())
    for path in _used_files(spec, root):
        h.update(path.relative_to(root).as_posix().encode("utf-8"))
        h.update(path.read_bytes())
    return h.hexdigest()


def chrome_path() -> Path | None:
    if CHROME_APP.is_file():
        return CHROME_APP
    found = shutil.which("google-chrome") or shutil.which("chromium")
    return Path(found) if found else None


def _run_chrome(svg: str, out: Path) -> None:
    chrome = chrome_path()
    if chrome is None:
        raise RuntimeError("нет Chrome: установите браузер Google Chrome")
    with tempfile.TemporaryDirectory() as tmp:  # свой профиль не мешает открытому браузеру
        page = Path(tmp) / "frame.svg"
        page.write_text(svg, "utf-8")
        subprocess.run(
            [str(chrome), "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1",
             f"--window-size={FRAME_W},{FRAME_H}", f"--user-data-dir={tmp}/profile",
             f"--screenshot={out}", page.as_uri()],
            check=True, capture_output=True, timeout=CHROME_TIMEOUT_SEC)


def render_png(svg: str, out: Path, attempts: int = 3) -> Path:
    """Картинка заменяет старую только целиком: сбой не оставляет пустой файл."""
    from tools.common import retry  # не наверху: tools.doctor работает и до установки пакетов

    out = Path(out)
    try:
        ET.fromstring(svg)
    except ET.ParseError as e:  # Chrome нарисовал бы страницу с ошибкой вместо кадра
        raise RuntimeError(f"кадр {out.name}: неверная разметка: {e}") from e
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name(f"{out.stem}.part.png")

    def attempt() -> None:
        part.unlink(missing_ok=True)
        _run_chrome(svg, part)
        if not part.is_file() or part.stat().st_size == 0:
            raise RuntimeError("Chrome не создал картинку")

    try:
        retry(attempt, attempts=attempts)
    except (OSError, RuntimeError, subprocess.SubprocessError) as e:
        part.unlink(missing_ok=True)
        raise RuntimeError(f"кадр {out.name}: {e}") from e
    part.replace(out)
    return out


def render_drawing(spec: dict, font: str, out: Path) -> Path:
    return render_png(compile_svg(spec, font), out)


def text_measure(font_file: str) -> Callable[[str, int], float]:
    """Ширина строки в пикселях кадра."""
    from PIL import ImageFont

    from tools.channels import FONT_DIR

    path = str(FONT_DIR / font_file)
    fonts: dict[int, ImageFont.FreeTypeFont] = {}

    def measure(text: str, size: int) -> float:
        if size not in fonts:
            fonts[size] = ImageFont.truetype(path, size)
        return fonts[size].getlength(str(text))

    return measure


def _figure_errors(item: dict) -> list[str]:
    errs = []
    arms = item.get("arms") or ("down", "down")
    for name in arms:
        if name not in ARMS:
            errs.append(f"неизвестно: поза руки {name!r}")
    for value, allowed, what in ((item.get("legs", "stand"), LEGS, "поза ног"),
                                 (item.get("mood", "neutral"), MOODS, "настроение")):
        if value not in allowed:
            errs.append(f"неизвестно: {what} {value!r}")
    if item.get("hat") and item["hat"] not in HATS:
        errs.append(f"неизвестно: шапка {item['hat']!r}")
    if item.get("tunic") and not COLOR.fullmatch(str(item["tunic"])):
        errs.append(f"неверный цвет туники: {item['tunic']!r}")
    if errs:
        return errs
    scale = item.get("scale", 1)
    half_w = max([HEAD_R] + [abs(ARMS[name][1][0]) for name in arms]) * scale
    left, right = item["x"] - half_w, item["x"] + half_w
    outside = max(0, -left) + max(0, right - FRAME_W)
    if outside > FRAME_EDGE_SHARE * 2 * half_w:
        errs.append(f"фигура вышла за край кадра: x={item['x']}")
    return errs


def _on_head(tip, figures: list[dict]) -> bool:
    for item in figures:
        scale = item.get("scale", 1)
        dx, dy = tip[0] - item["x"], tip[1] - (item["y"] + HEAD_Y * scale)
        if dx * dx + dy * dy < (HEAD_R * scale) ** 2:
            return True
    return False


def _bubble_errors(item: dict, measure, figures: list[dict]) -> list[str]:
    size = item.get("size", BUBBLE_SIZE)
    lines = item.get("lines") or []
    errs = []
    if any(measure(line, size) > item["w"] - 2 * TEXT_PADDING for line in lines) or len(lines) * size * 1.22 > item["h"]:
        errs.append(f"текст не влезает в облачко: {lines[0] if lines else ''}")
    if _on_head(item["tip"], figures):
        errs.append("хвост реплики заходит на голову")
    return errs


def _board_errors(item: dict, measure) -> list[str]:
    size = item.get("size", BOARD_SIZE)
    title_size = round(size * BOARD_TITLE_RATIO)
    rows = item.get("rows") or []
    bottom = title_size * 1.4 + size * 2.1 + (len(rows) - 1) * size * 1.9 + size * .5
    wide = measure(item.get("title", ""), title_size) > item["w"] - 2 * TEXT_PADDING
    for row in rows:
        wide = wide or sum(measure(cell, size) for cell in row[:2]) > item["w"] - 120 - TEXT_PADDING
    errs = [f"неверный цвет в табличке: {row[2]!r}" for row in rows if len(row) > 2 and not COLOR.fullmatch(str(row[2]))]
    if wide or (rows and bottom > item["h"]):
        errs.append(f"текст не влезает в табличку: {item.get('title', '')}")
    return errs


def _parse_fragment(markup: str) -> None:
    ET.fromstring(f'<g xmlns="http://www.w3.org/2000/svg">{markup}</g>')


def _items_errors(items: list, measure, root: Path) -> list[str]:
    errs = []
    figures = [i for i in items or [] if i.get("kind") in ("hero", "person")]
    for item in items or []:
        kind = item.get("kind")
        try:
            if kind not in ITEM_KINDS:
                errs.append(f"неизвестно: элемент {kind!r}")
            elif kind in ("hero", "person"):
                errs += _figure_errors(item)
            elif kind == "bubble":
                errs += _bubble_errors(item, measure, figures)
            elif kind == "board":
                errs += _board_errors(item, measure)
            elif kind == "prop":
                path = Path(root) / "props" / f"{item['name']}.svg"
                if path.is_file():
                    _parse_fragment(path.read_text("utf-8"))
                else:
                    errs.append(f"неизвестно: предмет {item['name']!r}")
            elif kind == "svg":
                _parse_fragment(item["markup"])
        except KeyError as e:
            errs.append(f"{kind}: нет поля {e}")
        except ET.ParseError as e:
            errs.append(f"svg: неверная разметка: {e}")
    return errs


def _background_errors(name: str, root: Path) -> list[str]:
    folder = Path(root) / "backgrounds"
    if (folder / f"{name}.jpg").is_file():
        return []
    if not (folder / f"{name}.svg").is_file():
        return [f"неизвестно: фон {name!r}"]
    try:
        _parse_fragment((folder / f"{name}.svg").read_text("utf-8"))
    except ET.ParseError as e:
        return [f"фон {name!r}: неверная разметка: {e}"]
    return []


def check_spec(spec: dict, measure: Callable[[str, int], float], root: Path = LIBRARY) -> list[str]:
    """Брак, который видно по описанию, без рисования."""
    if spec.get("panels"):
        errs = []
        for panel in spec["panels"]:
            errs += _background_errors(panel.get("background", "plain"), root)
            errs += _items_errors(panel.get("items"), measure, root)
        return errs
    return _background_errors(spec.get("background", "plain"), root) + _items_errors(spec.get("items"), measure, root)


def _thumbnail(run_dir: Path, visual: dict):
    from PIL import Image

    path = Path(visual["path"]) if Path(visual["path"]).is_absolute() else Path(run_dir) / visual["path"]
    if path.suffix.lower() != ".mp4":
        return Image.open(path).convert("RGB")
    with tempfile.TemporaryDirectory() as tmp:
        frame = Path(tmp) / "frame.png"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-sseof", "-0.2", "-i", str(path), "-frames:v", "1",
                        str(frame)], check=True, capture_output=True)
        return Image.open(frame).convert("RGB").copy()


def make_sheets(run_dir: Path, per_sheet: int = 12) -> list[Path]:
    """Листы кадров с номерами сцен для просмотра глазами."""
    from PIL import Image, ImageDraw, ImageFont

    from tools.common import iter_scenes, load_timeline

    run_dir = Path(run_dir)
    folder = run_dir / "assets" / "graphics" / "sheets"
    folder.mkdir(parents=True, exist_ok=True)
    shown = []
    for scene in iter_scenes(load_timeline(run_dir)):
        try:
            shown.append((scene["id"], _thumbnail(run_dir, scene["visual"])))
        except (KeyError, OSError, subprocess.SubprocessError):
            print(f"нет кадра: сцена {scene['id']}")
    font = ImageFont.load_default(size=SHEET_LABEL_PX)
    sheets = []
    for n, start in enumerate(range(0, len(shown), per_sheet), 1):
        sheet = Image.new("RGB", (SHEET_COLUMNS * SHEET_W, SHEET_ROWS * SHEET_H), "white")
        painter = ImageDraw.Draw(sheet)
        for i, (scene_id, image) in enumerate(shown[start:start + per_sheet]):
            x, y = i % SHEET_COLUMNS * SHEET_W, i // SHEET_COLUMNS * SHEET_H
            sheet.paste(image.resize((SHEET_W, SHEET_H)), (x, y))
            painter.rectangle((x, y, x + 96, y + SHEET_LABEL_PX + 8), fill="black")
            painter.text((x + 6, y + 2), scene_id, fill="white", font=font)
        out = folder / f"sheet_{n:02d}.jpg"
        sheet.save(out, quality=88)
        sheets.append(out)
    return sheets


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Листы рисованных кадров запуска")
    ap.add_argument("--run", required=True)
    ap.add_argument("--sheets", action="store_true", help="собрать листы по 12 кадров")
    args = ap.parse_args(argv)
    if not args.sheets:
        ap.error("укажите --sheets")
    try:
        for path in make_sheets(Path(args.run)):
            print(path)
    except (OSError, ValueError, KeyError) as e:
        print(str(e), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
