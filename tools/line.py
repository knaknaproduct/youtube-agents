"""Формат line-story: кадр-мультфильм тонкой чёрной линией на белом.

Описание сцены (visual.spec) перечисляет детали кадра и действия. Момент действия задаётся словом
из реплики («at»: «кредит») или секундой от начала сцены; слово переводится во время по его месту в
реплике, поэтому после озвучки действия попадают в голос. Линия неподвижна: двигаются только
действия. Кадры рисует Chrome по 16 штук за запуск, одинаковые кадры рисуются один раз."""
from __future__ import annotations

import argparse
import functools
import hashlib
import math
import random
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

W, H = 1920, 1080
FLOOR = 900
FPS = 12                 # рисованная анимация «через кадр»
GRID = 4                 # кадров в ряду листа: один запуск Chrome рисует GRID×GRID кадров
INK = "#111111"
PAPER = "#fdfdfb"
TITLE_FONT = "Golos Text"
LABEL_FONT = "Neucha"
LABEL_FONT_FILE = "Neucha-Regular.ttf"
PROPS = Path("assets/line/props")
CHROME_TIMEOUT_SEC = 240
VERSION = 1              # меняется вместе с рисовкой: старые ролики сцен перерисуются

KINDS = ("figure", "note", "sign", "label", "arrow", "pie", "bars", "prop", "svg", "crowd")
ENTERS = ("pop", "draw", "fade", "none")
MOODS = ("smile", "neutral", "sad", "shock")
WEAR = ("glasses", "tie", "beads", "cap", "crown", "bun", "hair", "mustache")
ACTION_KEYS = ("x", "y", "rotate", "scale", "arms", "mood", "jump", "share", "hide", "attach", "lines", "text", "dur")
NUMERIC = ("x", "y", "rotate", "scale", "share")
ENTER_SEC = 0.35
ACTION_SEC = 0.5
JUMP_PX = 45

# Человечек: голова и тело одним контуром, руки-лопатки из плеча (утверждён 2026-11-17).
HERO = {"r": 78, "hw": 62, "neck": 40, "h": 520, "slit": 78, "arm": 165, "aw": 32}
REST_ARM = 22  # угол опущенной руки


# ---------- плавности ----------

def _clamp(u: float) -> float:
    return max(0.0, min(1.0, u))


def ease_out(u: float) -> float:
    return 1 - (1 - _clamp(u)) ** 3


def ease_back(u: float) -> float:
    """Появление с лёгким перелётом: 0 → 1.08 → 1."""
    u = _clamp(u)
    if u <= 0:
        return 0.0
    c = 1.9
    return 1 + (c + 1) * (u - 1) ** 3 + c * (u - 1) ** 2


# ---------- время ----------

def resolve_at(at, voiceover: str, sec: float) -> float:
    """Секунда от начала сцены: число как есть, слово — по его месту в реплике."""
    if at is None:
        return 0.0
    if isinstance(at, (int, float)):
        return float(at)
    text = (voiceover or "").lower()
    pos = text.find(str(at).lower().strip())
    if pos < 0:
        raise ValueError(f"нет слова «{at}» в реплике")
    return round(pos / max(1, len(text)) * sec, 3)


# ---------- текст ----------

@functools.lru_cache(maxsize=None)
def _font(size: int):
    from PIL import ImageFont

    from tools.channels import FONT_DIR
    try:
        return ImageFont.truetype(str(FONT_DIR / LABEL_FONT_FILE), size)
    except OSError:
        return None


def text_width(text: str, size: int) -> float:
    font = _font(size)
    return font.getlength(text) if font else len(text) * size * 0.55


def _text(x, y, value, size, font=LABEL_FONT, weight=400, anchor="middle") -> str:
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-family="{font}" font-weight="{weight}" font-size="{size}" '
            f'text-anchor="{anchor}" fill="{INK}" stroke="none">{escape(str(value))}</text>')


# ---------- человечек ----------

def _cubic(p0, p1, p2, p3, n=16):
    return [tuple((1 - t) ** 3 * a + 3 * (1 - t) ** 2 * t * b + 3 * (1 - t) * t * t * c + t ** 3 * d
                  for a, b, c, d in zip(p0, p1, p2, p3)) for t in (i / n for i in range(1, n + 1))]


@functools.lru_cache(maxsize=None)
def body_shape(r=HERO["r"], hw=HERO["hw"], neck=HERO["neck"], h=HERO["h"], slit=HERO["slit"]):
    """Контур головы и тела: путь SVG, многоугольник для «точка внутри», центр головы, уровень плеча."""
    cy = -(h - r)
    ny = cy + math.sqrt(r * r - neck * neck)
    sh = ny + 22
    left = [  # левая половина от шеи вниз до разреза
        ("C", (-neck - 4, ny + 12), (-hw + 4, sh - 6), (-hw + 2, sh + 30)),
        ("L", (-hw, -46)),
        ("C", (-hw, -8), (-hw + 18, 0), (-hw / 2, 0)),
        ("C", (-14, 0), (-9, -10), (-6, -26)),
        ("L", (0, -slit)),
    ]
    ends = [(-neck, ny)] + [seg[-1] for seg in left]
    mirror = lambda q: (-q[0], q[1])  # noqa: E731
    right = []
    for i in range(len(left) - 1, -1, -1):
        kind, *pts = left[i]
        right.append(("C", mirror(pts[1]), mirror(pts[0]), mirror(ends[i])) if kind == "C" else ("L", mirror(ends[i])))
    segs = left + right
    d = f"M {-neck},{ny:.1f} " + " ".join(f"{k} " + " ".join(f"{x:.1f},{y:.1f}" for x, y in pts) for k, *pts in segs)
    d += f" A {r},{r} 0 1 0 {-neck},{ny:.1f} Z"
    poly = [(-neck, ny)]
    for kind, *pts in segs:
        poly += _cubic(poly[-1], *pts) if kind == "C" else [pts[0]]
    a0 = math.atan2(ny - cy, neck)
    span = (a0 - math.atan2(ny - cy, -neck) + 2 * math.pi) % (2 * math.pi)
    poly += [(r * math.cos(a0 - span * i / 32), cy + r * math.sin(a0 - span * i / 32)) for i in range(1, 33)]
    return d, tuple(poly), cy, sh


def _inside(pt, poly) -> bool:
    x, y = pt
    res = False
    j = len(poly) - 1
    for i in range(len(poly)):
        (xi, yi), (xj, yj) = poly[i], poly[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            res = not res
        j = i
    return res


def _pivot(side: int) -> tuple[float, float]:
    _, _, _, sh = body_shape()
    return side * (HERO["hw"] - 24), sh + 6


@functools.lru_cache(maxsize=4096)
def arm_path(side: int, angle: float) -> str:
    """Рука от плеча. Края начинаются там, где выходят из контура тела: стык с плечом без шва.
    angle: 0 — висит, 90 — в сторону, 140 — вверх."""
    _, poly, _, _ = body_shape()
    px, py = _pivot(side)
    a = math.radians(angle if side < 0 else -angle)
    c, s = math.cos(a), math.sin(a)
    w, length = HERO["aw"], HERO["arm"]
    end = length - w / 2

    def at(x, y):
        return px + x * c - y * s, py + x * s + y * c

    starts = []
    for off in (-w / 2, w / 2):
        t = end
        while t > -120 and not _inside(at(off, t), poly):
            t -= 1
        starts.append(t + 1)
    (ax, ay), (bx, by) = at(-w / 2, starts[0]), at(-w / 2, end)
    (cx, cy), (dx, dy) = at(w / 2, end), at(w / 2, starts[1])
    return f'<path d="M {ax:.1f},{ay:.1f} L {bx:.1f},{by:.1f} A {w / 2},{w / 2} 0 0 0 {cx:.1f},{cy:.1f} L {dx:.1f},{dy:.1f}"/>'


def hand_point(side: int, angle: float) -> tuple[float, float]:
    """Центр кисти относительно ступней фигуры с масштабом 1."""
    px, py = _pivot(side)
    a = math.radians(angle if side < 0 else -angle)
    t = HERO["arm"] - HERO["aw"] / 2
    return px - t * math.sin(a), py + t * math.cos(a)


def _face(cy, r, mood: str, blink: bool) -> str:
    ex, ey = r * 0.33, cy - r * 0.02
    if mood == "shock":
        eyes = "".join(f'<circle cx="{s * ex:.1f}" cy="{ey:.1f}" r="{r * .14:.1f}"/>'
                       f'<circle cx="{s * ex:.1f}" cy="{ey:.1f}" r="{r * .06:.1f}" fill="{INK}" stroke="none"/>' for s in (-1, 1))
        return eyes + f'<ellipse cx="0" cy="{cy + r * .38:.1f}" rx="{r * .1:.1f}" ry="{r * .15:.1f}"/>'
    if blink:
        eyes = "".join(f'<path d="M {s * ex - 7:.1f},{ey:.1f} L {s * ex + 7:.1f},{ey:.1f}" fill="none"/>' for s in (-1, 1))
    else:
        eyes = "".join(f'<circle cx="{s * ex:.1f}" cy="{ey:.1f}" r="{r * .075:.1f}" fill="{INK}" stroke="none"/>' for s in (-1, 1))
    if mood == "smile":
        mouth = f'<path d="M {-r * .3:.1f},{cy + r * .3:.1f} Q 0,{cy + r * .72:.1f} {r * .3:.1f},{cy + r * .3:.1f} Z"/>'
    elif mood == "sad":
        mouth = f'<path d="M {-r * .2:.1f},{cy + r * .45:.1f} Q 0,{cy + r * .3:.1f} {r * .2:.1f},{cy + r * .45:.1f}" fill="none"/>'
        eyes += "".join(f'<path d="M {s * (ex + 12):.1f},{ey - 14:.1f} L {s * (ex - 8):.1f},{ey - 20:.1f}" fill="none"/>' for s in (-1, 1))
    else:
        mouth = f'<path d="M {-r * .14:.1f},{cy + r * .4:.1f} L {r * .14:.1f},{cy + r * .4:.1f}" fill="none"/>'
    return eyes + mouth


def _wear(name: str, cy: float, r: float, ny: float) -> str:
    top = cy - r
    if name == "glasses":
        ex, ey = r * 0.33, cy - r * 0.02
        return (f'<circle cx="{-ex:.1f}" cy="{ey:.1f}" r="17" fill="none"/><circle cx="{ex:.1f}" cy="{ey:.1f}" r="17" fill="none"/>'
                f'<path d="M {-ex + 17:.1f},{ey:.1f} L {ex - 17:.1f},{ey:.1f}" fill="none"/>')
    if name == "tie":
        return (f'<path d="M -8,{ny + 8:.1f} L 8,{ny + 8:.1f} L 5,{ny + 22:.1f} L 12,{ny + 110:.1f} L 0,{ny + 126:.1f} '
                f'L -12,{ny + 110:.1f} L -5,{ny + 22:.1f} Z"/>')
    if name == "beads":
        return "".join(f'<circle cx="{x:.1f}" cy="{ny + 18 + 10 * math.cos(x / 22):.1f}" r="4.5" fill="{INK}" stroke="none"/>'
                       for x in range(-30, 31, 12))
    if name == "cap":
        return (f'<path d="M {-r * .92:.1f},{cy - r * .35:.1f} Q 0,{top - 18:.1f} {r * .92:.1f},{cy - r * .35:.1f} Z"/>'
                f'<path d="M {r * .6:.1f},{cy - r * .38:.1f} L {r * 1.45:.1f},{cy - r * .3:.1f}" fill="none"/>')
    if name == "crown":
        return (f'<path d="M -40,{top + 8:.1f} L -46,{top - 40:.1f} L -20,{top - 14:.1f} L 0,{top - 48:.1f} '
                f'L 20,{top - 14:.1f} L 46,{top - 40:.1f} L 40,{top + 8:.1f} Z"/>')
    if name == "bun":
        return f'<circle cx="0" cy="{top - 16:.1f}" r="22"/><path d="M -20,{top + 4:.1f} Q 0,{top - 6:.1f} 20,{top + 4:.1f}" fill="none"/>'
    if name == "hair":
        return (f'<path d="M {-r * .95:.1f},{cy - r * .2:.1f} Q {-r * 1.02:.1f},{cy + r * .9:.1f} {-r * .8:.1f},{cy + r * 1.5:.1f}" fill="none"/>'
                f'<path d="M {r * .95:.1f},{cy - r * .2:.1f} Q {r * 1.02:.1f},{cy + r * .9:.1f} {r * .8:.1f},{cy + r * 1.5:.1f}" fill="none"/>'
                f'<path d="M {-r * .95:.1f},{cy - r * .2:.1f} Q 0,{top - 10:.1f} {r * .95:.1f},{cy - r * .2:.1f}" fill="none"/>')
    if name == "mustache":
        return f'<path d="M -22,{cy + r * .22:.1f} Q -10,{cy + r * .1:.1f} 0,{cy + r * .2:.1f} Q 10,{cy + r * .1:.1f} 22,{cy + r * .22:.1f}" fill="none"/>'
    raise ValueError(f"неизвестная одежда {name}")


@functools.lru_cache(maxsize=4096)
def figure_svg(mood: str, la: float, ra: float, blink: bool, wear: tuple) -> str:
    """Человечек ступнями в (0, 0), масштаб 1."""
    d, _, cy, _ = body_shape()
    ny = cy + math.sqrt(HERO["r"] ** 2 - HERO["neck"] ** 2)
    behind = "".join(_wear(w, cy, HERO["r"], ny) for w in wear if w == "bun")
    front = "".join(_wear(w, cy, HERO["r"], ny) for w in wear if w != "bun")
    return (f'{behind}<path d="{d}"/>{arm_path(-1, round(la, 1))}{arm_path(1, round(ra, 1))}'
            f'{_face(cy, HERO["r"], mood, blink)}{front}')


# ---------- состояние сцены во времени ----------

def _base(item: dict) -> dict:
    st = dict(item)
    st.setdefault("x", 0.0)
    st.setdefault("y", FLOOR if item["kind"] in ("figure", "prop", "crowd") else 0.0)
    st.setdefault("rotate", 0.0)
    st.setdefault("scale", 1.0)
    st.setdefault("hide", False)
    if item["kind"] == "figure":
        st.setdefault("mood", "neutral")
        st["arms"] = list(item.get("arms") or [REST_ARM, REST_ARM])
        st["lift"] = 0.0
    return st


def _hand_xy(fig: dict, side: str) -> tuple[float, float]:
    s = fig["scale"]
    hx, hy = hand_point(-1 if side == "left" else 1, fig["arms"][0 if side == "left" else 1])
    return fig["x"] + s * hx, fig["y"] - fig.get("lift", 0.0) + s * hy


def scene_state(spec: dict, t: float, times: dict) -> dict:
    """Детали кадра с их свойствами на секунде t. times: заранее посчитанные секунды «at»."""
    items = spec.get("items") or []
    state = {it.get("id") or f"_{i}": _base(it) for i, it in enumerate(items)}
    for n, act in enumerate(spec.get("actions") or []):
        start = times[("action", n)]
        if t < start:
            continue
        st = state[act["target"]]
        u = (t - start) / float(act.get("dur", ACTION_SEC))
        e = ease_out(u)
        if "attach" in act:  # снять с руки: дальше деталь движется от того места, где была
            if st.get("attach") and not act["attach"]:
                fig_id, side = st["attach"].split(":")
                hx, hy = _hand_xy(state[fig_id], side)
                st["x"], st["y"] = hx + st.get("dx", 0), hy + st.get("dy", 0)
            st["attach"] = act["attach"]
        for key in NUMERIC:
            if key in act:
                st[key] = st[key] + (float(act[key]) - st[key]) * e
        if "arms" in act:
            st["arms"] = [a + (float(b) - a) * e for a, b in zip(st["arms"], act["arms"])]
        if "jump" in act and act["jump"]:
            st["lift"] = JUMP_PX * math.sin(math.pi * _clamp((t - start) / 0.35))
        for key in ("mood", "lines", "text"):
            if key in act:
                st[key] = act[key]
        if act.get("hide"):
            st["fade"] = 1 - e
    for key, st in state.items():
        st["shown"] = 0.0 if t < times[("item", key)] else min(1.0, (t - times[("item", key)]) / ENTER_SEC)
    return state


# ---------- детали ----------

def _transform(st: dict, x=None, y=None) -> str:
    x = st["x"] if x is None else x
    y = st["y"] if y is None else y
    return f'translate({x:.1f} {y:.1f}) rotate({st["rotate"]:.1f}) scale({st["scale"]:.3f})'


def _note(st: dict) -> str:
    lines = st.get("lines") or []
    sizes = [34] + [54] * (len(lines) - 1) if len(lines) > 1 else [48]
    w = max(text_width(s, z) for s, z in zip(lines, sizes)) + 60 if lines else 200
    h = sum(z + 16 for z in sizes) + 24
    out = f'<rect x="{-w / 2:.1f}" y="{-h / 2:.1f}" width="{w:.1f}" height="{h:.1f}"/>'
    y = -h / 2 + 18
    for s, z in zip(lines, sizes):
        y += z + 12
        out += _text(0, y - 6, s, z)
    return out


def _sign(st: dict) -> str:
    size = st.get("size", 40)
    w = text_width(st.get("text", ""), size) + 34
    out = ""
    if st.get("pole"):
        out += f'<path d="M 0,{size / 2 + 12:.1f} L 0,{size / 2 + 12 + st["pole"]:.1f}" fill="none"/>'
    out += f'<rect x="{-w / 2:.1f}" y="{-size / 2 - 12:.1f}" width="{w:.1f}" height="{size + 24:.1f}"/>'
    return out + _text(0, size * 0.36, st.get("text", ""), size)


def _label(st: dict) -> str:
    size = st.get("size", 32)
    out = _text(0, 0, st.get("text", ""), size, TITLE_FONT if st.get("bold") else LABEL_FONT, 800 if st.get("bold") else 400)
    if st.get("to"):
        tx, ty = st["to"][0] - st["x"], st["to"][1] - st["y"]
        sy = 10 if ty > 0 else -size - 6
        out += _arrow_path(0, sy, tx, ty, 0, 1.0, 2.4)
    return out


def _arrow_path(x1, y1, x2, y2, bend, u, width=3.0) -> str:
    if u <= 0:
        return ""
    mx, my = (x1 + x2) / 2, (y1 + y2) / 2
    length = math.hypot(x2 - x1, y2 - y1) or 1
    nx, ny = -(y2 - y1) / length, (x2 - x1) / length
    cx, cy = mx + nx * bend, my + ny * bend
    out = (f'<path d="M {x1:.1f},{y1:.1f} Q {cx:.1f},{cy:.1f} {x2:.1f},{y2:.1f}" pathLength="1" '
           f'stroke-dasharray="1 1" stroke-dashoffset="{1 - _clamp(u):.3f}" fill="none" stroke-width="{width}"/>')
    if u >= 0.95:
        a = math.atan2(y2 - cy, x2 - cx)
        pts = [(x2 - 22 * math.cos(a + s), y2 - 22 * math.sin(a + s)) for s in (0.45, -0.45)]
        out += (f'<path d="M {pts[0][0]:.1f},{pts[0][1]:.1f} L {x2:.1f},{y2:.1f} L {pts[1][0]:.1f},{pts[1][1]:.1f}" '
                f'fill="none" stroke-width="{width}"/>')
    return out


def _pie(st: dict) -> str:
    r = st.get("r", 90)
    share = _clamp(st.get("share", 0.0))
    out = f'<circle cx="0" cy="0" r="{r}"/>'
    if share >= 0.999:
        out += f'<circle cx="0" cy="0" r="{r}" fill="{INK}"/>'
    elif share > 0.001:
        a = 2 * math.pi * share
        out += (f'<path d="M 0,0 L 0,{-r} A {r},{r} 0 {1 if share > .5 else 0} 1 {r * math.sin(a):.1f},{-r * math.cos(a):.1f} Z" '
                f'fill="{INK}"/>')
    if st.get("text"):
        out += _text(0, r + 46, st["text"], 30)
    return out


def _bars(st: dict, grow: float) -> str:
    bars = st.get("bars") or []
    top = max((float(b.get("value", 0)) for b in bars), default=1) or 1
    h_max, w, gap = st.get("height", 320), st.get("w", 110), st.get("gap", 70)
    out = ""
    for i, b in enumerate(bars):
        h = h_max * float(b.get("value", 0)) / top * grow
        x = i * (w + gap)
        out += f'<rect x="{x}" y="{-h:.1f}" width="{w}" height="{h:.1f}" fill="{INK if b.get("fill") else "#fff"}"/>'
        if b.get("label"):
            out += _text(x + w / 2, 14 + int(st.get("lsize", 28)), b["label"], int(st.get("lsize", 28)))
        if b.get("top") and grow >= 1:
            out += _text(x + w / 2, -h - 16, b["top"], int(st.get("tsize", 30)))
    return out


@functools.lru_cache(maxsize=None)
def _prop_markup(name: str, root: str) -> str:
    path = Path(root) / f"{name}.svg"
    if not path.is_file():
        raise ValueError(f"нет предмета {name}: файл {path}")
    text = path.read_text("utf-8")
    m = re.search(r"<svg[^>]*>(.*)</svg>", text, re.S)
    return m.group(1) if m else text


def _crowd(st: dict) -> str:
    rng = random.Random(st.get("seed", 1))
    n = int(st.get("count", 8))
    x0, x1 = st.get("from", 100), st.get("to", 1800)
    s = st.get("size", 0.35)
    out = ""
    for i in range(n):
        x = x0 + (x1 - x0) * (i / max(1, n - 1))
        wear = tuple(w for w in (rng.choice((None, "hair", "cap", "bun", "glasses", None)),) if w)
        mood = rng.choice(("neutral", "neutral", "smile", "sad"))
        out += f'<g transform="translate({x - st["x"]:.1f} 0) scale({s})">{figure_svg(mood, REST_ARM, REST_ARM, False, wear)}</g>'
    return out


def _item_svg(st: dict, state: dict, t: float, props_root: str) -> str:
    if st["shown"] <= 0 or st.get("fade", 1.0) <= 0:
        return ""
    kind = st["kind"]
    enter = st.get("enter", "pop" if st.get("at") else "none")
    k = st["shown"]
    opacity = st.get("fade", 1.0)
    x, y = st["x"], st["y"]
    if st.get("attach"):
        fig_id, side = st["attach"].split(":")
        hx, hy = _hand_xy(state[fig_id], side)
        x, y = hx + st.get("dx", 0), hy + st.get("dy", 0)
    if kind == "figure":
        blink = (t * 1000 + hash(st.get("id", "")) % 997) % 3700 < 110 and st.get("mood") != "shock"
        body = figure_svg(st["mood"], st["arms"][0], st["arms"][1], blink, tuple(st.get("wear") or ()))
        if st.get("label"):
            body += _text(0, 54 / st["scale"], st["label"], int(34 / st["scale"]))
        y -= st.get("lift", 0.0)
    elif kind == "note":
        body = _note(st)
    elif kind == "sign":
        body = _sign(st)
    elif kind == "label":
        body = _label(st)
    elif kind == "arrow":
        u = k if enter == "draw" else 1.0
        (x1, y1), (x2, y2) = st["from"], st["to"]
        return f'<g opacity="{opacity:.2f}">{_arrow_path(x1, y1, x2, y2, st.get("bend", 60), u)}</g>'
    elif kind == "pie":
        body = _pie(st)
    elif kind == "bars":
        body = _bars(st, ease_out(k) if enter == "draw" else 1.0)
    elif kind == "prop":
        body = _prop_markup(st["name"], props_root)
    elif kind == "svg":
        body = st.get("markup", "")
    elif kind == "crowd":
        body = _crowd(st)
    else:
        raise ValueError(f"неизвестная деталь {kind}")
    if st.get("flip"):
        body = f'<g transform="scale(-1 1)">{body}</g>'
    scale = ease_back(k) if enter == "pop" else 1.0
    if enter == "fade":
        opacity *= k
    inner = f'<g transform="{_transform(st, x, y)}">{body}</g>'
    if scale != 1.0:
        inner = f'<g transform="translate({x:.1f} {y:.1f}) scale({scale:.3f}) translate({-x:.1f} {-y:.1f})">{inner}</g>'
    return inner if opacity >= 0.999 else f'<g opacity="{opacity:.2f}">{inner}</g>'


def _title(spec: dict, t: float, times: dict) -> str:
    titles = spec.get("title") or []
    if isinstance(titles, str):
        titles = [{"text": titles}]
    current = ""
    for n, tt in enumerate(titles):
        if t >= times[("title", n)]:
            current = tt.get("text", "")
    lines = [s for s in current.split("|") if s]
    return "".join(_text(W / 2, 118 + i * 80, s, 72, TITLE_FONT, 800) for i, s in enumerate(lines))


def frame_svg(spec: dict, t: float, times: dict, props_root: str = str(PROPS), inner_only: bool = False) -> str:
    state = scene_state(spec, t, times)
    body = "".join(_item_svg(st, state, t, props_root) for st in state.values())
    floor = "" if spec.get("floor") is False else \
        f'<path d="M 0,{spec.get("floor", FLOOR)} L {W},{spec.get("floor", FLOOR)}" fill="none" stroke-width="2.5"/>'
    content = (f'<rect width="{W}" height="{H}" fill="{PAPER}"/>'
               f'<g fill="#fff" stroke="{INK}" stroke-width="2.8" stroke-linejoin="round" stroke-linecap="round">{floor}{body}</g>'
               f'{_title(spec, t, times)}')
    if inner_only:
        return content
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">{content}</svg>'


def event_times(spec: dict, voiceover: str, sec: float) -> dict:
    """Секунды всех «at» сцены: появления деталей, смены заголовка, действия."""
    times = {}
    for i, it in enumerate(spec.get("items") or []):
        times[("item", it.get("id") or f"_{i}")] = resolve_at(it.get("at"), voiceover, sec)
    titles = spec.get("title") or []
    for n, tt in enumerate([titles] if isinstance(titles, str) else titles):
        times[("title", n)] = resolve_at(None if isinstance(tt, str) else tt.get("at"), voiceover, sec)
    for n, act in enumerate(spec.get("actions") or []):
        times[("action", n)] = resolve_at(act.get("at"), voiceover, sec)
    return times


# ---------- проверка описания ----------

def check_line_spec(spec: dict, voiceover: str, props_root: Path = PROPS) -> list[str]:
    errs: list[str] = []
    if not isinstance(spec, dict):
        return ["описание кадра должно быть объектом"]
    items = spec.get("items") or []
    if not items:
        errs.append("в кадре нет деталей (items)")
    ids = {}
    for i, it in enumerate(items):
        kind = it.get("kind")
        name = it.get("id") or f"#{i + 1}"
        if kind not in KINDS:
            errs.append(f"деталь {name}: неизвестный вид {kind!r}, есть {', '.join(KINDS)}")
            continue
        if it.get("id"):
            if it["id"] in ids:
                errs.append(f"деталь {name}: повтор id")
            ids[it["id"]] = it
        if it.get("enter") and it["enter"] not in ENTERS:
            errs.append(f"деталь {name}: неизвестное появление {it['enter']!r}")
        if kind == "figure":
            if it.get("mood", "neutral") not in MOODS:
                errs.append(f"деталь {name}: настроение {it.get('mood')!r}, есть {', '.join(MOODS)}")
            errs += [f"деталь {name}: неизвестная одежда {w!r}" for w in it.get("wear") or [] if w not in WEAR]
        if kind == "arrow" and not (it.get("from") and it.get("to")):
            errs.append(f"деталь {name}: у стрелки нужны from и to")
        if kind == "prop" and not (Path(props_root) / f"{it.get('name')}.svg").is_file():
            errs.append(f"деталь {name}: нет предмета {it.get('name')!r} в {props_root}")
        if kind == "note" and not it.get("lines"):
            errs.append(f"деталь {name}: у бумажки нужны lines")
        if kind in ("sign", "label") and not str(it.get("text") or "").strip():
            errs.append(f"деталь {name}: нет text")
        if kind == "svg":
            try:
                import xml.etree.ElementTree as ET
                ET.fromstring(f'<g xmlns="http://www.w3.org/2000/svg">{it.get("markup", "")}</g>')
            except ET.ParseError as e:
                errs.append(f"деталь {name}: неверная разметка svg: {e}")
    for i, it in enumerate(items):
        if it.get("attach"):
            fig, _, side = str(it["attach"]).partition(":")
            if ids.get(fig, {}).get("kind") != "figure" or side not in ("left", "right"):
                errs.append(f"деталь {it.get('id') or i + 1}: attach пишется «id_человечка:left» или «:right»")
    for n, act in enumerate(spec.get("actions") or [], 1):
        if act.get("target") not in ids:
            errs.append(f"действие {n}: нет детали с id {act.get('target')!r}")
            continue
        unknown = [k for k in act if k not in ("at", "target", *ACTION_KEYS)]
        if unknown:
            errs.append(f"действие {n}: неизвестные поля {', '.join(unknown)}")
        if act.get("mood") and act["mood"] not in MOODS:
            errs.append(f"действие {n}: настроение {act['mood']!r}")
        if "arms" in act and (not isinstance(act["arms"], list) or len(act["arms"]) != 2):
            errs.append(f"действие {n}: arms — два угла [левая, правая]")
    titles = spec.get("title") or []
    for tt in [titles] if isinstance(titles, str) else titles:
        text = tt if isinstance(tt, str) else tt.get("text", "")
        for line in str(text).split("|"):
            if text_width(line, 72) * 1.15 > W - 160:
                errs.append(f"заголовок «{line}» не помещается в строку: перенеси через |")
    try:
        event_times(spec, voiceover, 10.0)
    except ValueError as e:
        errs.append(str(e))
    return errs


def library_digest(spec: dict, props_root: Path = PROPS) -> str:
    h = hashlib.sha256(str(VERSION).encode())
    for it in spec.get("items") or []:
        if it.get("kind") == "prop":
            path = Path(props_root) / f"{it.get('name')}.svg"
            if path.is_file():
                h.update(path.read_bytes())
    return h.hexdigest()


# ---------- отрисовка ----------

def _shoot(svgs: list[str], out_dir: Path, names: list[str]) -> None:
    """Один запуск Chrome рисует до GRID×GRID кадров листом, лист режется на кадры."""
    from PIL import Image

    from tools.common import retry
    from tools.drawing import chrome_path

    chrome = chrome_path()
    if chrome is None:
        raise RuntimeError("нет Chrome: установите браузер Google Chrome")
    cols = min(GRID, len(svgs))
    rows = math.ceil(len(svgs) / cols)
    tiles = "".join(f'<svg x="{(i % cols) * W}" y="{(i // cols) * H}" width="{W}" height="{H}" viewBox="0 0 {W} {H}">{s}</svg>'
                    for i, s in enumerate(svgs))
    sheet_svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="{cols * W}" height="{rows * H}">{tiles}</svg>'
    with tempfile.TemporaryDirectory() as tmp:
        page, shot = Path(tmp) / "sheet.svg", Path(tmp) / "sheet.png"
        page.write_text(sheet_svg, "utf-8")

        def attempt() -> None:
            shot.unlink(missing_ok=True)
            subprocess.run([str(chrome), "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1",
                            f"--window-size={cols * W},{rows * H}", f"--user-data-dir={tmp}/profile",
                            f"--screenshot={shot}", page.as_uri()], check=True, capture_output=True, timeout=CHROME_TIMEOUT_SEC)
            if not shot.is_file() or shot.stat().st_size == 0:
                raise RuntimeError("Chrome не создал картинку")

        retry(attempt, attempts=3)
        sheet = Image.open(shot).convert("RGB")
        for i, name in enumerate(names):
            x, y = (i % cols) * W, (i // cols) * H
            sheet.crop((x, y, x + W, y + H)).save(out_dir / name)


def render_scene(spec: dict, voiceover: str, sec: float, out: Path, props_root: Path = PROPS) -> Path:
    """Ролик сцены длиной sec: кадры 12 в секунду, одинаковые кадры рисуются один раз."""
    import xml.etree.ElementTree as ET

    out = Path(out)
    times = event_times(spec, voiceover, sec)
    count = max(1, math.ceil(sec * FPS))
    frames = [frame_svg(spec, k / FPS, times, str(props_root), inner_only=True) for k in range(count)]
    order: list[str] = []
    index: dict[str, int] = {}
    seq = []
    for f in frames:
        if f not in index:
            index[f] = len(order)
            order.append(f)
        seq.append(index[f])
    try:
        ET.fromstring(f'<svg xmlns="http://www.w3.org/2000/svg">{order[0]}</svg>')
    except ET.ParseError as e:
        raise RuntimeError(f"{out.name}: неверная разметка кадра: {e}") from e
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        batch = GRID * GRID
        for b in range(0, len(order), batch):
            _shoot(order[b:b + batch], tmp, [f"u{i:05d}.png" for i in range(b, min(b + batch, len(order)))])
        lines = []
        run_start = 0
        for k in range(1, count + 1):  # подряд идущие одинаковые кадры склеиваются в один длинный
            if k == count or seq[k] != seq[run_start]:
                lines.append(f"file '{tmp / f'u{seq[run_start]:05d}.png'}'\nduration {(k - run_start) / FPS:.4f}")
                run_start = k
        lines.append(f"file '{tmp / f'u{seq[-1]:05d}.png'}'")
        (tmp / "list.txt").write_text("\n".join(lines), "utf-8")
        part = out.with_suffix(".part.mp4")
        proc = subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0",
                               "-i", str(tmp / "list.txt"), "-vf", "fps=30,format=yuv420p", "-t", f"{sec:.3f}",
                               "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", str(part)],
                              capture_output=True, text=True)
        if proc.returncode != 0:
            part.unlink(missing_ok=True)
            raise RuntimeError(f"{out.name}: ffmpeg: {proc.stderr[-800:]}")
        part.replace(out)
    return out


def scene_sec(scene: dict, config: dict) -> float:
    """Длина ролика сцены: после озвучки — как в сборке, до неё — по оценке реплики."""
    from tools.timing import estimate_sec

    sec = (scene.get("audio") or {}).get("sec")
    base = float(sec) if sec is not None else estimate_sec(scene.get("voiceover") or "")
    return round(base + float(config.get("pause_sec", 0.3)), 3)


# ---------- просмотр анимации ----------

def make_strip(run_dir: Path, scene_id: str, moments: int = 6) -> Path:
    """Лист из нескольких моментов ролика сцены: видно, как идёт анимация."""
    from PIL import Image

    run_dir = Path(run_dir)
    clip = run_dir / "assets" / "graphics" / f"line_{scene_id}.mp4"
    if not clip.is_file():
        raise ValueError(f"нет ролика сцены {scene_id}: запусти python3 -m tools.graphics --run \"{run_dir}\"")
    from tools.probe import clip_duration
    dur = clip_duration(clip)
    tw, th = 640, 360
    sheet = Image.new("RGB", (tw * 3, th * math.ceil(moments / 3)), "white")
    with tempfile.TemporaryDirectory() as tmp:
        for i in range(moments):
            at = dur * (i + 0.5) / moments
            png = Path(tmp) / f"m{i}.png"
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{at:.2f}", "-i", str(clip), "-frames:v", "1",
                            "-vf", f"scale={tw}:{th}", str(png)], check=True, capture_output=True)
            sheet.paste(Image.open(png).convert("RGB"), ((i % 3) * tw, (i // 3) * th))
    out = run_dir / "assets" / "graphics" / "sheets" / f"strip_{scene_id}.jpg"
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out, quality=88)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Просмотр анимации сцен формата line-story")
    ap.add_argument("--run", required=True)
    ap.add_argument("--strip", required=True, help="сцены через запятую: лист из 6 моментов каждой")
    args = ap.parse_args(argv)
    try:
        for sid in [s.strip() for s in args.strip.split(",") if s.strip()]:
            print(make_strip(Path(args.run), sid))
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        print(str(e), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
