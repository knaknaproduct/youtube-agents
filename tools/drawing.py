"""Рисованные кадры: описание сцены превращается в SVG."""
from __future__ import annotations

import base64
import hashlib
import random
import shutil
import subprocess
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

FRAME_W, FRAME_H = 1920, 1080
LIBRARY = Path("assets/drawing")
CHROME_APP = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
CHROME_TIMEOUT_SEC = 120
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
        g.append(f'<path d="M-44-226h88l40 170c-30 16-138 16-168 0z" fill="{escape(tunic)}" stroke="{INK}" stroke-width="7"/>'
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
    color = f' fill="{escape(fill)}"' if fill else ""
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
<g font-family="{escape(font)}" fill="{INK}">{text}</g>
<rect width="{FRAME_W}" height="{FRAME_H}" filter="url(#paper)"/></svg>'''


def library_digest(root: Path = LIBRARY) -> str:
    """Отпечаток кода и библиотеки: правка детали перерисовывает кадры с ней."""
    h = hashlib.sha256(Path(__file__).read_bytes())
    for path in sorted(p for p in Path(root).rglob("*") if p.is_file()):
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
