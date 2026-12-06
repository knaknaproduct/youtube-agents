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
FIREFOX_APP = Path("/Applications/Firefox.app/Contents/MacOS/firefox")
CHROME_TIMEOUT_SEC = 120
COLOR = re.compile(r"#[0-9a-fA-F]{3,8}")
INK = "#1b1712"
PAPER = "#f5efe0"
SCARF = "#e0a92e"
HERO_TUNIC = "#7d9a5b"
HERO_HOSE = "#6f6a5a"
HERO_SKIN = "#ffe9cf"
HERO_HAIR = "#7a4a2c"
PEOPLE_SKIN = ("#ffe9cf", "#f6d2ae", "#e8b98e", "#d9a679")
PEOPLE_HAIR = ("#3b2a20", "#a8642e", "#8a8a8a", "#2b2320", "#c49a3a")
BELT = "#5a3a24"

HEAD_Y, HEAD_R = -322, 80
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
HATS = ("crown", "helmet", "hood", "cap", "fedora", "ushanka")
OUTFITS = ("tunic", "suit")  # туника для старых эпох, костюм для XX века
ITEM_KINDS = ("hero", "person", "crowd", "prop", "bubble", "board", "svg")
PAINT_ITEM_KINDS = ("bubble", "board", "prop", "svg")  # у рисованного кадра фигур нет: героев рисует нейросеть
MAX_PAINT_IMAGES = 4  # образцов на кадр: cast + refs

CROWD_ROWS = ((710, .34, 15), (790, .44, 12), (880, .56, 10), (985, .72, 8))
CROWD_TUNICS = ("#b5533c", "#3f6b8f", "#6b8e4e", "#c49a3a", "#7c5a99", "#6d4c33", "#a3a3a3")
CROWD_HATS = (None, None, "hood", "cap", "helmet")
SUIT_CROWD_HATS = (None, None, None, "fedora", "ushanka")
SUIT_TROUSERS = "#3a3a44"
SHIRT = "#f4f1ea"
TIE = "#b03a2e"


def _attr(value) -> str:
    return escape(str(value), {'"': "&quot;"})


def _need(value, allowed, what: str):
    if value not in allowed:
        raise ValueError(f"неизвестно: {what} {value!r}")
    return value


def _limb(pts, w, fill) -> str:
    """Рука или нога: толстая линия с контуром."""
    p = " ".join(f"{x},{y}" for x, y in pts)
    return (f'<polyline points="{p}" fill="none" stroke="{INK}" stroke-width="{w + 9}"/>'
            f'<polyline points="{p}" fill="none" stroke="{_attr(fill)}" stroke-width="{w}"/>')


def _hand(x, y, flip, skin) -> str:
    return (f'<g transform="translate({x} {y}) scale({flip} 1)">'
            f'<path d="M-17-6c4-16 28-16 32 0 4 16-8 26-20 24-12-2-16-12-12-24z" fill="{skin}" stroke="{INK}" stroke-width="6"/>'
            f'<path d="M12-4c10-6 18 0 12 8-4 5-10 5-14 2" fill="{skin}" stroke="{INK}" stroke-width="5.5"/></g>')


def _boot(x, y, flip) -> str:
    return (f'<g transform="translate({x} {y}) scale({flip} 1)">'
            f'<path d="M-20-52h38l2 34c18 2 34 8 36 20 1 7-5 8-14 8h-62z" fill="#6b4226" stroke="{INK}" stroke-width="7"/>'
            f'<path d="M-20-40h38" stroke="{INK}" stroke-width="4"/></g>')


def _shoe(x, y, flip) -> str:
    return (f'<g transform="translate({x} {y}) scale({flip} 1)">'
            f'<path d="M-18-50h34l2 32c20 0 38 6 40 16 1 6-4 8-12 8h-64z" fill="#2a211b" stroke="{INK}" stroke-width="7"/>'
            '<path d="M24-14q12-2 22 4" fill="none" stroke="#fff" stroke-width="4" opacity=".35"/></g>')


def _legs(kind: str, hose: str, shoes=_boot) -> str:
    if kind == "sit":
        return (_limb([(0, -85), (98, -80), (108, -50)], 30, hose) + shoes(108, 0, 1)
                + _limb([(0, -80), (64, -66), (72, -50)], 30, hose) + shoes(72, 0, 1))
    g = []
    for hip_x, (knee, foot) in zip((-20, 20), LEGS[kind]):
        g.append(_limb([(hip_x, -105), knee, (foot[0], foot[1] - 50)], 30, hose))
        g.append(shoes(foot[0], foot[1], 1 if foot[0] >= 0 else -1))
    return "".join(g)


def _tunic(tunic: str) -> str:
    g = [f'<path d="M-52-232c34-16 70-16 104 0l26 150c4 12-6 16-14 18-20 6-40 2-52-6-14 10-34 12-54 6-14-2-22-6-18-18z" '
         f'fill="{_attr(tunic)}" stroke="{INK}" stroke-width="8"/>',
         '<path d="M14-226c6 50 12 110 18 158 14 0 34-4 46-10-8-54-16-102-30-140z" fill="#000" opacity=".15"/>']
    for x1, y1, x2, y2 in ((-30, -120, -36, -76), (-6, -118, -8, -72), (22, -118, 28, -74)):
        g.append(f'<path d="M{x1} {y1}Q{x1 - 6} {(y1 + y2) / 2} {x2} {y2}" fill="none" stroke="{INK}" stroke-width="3.5" opacity=".55"/>')
    g.append(f'<path d="M-72-138q72 22 144 0l4 20q-76 22-152 0z" fill="{BELT}" stroke="{INK}" stroke-width="6"/>'
             f'<rect x="-16" y="-138" width="32" height="28" rx="4" fill="#d8b24a" stroke="{INK}" stroke-width="5"/>'
             f'<rect x="-8" y="-130" width="16" height="12" fill="{BELT}"/>')
    return "".join(g)


def _suit(color: str) -> str:
    """Пиджак с лацканами, рубашка и галстук: силуэт туники, но прямой низ и без пояса."""
    return (f'<path d="M-52-232c34-16 70-16 104 0l22 158c2 10-4 14-12 14h-124c-8 0-14-4-12-14z" '
            f'fill="{_attr(color)}" stroke="{INK}" stroke-width="8"/>'
            '<path d="M14-226c6 50 12 110 18 160h40c-6-56-14-110-28-150z" fill="#000" opacity=".15"/>'
            f'<path d="M-30-238l30 92 30-92z" fill="{SHIRT}" stroke="{INK}" stroke-width="6"/>'
            f'<g class="tie"><path d="M-10-234h20l-4 14 12 66-18 22-18-22 12-66z" fill="{TIE}" stroke="{INK}" stroke-width="5"/></g>'
            f'<path d="M-30-238l-14 40 22 4-6 14 28 34M30-238l14 40-22 4 6 14-28 34" fill="none" stroke="{INK}" stroke-width="6"/>'
            f'<path d="M0-120v56" stroke="{INK}" stroke-width="5"/>'
            f'<circle cx="-8" cy="-104" r="5" fill="{INK}"/><circle cx="-8" cy="-80" r="5" fill="{INK}"/>')


def _hero_gear() -> str:
    return (f'<path d="M36-118c22-6 40-2 44 8 4 16-4 32-22 34-14 2-26-8-26-22z" fill="#8a5d34" stroke="{INK}" stroke-width="6"/>'
            f'<path d="M34-100c14 6 30 6 44-2" fill="none" stroke="{INK}" stroke-width="4"/>'
            f'<rect x="-40" y="-92" width="30" height="26" fill="#a9c07a" stroke="{INK}" stroke-width="3.5" '
            'stroke-dasharray="7 4" transform="rotate(-8 -25 -79)"/>')


def _scarf() -> str:
    y = -244
    return (f'<path d="M-92 {y - 10}c52 34 132 34 184 0l10 44c-62 34-142 32-204 0z" fill="{SCARF}" stroke="{INK}" stroke-width="8"/>'
            f'<path d="M-70 {y + 10}l-6 32M-30 {y + 22}l-3 34M14 {y + 24}l3 34M54 {y + 14}l6 32" stroke="#b98217" stroke-width="7"/>'
            f'<path d="M-64 {y + 34}l-34 76 54-10 24-60z" fill="{SCARF}" stroke="{INK}" stroke-width="8"/>'
            f'<path d="M-82 {y + 78}l44-8M-88 {y + 92}l46-8" stroke="#b98217" stroke-width="6"/>')


def _brows(eye_y, dx, r, mood) -> str:
    if mood == "smug":
        return f'<path d="M{-dx - r} {eye_y - r - 2}l{2 * r - 6} 18M{dx + r} {eye_y - r - 2}l{-2 * r + 6} 18" stroke="{INK}" stroke-width="10"/>'
    if mood == "sad":
        return f'<path d="M{-dx - r + 2} {eye_y - r}l{2 * r - 8} -14M{dx + r - 2} {eye_y - r}l{-2 * r + 8} -14" stroke="{INK}" stroke-width="9"/>'
    lift = 14 if mood == "shock" else 6
    return (f'<path d="M{-dx - r + 6} {eye_y - r - lift}q{r - 6} -14 {2 * r - 12} 0'
            f'M{dx + r - 6} {eye_y - r - lift}q{-r + 6} -14 {-2 * r + 12} 0" fill="none" stroke="{INK}" stroke-width="9"/>')


def _mouth(y, mood) -> str:
    if mood == "shock":
        body = (f'<path d="M-24-20c14-14 34-14 48 0 12 24 2 56-24 56-26 0-36-32-24-56z" fill="#7a2b23" stroke="{INK}" stroke-width="7"/>'
                '<path d="M-12 22q12-14 24 0" fill="#d9695f"/>')
    elif mood == "smug":
        body = f'<path d="M-40 6q42 26 74-20" fill="none" stroke="{INK}" stroke-width="9"/><path d="M30-22l10 6" stroke="{INK}" stroke-width="6"/>'
    elif mood == "happy":
        body = f'<path d="M-46-8q46 58 92 0z" fill="#7a2b23" stroke="{INK}" stroke-width="7"/><path d="M-30-6h60v10h-60z" fill="#fff"/>'
    elif mood == "sad":
        body = f'<path d="M-34 16q34-30 68 0" fill="none" stroke="{INK}" stroke-width="9"/>'
    else:
        body = f'<path d="M-28 4q28 8 56 0" fill="none" stroke="{INK}" stroke-width="9"/>'
    return f'<g transform="translate(0 {y}) scale(.72)">{body}</g>'


def _eyes(hero, mood, look) -> str:
    lx, ly = look[0] * .7, look[1] * .7
    dx, r, y = (33, 28, HEAD_Y - 4) if hero else (30, 15, HEAD_Y - 6)
    g = []
    if hero:
        for ex in (-dx, dx):
            g.append(f'<circle cx="{ex}" cy="{y}" r="{r}" fill="#fff" stroke="{INK}" stroke-width="7"/>')
        g.append(f'<path d="M{-dx + r} {y}q{dx - r} -12 {2 * (dx - r)} 0" fill="none" stroke="{INK}" stroke-width="7"/>')
    pupil = (8 if mood == "shock" else 13) if hero else (7 if mood == "shock" else 10)
    for ex in (-dx, dx):
        g.append(f'<circle cx="{ex + lx}" cy="{y + ly}" r="{pupil}" fill="{INK}"/>'
                 f'<circle cx="{ex + lx + 4}" cy="{y + ly - 4}" r="3.5" fill="#fff"/>')
    return "".join(g) + _brows(y, dx, r, mood)


def _hat(kind: str) -> str:
    t = -435
    s = f'stroke="{INK}" stroke-width="8"'
    if kind == "crown":
        body = f'<path d="M-70 {t + 28}l-14-70 42 34 42-54 42 54 42-34-14 70z" fill="#e8b92f" {s}/>'
    elif kind == "helmet":
        body = (f'<path d="M-108 {t + 78}c0-110 216-110 216 0z" fill="#a9afb5" {s}/>'
                f'<path d="M-9 {t + 78}h18v52h-18z" fill="#a9afb5" {s}/>')
    elif kind == "hood":
        body = f'<path d="M-118-290c-20-190 256-190 236 0-30-60-40-110-118-112-78 2-88 52-118 112z" fill="#6d4c33" {s}/>'
    elif kind == "fedora":
        body = (f'<path d="M-150 {t + 52}c40-24 260-24 300 0-40 20-260 20-300 0z" fill="#4a3f36" {s}/>'
                f'<path d="M-86 {t + 46}c-6-70 16-110 86-110s92 40 86 110c-56 10-116 10-172 0z" fill="#4a3f36" {s}/>'
                f'<path d="M-84 {t + 22}c56 10 112 10 168 0v20c-56 10-112 10-168 0z" fill="#22201c"/>')
    elif kind == "ushanka":
        body = (f'<path d="M-112 {t + 56}c-4-120 228-120 224 0z" fill="#6b4f3a" {s}/>'
                f'<path d="M-118 {t + 30}h236v44h-236z" fill="#9a7a5c" {s}/>'
                f'<path d="M-124 {t + 70}c-4 50 6 90 22 110 14-20 22-60 18-110z" fill="#9a7a5c" {s}/>'
                f'<path d="M124 {t + 70}c4 50-6 90-22 110-14-20-22-60-18-110z" fill="#9a7a5c" {s}/>'
                f'<circle cx="0" cy="{t + 52}" r="12" fill="#d94a3a" {s}/>')
    else:
        body = (f'<path d="M-100 {t + 52}c10-90 190-90 200 0z" fill="#3f6b8f" {s}/>'
                f'<path d="M60 {t + 20}l80-30-30 62z" fill="#d94a3a" {s}/>')
    return f'<g transform="translate(0 {HEAD_Y}) scale({HEAD_R / 105:.3f}) translate(0 330)">{body}</g>'


def _head(hero, mood, look, skin, hair, hat) -> str:
    y, r = HEAD_Y, HEAD_R
    g = []
    if hero and not hat:
        g.append(f'<path d="M-92-216c-10-80 20-180 92-186 72 6 102 106 92 186-30-22-46-30-92-30s-62 8-92 30z" fill="{hair}" stroke="{INK}" stroke-width="8"/>')
    g.append(f'<circle cx="0" cy="{y}" r="{r}" fill="{skin}" stroke="{INK}" stroke-width="9"/>')
    g.append(f'<path d="M40 {y - 69}A{r} {r} 0 0 1 40 {y + 69}Q84 {y} 40 {y - 69}z" fill="#000" opacity=".1"/>')
    g += [f'<path d="M{46 + i * 5} {y + 34 - i * 18}l14 -12" stroke="{INK}" stroke-width="3" opacity=".3"/>' for i in range(4)]
    if not hat:
        g.append(f'<path d="M-80 {y - 14}c8-52 42-74 86-70 40 2 66 30 74 70-30-10-52-30-66-48-22 28-58 44-94 48z" fill="{hair}" stroke="{INK}" stroke-width="8"/>')
    g.append(f'<path d="M-6 {y + 12}q10 10 2 20" fill="none" stroke="{INK}" stroke-width="6"/>')
    g.append(_eyes(hero, mood, look))
    g.append(_mouth(y + 44, mood))
    return "".join(g)


def _figure(item: dict, hero: bool, outfit: str = "tunic") -> str:
    arms = item.get("arms") or ("down", "down")
    legs = _need(item.get("legs", "stand"), LEGS, "поза ног")
    mood = _need(item.get("mood", "neutral"), MOODS, "настроение")
    hat = item.get("hat")
    if hat:
        _need(hat, HATS, "шапка")
    suit = _need(item.get("outfit", outfit), OUTFITS, "одежда") == "suit"
    seed = int(item.get("x", 0)) // 7
    tunic = item.get("tunic") or (HERO_TUNIC if hero else "#8a7a66")
    skin = HERO_SKIN if hero else PEOPLE_SKIN[seed % len(PEOPLE_SKIN)]
    hair = HERO_HAIR if hero else PEOPLE_HAIR[seed % len(PEOPLE_HAIR)]
    g = ['<ellipse class="shadow" cx="0" cy="8" rx="105" ry="17" fill="#2a2018" opacity=".32"/>', _legs(legs, SUIT_TROUSERS if suit else HERO_HOSE, _shoe if suit else _boot)]
    if not hero:
        g.append(_limb([(0, -246), (0, -224)], 24, skin))
    g.append(_suit(tunic) if suit else _tunic(tunic))
    if hero and not suit:
        g.append(_hero_gear())
    for side, name in zip((1, -1), arms):
        (ex, ey), (hx, hy) = ARMS[_need(name, ARMS, "поза руки")]
        g.append(_limb([(-40 * side, -208), (ex * side, ey), (hx * side, hy)], 32, tunic))
        g.append(_hand(hx * side, hy, -side, skin))
    g.append(_head(hero, mood, item.get("look") or (0, 0), skin, hair, hat))
    if hero:
        g.append(_scarf())
    if hat:
        g.append(_hat(hat))
    scale = item.get("scale", 1)
    sx = -scale if item.get("flip") else scale
    return f'<g transform="translate({item["x"]} {item["y"]}) scale({sx} {scale})">{"".join(g)}</g>'


def _crowd(item: dict, outfit: str = "tunic") -> str:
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
                      "hat": rnd.choice(SUIT_CROWD_HATS if outfit == "suit" else CROWD_HATS), "flip": x > FRAME_W / 2, "look": (rnd.randint(-8, 0), -9)}
            if not (gap and row == len(rows) - 1 and gap[0] < x < gap[1]):
                people.append(_figure(person, False, outfit))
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


def _items(items: list, root: Path, outfit: str = "tunic") -> tuple[str, str]:
    drawing, text = [], []
    for item in items or []:
        kind = _need(item.get("kind"), ITEM_KINDS, "элемент")
        if kind in ("hero", "person"):
            drawing.append(_figure(item, kind == "hero", outfit))
        elif kind == "crowd":
            drawing.append(_crowd(item, outfit))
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


def _panels(panels: list, root: Path, outfit: str = "tunic") -> tuple[str, str]:
    drawing = [f'<rect width="{FRAME_W}" height="{FRAME_H}" fill="{PAPER}"/>']
    text = []
    h = PANEL_BOTTOM - PANEL_TOP
    for i, (panel, (x, w)) in enumerate(zip(panels, panel_boxes(len(panels)))):
        back = "".join(_background(root, panel.get("background", "plain")))
        body, words = _items(panel.get("items"), root, panel.get("outfit", outfit))
        drawing.append(
            f'<clipPath id="panel{i}"><rect x="{x}" y="{PANEL_TOP}" width="{w}" height="{h}"/></clipPath>'
            f'<g clip-path="url(#panel{i})"><svg x="{x}" y="{PANEL_TOP}" width="{w}" height="{h}" '
            f'viewBox="0 0 {FRAME_W} {FRAME_H}" preserveAspectRatio="xMidYMid slice">{back}</svg>{body}</g>'
            f'<rect x="{x}" y="{PANEL_TOP}" width="{w}" height="{h}" fill="none" stroke="{INK}" stroke-width="10"/>')
        text.append(_text(x + w / 2, 88, 64, panel.get("title", "")) + words)
    return "".join(drawing), "".join(text)


def _painting(picture: Path | None) -> str:
    """Нарисованная сцена на весь кадр, как картинка-фон."""
    if picture is None or not Path(picture).is_file():
        raise ValueError("нет рисунка сцены: запусти python3 -m tools.paint")
    data = base64.b64encode(Path(picture).read_bytes()).decode("ascii")
    return (f'<image href="data:image/jpeg;base64,{data}" width="{FRAME_W}" height="{FRAME_H}" '
            'preserveAspectRatio="xMidYMid slice"/>')


def compile_svg(spec: dict, font: str, root: Path = LIBRARY, picture: Path | None = None) -> str:
    outfit = spec.get("outfit", "tunic")
    picture_svg = ""
    if spec.get("painting"):
        picture_svg = _painting(picture)
        drawing, text = _items(spec.get("items"), root, outfit)
    elif spec.get("panels"):
        drawing, text = _panels(spec["panels"], root, outfit)
    else:
        picture_svg, back = _background(root, spec.get("background", "plain"))
        body, text = _items(spec.get("items"), root, outfit)
        drawing = back + body
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{FRAME_W}" height="{FRAME_H}" viewBox="0 0 {FRAME_W} {FRAME_H}"><defs>
<filter id="ink" x="-5%" y="-5%" width="110%" height="110%"><feTurbulence type="fractalNoise" baseFrequency="0.018" numOctaves="2" seed="7"/><feDisplacementMap in="SourceGraphic" scale="6"/></filter>
<filter id="paper"><feTurbulence type="fractalNoise" baseFrequency="0.8" numOctaves="3" seed="3"/><feColorMatrix values="0 0 0 0 0.3  0 0 0 0 0.25  0 0 0 0 0.15  0 0 0 0.09 0"/></filter>
</defs><rect width="{FRAME_W}" height="{FRAME_H}" fill="{PAPER}"/>{picture_svg}
<g filter="url(#ink)" stroke-linejoin="round" stroke-linecap="round">{drawing}</g>
<g font-family="{_attr(font)}" fill="{INK}">{text}</g>
<rect width="{FRAME_W}" height="{FRAME_H}" filter="url(#paper)"/></svg>'''


def _used_files(spec: dict, root: Path) -> list[Path]:
    root = Path(root)
    used = []
    for block in spec.get("panels") or [spec]:
        if not block.get("painting"):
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


def browser_path() -> Path | None:
    """Браузер для кадров: Chrome, если есть, иначе Firefox."""
    if CHROME_APP.is_file():
        return CHROME_APP
    found = shutil.which("google-chrome") or shutil.which("chromium")
    if found:
        return Path(found)
    if FIREFOX_APP.is_file():
        return FIREFOX_APP
    found = shutil.which("firefox")
    return Path(found) if found else None


chrome_path = browser_path  # старое имя


def is_firefox(browser: Path) -> bool:
    return "firefox" in browser.name.lower()


FIREFOX_PREFS = """user_pref("layout.css.devPixelsPerPx", "1.0");
user_pref("browser.shell.checkDefaultBrowser", false);
user_pref("datareporting.policy.dataSubmissionEnabled", false);
user_pref("toolkit.telemetry.enabled", false);
user_pref("app.update.enabled", false);
user_pref("browser.aboutwelcome.enabled", false);
"""


def screenshot_command(browser: Path, page: Path, out: Path, width: int, height: int, profile: Path) -> list[str]:
    """Команда снимка страницы без окна; свой профиль не мешает открытому браузеру."""
    out = Path(out).resolve()  # Firefox молча не сохраняет снимок по относительному пути
    if is_firefox(browser):
        profile.mkdir(parents=True, exist_ok=True)
        (profile / "user.js").write_text(FIREFOX_PREFS, "utf-8")
        return [str(browser), "--headless", "--no-remote", "--profile", str(profile),
                f"--window-size={width},{height}", "--screenshot", str(out), page.as_uri()]
    return [str(browser), "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1",
            f"--window-size={width},{height}", f"--user-data-dir={profile}",
            f"--screenshot={out}", page.as_uri()]


NO_BROWSER = "нет браузера: установите Google Chrome или Firefox"


def _run_chrome(svg: str, out: Path) -> None:
    browser = browser_path()
    if browser is None:
        raise RuntimeError(NO_BROWSER)
    with tempfile.TemporaryDirectory() as tmp:
        page = Path(tmp) / "frame.svg"
        page.write_text(svg, "utf-8")
        subprocess.run(screenshot_command(browser, page, out, FRAME_W, FRAME_H, Path(tmp) / "profile"),
                       check=True, capture_output=True, timeout=CHROME_TIMEOUT_SEC)


def render_png(svg: str, out: Path, attempts: int = 3) -> Path:
    """Картинка заменяет старую только целиком: сбой не оставляет пустой файл."""
    from tools.common import retry  # не наверху: tools.doctor работает и до установки пакетов

    out = Path(out)
    try:
        ET.fromstring(svg)
    except ET.ParseError as e:  # браузер нарисовал бы страницу с ошибкой вместо кадра
        raise RuntimeError(f"кадр {out.name}: неверная разметка: {e}") from e
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name(f"{out.stem}.part.png")

    def attempt() -> None:
        part.unlink(missing_ok=True)
        _run_chrome(svg, part)
        if not part.is_file() or part.stat().st_size == 0:
            raise RuntimeError("браузер не создал картинку")

    try:
        retry(attempt, attempts=attempts)
    except (OSError, RuntimeError, subprocess.SubprocessError) as e:
        part.unlink(missing_ok=True)
        raise RuntimeError(f"кадр {out.name}: {e}") from e
    part.replace(out)
    return out


def render_drawing(spec: dict, font: str, out: Path, picture: Path | None = None) -> Path:
    return render_png(compile_svg(spec, font, picture=picture), out)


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
    if item.get("outfit") and item["outfit"] not in OUTFITS:
        errs.append(f"неизвестно: одежда {item['outfit']!r}")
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


def _painting_errors(spec: dict, measure, root: Path) -> list[str]:
    painting = spec["painting"]
    errs = []
    if not isinstance(painting, dict) or not str(painting.get("prompt") or "").strip():
        errs.append("painting: пустое описание сцены (prompt)")
    if spec.get("panels"):
        errs.append("painting: нельзя вместе с panels")
    if "background" in spec:
        errs.append("painting: нельзя вместе с background, фоном служит рисунок")
    for item in spec.get("items") or []:
        if item.get("kind") not in PAINT_ITEM_KINDS:
            errs.append(f"painting: элемент {item.get('kind')!r} не годится, можно {', '.join(PAINT_ITEM_KINDS)}")
    if isinstance(painting, dict):
        count = len(painting.get("cast") or []) + len(painting.get("refs") or [])
        if count > MAX_PAINT_IMAGES:
            errs.append(f"painting: образцов {count}, можно не больше {MAX_PAINT_IMAGES} (cast и refs вместе)")
    return errs + _items_errors([i for i in spec.get("items") or [] if i.get("kind") in PAINT_ITEM_KINDS], measure, root)


def check_spec(spec: dict, measure: Callable[[str, int], float], root: Path = LIBRARY) -> list[str]:
    """Брак, который видно по описанию, без рисования."""
    if spec.get("painting") is not None:
        outfit = spec.get("outfit")
        return ([f"неизвестно: одежда {outfit!r}"] if outfit and outfit not in OUTFITS else []) + _painting_errors(spec, measure, root)
    outfits = [spec.get("outfit")] + [p.get("outfit") for p in spec.get("panels") or []]
    errs = [f"неизвестно: одежда {o!r}" for o in outfits if o and o not in OUTFITS]
    if spec.get("panels"):
        for panel in spec["panels"]:
            errs += _background_errors(panel.get("background", "plain"), root)
            errs += _items_errors(panel.get("items"), measure, root)
        return errs
    return errs + _background_errors(spec.get("background", "plain"), root) + _items_errors(spec.get("items"), measure, root)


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


def make_sheets(run_dir: Path, per_sheet: int = 12, chapter: str | None = None,
                scenes: list[str] | None = None) -> list[Path]:
    """Листы кадров с номерами сцен для просмотра глазами. `chapter` — только эта глава
    (листы ch<NN>_<n>.jpg), `scenes` — только эти сцены (листы fix_<n>.jpg), иначе все (sheet_<n>.jpg)."""
    from PIL import Image, ImageDraw, ImageFont

    from tools.common import load_timeline

    run_dir = Path(run_dir)
    folder = run_dir / "assets" / "graphics" / "sheets"
    folder.mkdir(parents=True, exist_ok=True)
    tl = load_timeline(run_dir)
    chosen = [sc for ch in tl.get("chapters") or [] if chapter is None or str(ch.get("id")) == str(chapter)
              for sc in ch.get("scenes") or [] if scenes is None or sc.get("id") in scenes]
    if not chosen:
        raise ValueError("нет сцен для листа: проверь номер главы или сцен")
    prefix = "fix" if scenes is not None else f"ch{int(chapter):02d}" if chapter is not None else "sheet"
    shown = []
    for scene in chosen:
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
        out = folder / f"{prefix}_{n:02d}.jpg"
        sheet.save(out, quality=88)
        sheets.append(out)
    return sheets


def _caption_font(size: int):
    """Шрифт подписей: Golos из проекта, а если его нет, встроенный."""
    from PIL import ImageFont

    from tools.channels import FONT_DIR

    try:
        return ImageFont.truetype(str(FONT_DIR / "GolosTextExtraBold-Static.ttf"), size)
    except OSError:
        return ImageFont.load_default(size=size)


def make_cast_sheet(channel: str, out_dir: Path, ids: list[str] | None = None,
                    root: Path = Path("channels")) -> Path:
    """Лист героев канала: образцы в ряд, под каждым «имя (id, роль)». Без `ids` все герои."""
    from PIL import Image, ImageDraw

    from tools.cast import cast_image, load_cast

    cast = load_cast(channel, root)
    chosen = list(cast) if ids is None else list(ids)
    unknown = [c for c in chosen if c not in cast]
    if unknown:
        raise ValueError(f"нет героя в канале {channel}: {', '.join(unknown)}")
    if not chosen:
        raise ValueError(f"в канале {channel} нет героев")
    shown = []
    for cid in chosen:
        path = cast_image(channel, cid, root)
        if not path.exists():
            raise ValueError(f"нет картинки героя {cid}: {path}")
        shown.append((cid, Image.open(path).convert("RGB")))
    cell_h = SHEET_H + 2 * SHEET_LABEL_PX
    font = _caption_font(SHEET_LABEL_PX - 4)
    sheet = Image.new("RGB", (len(shown) * SHEET_W, cell_h), "white")
    painter = ImageDraw.Draw(sheet)
    for i, (cid, image) in enumerate(shown):
        x = i * SHEET_W
        scale = min(SHEET_W / image.width, SHEET_H / image.height)
        size = (max(1, int(image.width * scale)), max(1, int(image.height * scale)))
        sheet.paste(image.resize(size), (x + (SHEET_W - size[0]) // 2, 0))
        rec = cast[cid]
        text = f"{rec.get('name', cid)} ({cid}, {rec.get('role', '')})"
        painter.text((x + 6, SHEET_H + 8), text, fill="black", font=font)
        if rec.get("pending"):
            painter.text((x + 6, SHEET_H + 8 + SHEET_LABEL_PX), "ещё не утверждён", fill="gray", font=font)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"cast_{channel}.jpg"
    part = out_dir / f"cast_{channel}.jpg.part"
    sheet.save(part, format="JPEG", quality=88)
    part.replace(out)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Листы рисованных кадров запуска")
    ap.add_argument("--run", required=True)
    ap.add_argument("--cast", help="лист героев этого канала")
    ap.add_argument("--ids", help="только эти герои через запятую, например zhenya,kostya")
    ap.add_argument("--sheets", action="store_true", help="собрать листы по 12 кадров")
    ap.add_argument("--chapter", help="только сцены этой главы")
    ap.add_argument("--scenes", help="только эти сцены через запятую, например 2-3,2-7")
    args = ap.parse_args(argv)
    if args.cast:
        ids = [s.strip() for s in args.ids.split(",") if s.strip()] if args.ids else None
        try:
            print(make_cast_sheet(args.cast, Path(args.run) / "assets" / "graphics" / "sheets", ids))
        except (OSError, ValueError) as e:
            print(str(e), file=sys.stderr)
            return 2
        return 0
    if not args.sheets:
        ap.error("укажите --sheets или --cast")
    only = [s.strip() for s in args.scenes.split(",") if s.strip()] if args.scenes else None
    try:
        for path in make_sheets(Path(args.run), chapter=args.chapter, scenes=only):
            print(path)
    except (OSError, ValueError, KeyError) as e:
        print(str(e), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
