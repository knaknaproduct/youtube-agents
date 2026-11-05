"""Обложка ролика: кадр из клипа и крупный заголовок по центру кадра."""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from tools.common import load_config, load_timeline
from tools.probe import clip_duration, ffmpeg_has_subtitles
from tools.render import (
    ASS_EVENT_FORMAT, ASS_STYLE_FORMAT, NO_LIBASS, _ass_color, _ass_style, _esc_filter_value, _resolve, accent_last_word,
)


def build_cover_ass(title: str, config: dict) -> str:
    """Заголовок стоит по центру: так он виден и в сетке профиля, где кадр обрезается."""
    r = config["render"]
    w, h = int(r["width"]), int(r["height"])
    side = max(80, int(r.get("safe_zone_px", 150)) // 2)
    text = accent_last_word(title, _ass_color(r.get("subtitle_highlight", "FFD400")))
    return "\n".join([
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {w}", f"PlayResY: {h}",
        "WrapStyle: 0", "ScaledBorderAndShadow: yes", "YCbCr Matrix: None", "",
        "[V4+ Styles]", ASS_STYLE_FORMAT,
        _ass_style("Cover", r.get("subtitle_font", "Arial"), int(r.get("cover_title_size_px", 150)), False, 5,
                   side, 0, int(r.get("cover_outline_px", 8))),
        "", "[Events]", ASS_EVENT_FORMAT,
        f"Dialogue: 0,0:00:00.00,0:00:05.00,Cover,,0,0,0,,{text}",
    ]) + "\n"


def make_cover(run_dir: Path, config: dict, title: str | None = None, scene_id: int | None = None,
               at_sec: float = 2.0, out: Path | None = None) -> Path:
    run_dir = Path(run_dir)
    tl = load_timeline(run_dir)
    scenes = tl.get("scenes") or []
    scene = next((s for s in scenes if scene_id in (None, s.get("id"))), None)
    if scene is None:
        raise RuntimeError(f"нет сцены {scene_id}")
    title = (title or scene.get("on_screen") or "").strip()
    if not title:
        raise RuntimeError("нет заголовка: укажите --title")
    if not ffmpeg_has_subtitles():
        raise RuntimeError(NO_LIBASS)
    clip = _resolve(run_dir, scene["clip"]["path"])
    r = config["render"]
    w, h = int(r["width"]), int(r["height"])
    out = Path(out) if out else run_dir / "cover.jpg"
    tmp = Path(tempfile.mkdtemp(prefix="smm_cover_"))
    try:
        ass = tmp / "cover.ass"
        ass.write_text(build_cover_ass(title, config), "utf-8")
        vf = (f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},"
              f"eq=brightness=-0.06,subtitles=filename='{_esc_filter_value(str(ass))}'")
        p = subprocess.run(
            ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", str(min(at_sec, clip_duration(clip) / 2)),
             "-i", str(clip), "-frames:v", "1", "-vf", vf, "-q:v", "2", str(out)],
            capture_output=True, text=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if p.returncode != 0:
        raise RuntimeError(f"не удалось сделать обложку: {(p.stderr or '')[-500:]}")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Обложка ролика")
    ap.add_argument("--run", required=True)
    ap.add_argument("--title", help="заголовок (по умолчанию on_screen выбранной сцены)")
    ap.add_argument("--scene", type=int, help="сцена для кадра (по умолчанию первая)")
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
