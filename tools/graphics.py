"""Заставки глав, графики, таймлайны и карты: кадры рисует matplotlib, кодирует ffmpeg."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Callable

from matplotlib.collections import PolyCollection
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.font_manager import FontProperties
from matplotlib.patches import Rectangle
from matplotlib.ticker import FuncFormatter

from tools.channels import FONT_DIR, load_style
from tools.common import effective_config, effective_style, find_scene, iter_scenes, load_config, load_timeline, save_timeline, write_status
from tools.drawing import library_digest, render_drawing
from tools import line
from tools.paint import paint_path
from tools.geo import GEO_FILE, largest_ring, load_countries, ring_box

WIDTH, HEIGHT, FPS = 1920, 1080, 30
ANIM_SEC = 3.0   # анимация занимает начало клипа, дальше кадр держится: так рисуется быстро
CARD_ANIM_SEC = 1.0
WORLD = (-180.0, -60.0, 180.0, 85.0)
RATIO = WIDTH / HEIGHT
STATE_FILE = "drawn.json"


def format_value(value: float) -> str:
    return f"{value:g}".replace(".", ",")


def _hex(rgb: str) -> str:
    return f"#{rgb}"


def channel_font(style: dict) -> FontProperties:
    path = FONT_DIR / style["font_file"]
    if not path.exists():
        raise RuntimeError(f"нет файла шрифта {style['font_file']} в {FONT_DIR}")
    return FontProperties(fname=str(path))


def _encoder_cmd(out: Path, frames: int, sec: float) -> list[str]:
    hold = max(0.0, sec - frames / FPS)
    return ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{WIDTH}x{HEIGHT}", "-r", str(FPS), "-i", "-",
            "-vf", f"tpad=stop_mode=clone:stop_duration={hold:.3f}", "-t", f"{sec:.3f}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", str(out)]


def _ease(t: float) -> float:
    return t * t * (3 - 2 * t)


def _animate(draw: Callable[[Figure, float], None], style: dict, sec: float, out: Path,
             anim_sec: float = ANIM_SEC) -> Path:
    """draw(fig, t) рисует кадр; t меняется от 0 до 1 за время анимации."""
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_suffix(".part.mp4")
    frames = max(1, round(min(sec, anim_sec) * FPS))
    fig = Figure(figsize=(WIDTH / 100, HEIGHT / 100), dpi=100, facecolor=_hex(style["background"]))
    canvas = FigureCanvasAgg(fig)
    proc = subprocess.Popen(_encoder_cmd(part, frames, sec), stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        try:
            for i in range(frames):
                fig.clear()
                draw(fig, _ease((i + 1) / frames))
                canvas.draw()
                proc.stdin.write(canvas.buffer_rgba())
            proc.stdin.close()
        except BrokenPipeError:
            pass
        error = proc.stderr.read().decode("utf-8", "replace")
        if proc.wait() != 0:
            raise RuntimeError(f"не удалось записать графику: {error[-500:]}")
        os.replace(part, out)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        proc.stderr.close()
        part.unlink(missing_ok=True)
    return out


def _title(fig: Figure, text: str, style: dict, font: FontProperties) -> None:
    fig.text(0.05, 0.9, text, color=_hex(style["text"]), fontproperties=font, fontsize=44, va="center")


def render_card(title: str, number: int, style: dict, sec: float, out: Path) -> Path:
    font = channel_font(style)

    def draw(fig: Figure, t: float) -> None:
        fig.text(0.5, 0.64, f"Глава {number}", color=_hex(style["accent"]), fontproperties=font,
                 fontsize=34, ha="center", alpha=t)
        fig.text(0.5, 0.48, textwrap.fill(title, 30), color=_hex(style["text"]), fontproperties=font,
                 fontsize=68, ha="center", va="center", alpha=t, linespacing=1.15)
        fig.add_artist(Rectangle((0.5 - 0.15 * t, 0.3), 0.3 * t, 0.006, transform=fig.transFigure,
                                 color=_hex(style["accent"])))

    return _animate(draw, style, sec, out, CARD_ANIM_SEC)


def _style_axes(ax, style: dict, font: FontProperties) -> None:
    ax.set_facecolor(_hex(style["background"]))
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(_hex(style["muted"]))
    ax.tick_params(colors=_hex(style["muted"]), labelsize=22)
    for label in ax.get_xticklabels() + ax.get_yticklabels():
        label.set_fontproperties(font)
        label.set_fontsize(24)


def render_chart(spec: dict, style: dict, sec: float, out: Path) -> Path:
    x, y, kind = [str(v) for v in spec["x"]], [float(v) for v in spec["y"]], spec["kind"]
    if len(x) != len(y) or not x:
        raise ValueError("график: x и y должны быть непустыми и одной длины")
    if kind not in ("bar", "line"):
        raise ValueError(f"неизвестный вид графика: {kind}")
    font = channel_font(style)
    top = max(max(y), 0) * 1.15 or 1.0
    bottom = min(min(y), 0) * 1.15
    positions = list(range(len(x)))
    accent = _hex(style["accent"])
    labels = {int(k): str(v) for k, v in (spec.get("labels") or {}).items()}

    def draw(fig: Figure, t: float) -> None:
        _title(fig, spec["title"], style, font)
        ax = fig.add_axes((0.08, 0.13, 0.86, 0.66))
        ax.set_xlim(-0.6, len(x) - 0.4)
        ax.set_ylim(bottom, top)
        ax.set_xticks(positions, x)
        ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: format_value(round(v, 6))))
        ax.set_ylabel(spec.get("unit", ""), color=_hex(style["muted"]), fontproperties=font, fontsize=24)
        if kind == "bar":
            ax.bar(positions, [v * t for v in y], color=accent, width=0.6)
            for pos, value in zip(positions, y):
                ax.text(pos, value * t, labels.get(pos, format_value(value)), color=_hex(style["text"]), fontproperties=font,
                        fontsize=26, ha="center", va="bottom", alpha=t)
        else:
            shown = max(1, round(t * (len(x) - 1)) + 1)
            ax.plot(positions[:shown], y[:shown], color=accent, linewidth=6, marker="o", markersize=12)
        _style_axes(ax, style, font)

    return _animate(draw, style, sec, out)


def render_timeline(spec: dict, style: dict, sec: float, out: Path) -> Path:
    events = spec.get("events") or []
    if not events:
        raise ValueError("таймлайн: пустой список events")
    font = channel_font(style)
    n = len(events)
    accent, text, muted = _hex(style["accent"]), _hex(style["text"]), _hex(style["muted"])

    def draw(fig: Figure, t: float) -> None:
        _title(fig, spec["title"], style, font)
        ax = fig.add_axes((0.05, 0.1, 0.9, 0.7))
        ax.set_xlim(-0.6, n - 0.4)
        ax.set_ylim(-1, 1)
        ax.set_axis_off()
        ax.plot([-0.5, -0.5 + t * n], [0, 0], color=muted, linewidth=4)
        for i, event in enumerate(events):
            alpha = max(0.0, min(1.0, t * n - i))
            if alpha == 0:
                continue
            up = 1 if i % 2 == 0 else -1
            ax.scatter([i], [0], s=320, color=accent, alpha=alpha, zorder=3)
            ax.text(i, 0.22 * up, str(event["year"]), color=accent, fontproperties=font, fontsize=38,
                    ha="center", va="center", alpha=alpha)
            ax.text(i, 0.52 * up, textwrap.fill(str(event["label"]), 18), color=text, fontproperties=font,
                    fontsize=28, ha="center", va="center", alpha=alpha)

    return _animate(draw, style, sec, out)


def _fit_box(box: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    """Рамка вокруг нужной области с полями и пропорциями кадра."""
    x0, y0, x1, y1 = box
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    w, h = max(x1 - x0, 8.0) * 1.35, max(y1 - y0, 4.5) * 1.35
    w, h = max(w, h * RATIO), max(h, w / RATIO)
    return cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2


def _focus(rings: list, route: list) -> tuple[float, float, float, float]:
    boxes = [ring_box(r) for r in rings] + ([ring_box(route)] if route else [])
    if not boxes:
        return WORLD
    return (min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes))


def render_map(spec: dict, style: dict, sec: float, out: Path) -> Path:
    countries = load_countries(GEO_FILE)
    highlight = spec.get("highlight") or []
    unknown = [name for name in highlight if name not in countries]
    if unknown:
        raise ValueError(f"на карте нет стран: {', '.join(unknown)} (названия по-английски, как в Natural Earth)")
    route = spec.get("route") or []
    font = channel_font(style)
    base = [ring for name, rings in countries.items() if name not in highlight for ring in rings]
    marked = [ring for name in highlight for ring in countries[name]]
    end = _fit_box(_focus([largest_ring(countries[name]) for name in highlight], route))
    start = _fit_box(WORLD)
    land, accent = _hex(style["muted"]), _hex(style["accent"])

    def draw(fig: Figure, t: float) -> None:
        ax = fig.add_axes((0, 0, 1, 1))
        ax.set_facecolor(_hex(style["background"]))
        ax.set_xlim(start[0] + (end[0] - start[0]) * t, start[2] + (end[2] - start[2]) * t)
        ax.set_ylim(start[1] + (end[1] - start[1]) * t, start[3] + (end[3] - start[3]) * t)
        ax.set_axis_off()
        ax.add_collection(PolyCollection(base, facecolors=land, edgecolors=_hex(style["background"]),
                                         linewidths=0.6, alpha=0.45))
        if marked:
            ax.add_collection(PolyCollection(marked, facecolors=accent, edgecolors=accent, linewidths=0.8))
        if route:
            shown = route[:max(2, round(t * len(route)))]
            ax.plot([p[0] for p in shown], [p[1] for p in shown], color=_hex(style["text"]), linewidth=5,
                    marker="o", markersize=10)
        _title(fig, spec.get("title", ""), style, font)

    return _animate(draw, style, sec, out)


NUMBER_FIT = 0.86   # доля ширины кадра, в которую должна влезать цифра


def _fit_size(text: str, font: FontProperties, size: float, max_frac: float = NUMBER_FIT) -> float:
    """Уменьшает кегль, пока текст шире max_frac ширины кадра."""
    fig = Figure(figsize=(WIDTH / 100, HEIGHT / 100), dpi=100)
    canvas = FigureCanvasAgg(fig)
    renderer = canvas.get_renderer()
    limit = WIDTH * max_frac
    while size > 10:
        probe = fig.text(0, 0, text, fontproperties=font, fontsize=size)
        width = probe.get_window_extent(renderer=renderer).width
        probe.remove()
        if width <= limit:
            break
        size -= 2
    return size


def _need(spec: dict, *keys: str) -> None:
    for key in keys:
        if spec.get(key) in (None, ""):
            raise ValueError(f"карточка цифры: нет поля {key}")


def render_number(spec: dict, style: dict, sec: float, out: Path) -> Path:
    """Крупная цифра: single (value), change (from -> to) или pair (left | right)."""
    kind = spec.get("kind")
    if kind not in ("single", "change", "pair"):
        raise ValueError(f"карточка цифры: неизвестный или пустой kind: {kind!r} (single, change или pair)")
    _need(spec, "label")
    if kind == "single":
        _need(spec, "value")
    elif kind == "change":
        _need(spec, "from", "to")
    else:
        for side in ("left", "right"):
            pair = spec.get(side)
            if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                raise ValueError(f"карточка цифры: {side} должно быть [число, подпись]")
    font = channel_font(style)
    big = _hex(style.get("alarm", "B03A2E") if spec.get("alarm") else style["accent"])
    muted = _hex(style.get("muted") or style["text"])
    text = _hex(style["text"])
    rise = 20 / HEIGHT
    note = str(spec.get("note") or "")
    source = str(spec.get("source_label") or "")
    label = str(spec["label"]).upper()

    if kind == "single":
        value = str(spec["value"])
        size = _fit_size(value, font, 220)
    elif kind == "change":
        old, new = str(spec["from"]), str(spec["to"])
        size = _fit_size(new, font, 220)
        old_size = _fit_size(old, font, 110)
    else:
        sides = [(str(spec[k][0]), str(spec[k][1])) for k in ("left", "right")]
        size = min(_fit_size(n, font, 190, 0.40) for n, _ in sides)

    def ramp(t: float, delay: float = 0.0) -> float:
        return max(0.0, min(1.0, (t - delay) / (1 - delay)))

    def put(fig: Figure, x: float, y: float, s: str, color: str, fs: float, a: float, **kw) -> None:
        fig.text(x, y - rise * (1 - a), s, color=color, fontproperties=font, fontsize=fs,
                 ha="center", va="center", alpha=a, **kw)

    def draw(fig: Figure, t: float) -> None:
        a = ramp(t)
        put(fig, 0.5, 0.82, textwrap.fill(label, 40), muted, 40, a)
        if kind == "single":
            put(fig, 0.5, 0.5, value, big, size, a)
        elif kind == "change":
            put(fig, 0.5, 0.64, old, muted, old_size, a)
            put(fig, 0.5, 0.36, new, big, size, ramp(t, 0.5))
        else:
            for x, (number, caption) in zip((0.27, 0.73), sides):
                put(fig, x, 0.52, number, big, size, a)
                put(fig, x, 0.30, textwrap.fill(caption, 22), text, 36, a)
        if note:
            put(fig, 0.5, 0.14 if kind != "pair" else 0.16, textwrap.fill(note, 60), text if kind != "pair" else muted, 34, a)
        if source:
            fig.text(0.5, 0.04, source, color=muted, fontproperties=font, fontsize=24, ha="center", va="center", alpha=a)

    return _animate(draw, style, sec, out, CARD_ANIM_SEC)


RENDERERS = {"chart": render_chart, "timeline": render_timeline, "map": render_map, "number": render_number}


def _digest(*parts) -> str:
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def render_run(run_dir: Path, config: dict) -> list[Path]:
    """Рисует заставки и графику запуска. Готовое с теми же данными не перерисовывается."""
    run_dir = Path(run_dir)
    folder = run_dir / "assets" / "graphics"
    state_path = folder / STATE_FILE
    try:
        tl = load_timeline(run_dir)
        config = effective_config(config, tl)
        r = config["render"]
        style = effective_style(load_style(tl["channel"]), config)
        state = json.loads(state_path.read_text("utf-8")) if state_path.exists() else {}
        folder.mkdir(parents=True, exist_ok=True)
        drawn: list[Path] = []

        def fresh(name: str, digest: str) -> bool:
            return state.get(name) == digest and (folder / name).exists()

        def done(name: str, digest: str) -> None:
            state[name] = digest
            state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), "utf-8")
            drawn.append(folder / name)

        card_sec = float(r["card_sec"])
        for number, chapter in enumerate(tl["chapters"], start=1):
            name = f"card_{chapter['id']}.mp4"
            digest = _digest(chapter["title"], number, style, card_sec)
            if not fresh(name, digest):
                render_card(chapter["title"], number, style, card_sec, folder / name)
                done(name, digest)
        graphic_sec = float(r["graphic_sec"])
        for scene in iter_scenes(tl):
            visual = scene["visual"]
            kind = visual["type"]
            if kind == "drawing":
                name = f"drawing_{scene['id']}.png"
                picture = None
                parts = [visual["spec"], config["drawing_font"], library_digest(visual["spec"])]
                if visual["spec"].get("painting"):
                    picture = paint_path(run_dir, scene["id"])
                    if not picture.is_file():
                        raise RuntimeError(f"сцена {scene['id']}: нет рисунка, запусти python3 -m tools.paint --run \"{run_dir}\"")
                    parts.append(hashlib.sha256(picture.read_bytes()).hexdigest())
                digest = _digest(*parts)
                if not fresh(name, digest):
                    if picture is None:
                        render_drawing(visual["spec"], config["drawing_font"], folder / name)
                    else:
                        render_drawing(visual["spec"], config["drawing_font"], folder / name, picture=picture)
                    done(name, digest)
                visual.update(path=f"assets/graphics/{name}", source="generated")
                continue
            if kind == "line":  # ролик сцены длиной в реплику: после озвучки перерисуется под голос
                name = f"line_{scene['id']}.mp4"
                sec = line.scene_sec(scene, config)
                digest = _digest(visual["spec"], scene.get("voiceover") or "", sec, line.library_digest(visual["spec"]))
                if not fresh(name, digest):
                    line.render_scene(visual["spec"], scene.get("voiceover") or "", sec, folder / name)
                    done(name, digest)
                visual.update(path=f"assets/graphics/{name}", source="generated")
                continue
            if kind not in RENDERERS:
                continue
            name = f"{kind}_{scene['id']}.mp4"
            digest = _digest(visual["spec"], style, graphic_sec)
            if not fresh(name, digest):
                RENDERERS[kind](visual["spec"], style, graphic_sec, folder / name)
                done(name, digest)
            visual.update(path=f"assets/graphics/{name}", source="generated")
        save_timeline(run_dir, tl)
    except Exception as e:
        write_status(run_dir, "graphics", "failed", str(e))
        raise
    write_status(run_dir, "graphics", "done", f"нарисовано: {len(drawn)}")
    return drawn


def _assign(scene: dict, kind: str, spec: dict, data_source: str = "") -> dict:
    query = (scene.get("visual") or {}).get("query")  # по нему script_merge узнаёт назначенный кадр
    scene["visual"] = {"type": kind, "spec": spec, **({"query": query} if query else {})}
    if data_source:
        scene["visual"]["data_source"] = data_source
    return scene["visual"]


def _read_spec(path: Path) -> dict:
    try:
        return json.loads(Path(path).read_text("utf-8"))
    except ValueError as e:
        raise RuntimeError(f"неверный spec в {path}: {e}") from None


def set_visual(run_dir: Path, scene_id: str, kind: str, spec: dict, data_source: str = "") -> dict:
    """Назначает сцене карту, график, таймлайн или рисунок."""
    tl = load_timeline(run_dir)
    visual = _assign(find_scene(tl, scene_id), kind, spec, data_source)
    save_timeline(run_dir, tl)
    return visual


def set_drawings(run_dir: Path, chapter_id: str) -> tuple[list[str], list[str]]:
    """Назначает рисунки всем сценам главы по файлам specs/<сцена>.json за один вызов.
    В формате с line (line-story) сцены получают тип line — кадр-мультфильм.
    Сцены с картой, графиком или таймлайном не трогает: их назначают по одной через --set.
    Возвращает назначенные сцены и сцены без файла описания."""
    run_dir = Path(run_dir)
    tl = load_timeline(run_dir)
    kind = "line" if effective_config(load_config(), tl).get("line") else "drawing"
    chapter = next((ch for ch in tl.get("chapters") or [] if str(ch.get("id")) == str(chapter_id)), None)
    if chapter is None:
        raise RuntimeError(f"В timeline.json нет главы {chapter_id}")
    folder = run_dir / "assets" / "graphics" / "specs"
    done, missing = [], []
    for scene in chapter.get("scenes") or []:
        if (scene.get("visual") or {}).get("type") in RENDERERS:
            continue
        path = folder / f"{scene['id']}.json"
        if not path.exists():
            missing.append(scene["id"])
            continue
        _assign(scene, kind, _read_spec(path))
        done.append(scene["id"])
    save_timeline(run_dir, tl)
    return done, missing


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Заставки, карты, графики и таймлайны запуска")
    ap.add_argument("--run", required=True)
    ap.add_argument("--set", metavar="SCENE", help="назначить сцене графику вместо рисования")
    ap.add_argument("--type", choices=sorted([*RENDERERS, "drawing", "line"]), help="с --set: map, chart, timeline, number, drawing или line")
    ap.add_argument("--spec-file", help="с --set: JSON с параметрами рисунка")
    ap.add_argument("--data-source", default="", help="с --set: ссылка на источник данных из sources.md")
    ap.add_argument("--set-drawings", metavar="CHAPTER",
                    help="назначить рисунки всем сценам главы по specs/<сцена>.json")
    args = ap.parse_args(argv)
    if args.set and not (args.type and args.spec_file):
        ap.error("--set работает вместе с --type и --spec-file")
    try:
        if args.set:
            print(set_visual(Path(args.run), args.set, args.type, _read_spec(Path(args.spec_file)), args.data_source))
        elif args.set_drawings:
            done, missing = set_drawings(Path(args.run), args.set_drawings)
            print(f"глава {args.set_drawings}: назначено рисунков {len(done)}")
            if missing:
                print(f"нет файла описания: {', '.join(missing)}")
                return 1
        else:
            print(f"нарисовано: {len(render_run(Path(args.run), load_config()))}")
    except (OSError, RuntimeError, ValueError, KeyError) as e:
        print(str(e), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
