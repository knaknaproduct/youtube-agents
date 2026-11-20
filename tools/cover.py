"""Обложка ролика: кадр из сцены и крупный заголовок."""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from tools.channels import load_style
from tools.common import effective_config, effective_style, find_scene, iter_scenes, load_config, load_timeline
from tools.probe import clip_duration, ffmpeg_has_subtitles
from tools.render import (
    ASS_EVENT_FORMAT, ASS_STYLE_FORMAT, NO_LIBASS, STILL_TYPES, _ass_color, _ass_style, _esc_filter_value, _resolve,
    accent_last_word,
)

SIDE_MARGIN = 60
BAND_SHARE = 0.42   # доля высоты обложки под светлую полосу с заголовком
BAND_MARGIN = 28


def build_cover_ass(title: str, config: dict, style: dict, band: bool = False) -> str:
    """Заголовок по центру кадра, белый с чёрной обводкой. С `band` он тёмный, без обводки,
    сверху на полосе цвета фона: так в line-story он закрывает собственный заголовок кадра."""
    r = config["render"]
    w, h = int(r["cover_width"]), int(r["cover_height"])
    text = accent_last_word(title, _ass_color(style["accent"]))
    events = []
    if band:
        cover = _ass_style("Cover", style["font"], int(r["cover_title_size_px"]), False, 8, SIDE_MARGIN,
                           BAND_MARGIN, 0, style["text"])
        bh = int(h * BAND_SHARE)
        events.append(f"Dialogue: 0,0:00:00.00,0:00:05.00,Cover,,0,0,0,,"
                      f"{{\\an7\\pos(0,0)\\1c{_ass_color(style['background'])}\\p1}}m 0 0 l {w} 0 {w} {bh} 0 {bh}")
    else:
        cover = _ass_style("Cover", style["font"], int(r["cover_title_size_px"]), False, 5, SIDE_MARGIN, 0,
                           int(r["cover_outline_px"]))
    return "\n".join([
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {w}", f"PlayResY: {h}",
        "WrapStyle: 0", "ScaledBorderAndShadow: yes", "YCbCr Matrix: None", "",
        "[V4+ Styles]", ASS_STYLE_FORMAT,
        cover,
        "", "[Events]", ASS_EVENT_FORMAT,
        *events, f"Dialogue: 1,0:00:00.00,0:00:05.00,Cover,,0,0,0,,{text}",
    ]) + "\n"


def _is_dark(rgb: str) -> bool:
    r, g, b = (int(rgb[i:i + 2], 16) for i in (0, 2, 4))
    return 0.299 * r + 0.587 * g + 0.114 * b < 96


def cover_style(channel_style: dict, style: dict) -> dict:
    """Акцентное слово должно отличаться от остального заголовка и не тонуть в чёрной обводке.
    Формат с тёмным акцентом (line-story рисует чёрным) уступает акцент канала, тёмный канал — белый."""
    if not _is_dark(style["accent"]):
        return style
    accent = channel_style["accent"] if not _is_dark(channel_style["accent"]) else "FFFFFF"
    return {**style, "accent": accent}


def _pick_scene(tl: dict, scene_id: str | None) -> dict:
    if scene_id:
        return find_scene(tl, scene_id)
    for scene in iter_scenes(tl):
        if scene["visual"]["type"] in ("stock", "line", *STILL_TYPES):
            return scene
    raise RuntimeError("нет сцены с видео, фото или рисунком: укажите --scene")


def make_cover(run_dir: Path, config: dict, title: str, scene_id: str | None = None,
               at_sec: float = 2.0, out: Path | None = None) -> Path:
    run_dir = Path(run_dir)
    title = (title or "").strip()
    if not title:
        raise RuntimeError("нет заголовка: укажите --title")
    tl = load_timeline(run_dir)
    scene = _pick_scene(tl, scene_id)
    if not ffmpeg_has_subtitles():
        raise RuntimeError(NO_LIBASS)
    channel_style = load_style(tl["channel"])
    run_config = effective_config(config, tl)
    style = cover_style(channel_style, effective_style(channel_style, run_config))
    band = bool(run_config.get("cover_band"))
    source = _resolve(run_dir, scene["visual"]["path"])
    seek = [] if scene["visual"]["type"] in STILL_TYPES else ["-ss", str(min(at_sec, clip_duration(source) / 2))]
    r = config["render"]
    w, h = int(r["cover_width"]), int(r["cover_height"])
    out = Path(out) if out else run_dir / "cover.jpg"
    tmp = Path(tempfile.mkdtemp(prefix="youtube_cover_"))
    try:
        ass = tmp / "cover.ass"
        ass.write_text(build_cover_ass(title, config, style, band), "utf-8")
        dim = "" if band else "eq=brightness=-0.06,"
        vf = (f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},"
              f"{dim}subtitles=filename='{_esc_filter_value(str(ass))}'")
        p = subprocess.run(
            ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *seek,
             "-i", str(source), "-frames:v", "1", "-vf", vf, "-q:v", "2", str(out)],
            capture_output=True, text=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if p.returncode != 0:
        raise RuntimeError(f"не удалось сделать обложку: {(p.stderr or '')[-500:]}")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Обложка ролика")
    ap.add_argument("--run", required=True)
    ap.add_argument("--title", required=True, help="заголовок обложки")
    ap.add_argument("--scene", help="сцена для кадра, например 2-3 (по умолчанию первая с фото или видео)")
    ap.add_argument("--at", type=float, default=2.0, help="секунда клипа для кадра")
    ap.add_argument("--out", help="файл обложки (по умолчанию RUN/cover.jpg)")
    args = ap.parse_args(argv)
    try:
        print(make_cover(Path(args.run), load_config(), args.title, args.scene, args.at, args.out))
    except (OSError, RuntimeError) as e:
        print(str(e), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
