"""Собирает главы из script/<NN>.json в timeline.json и script.md.

Сценарист пишет каждую главу отдельным файлом, поэтому правка одной главы не трогает остальные.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from tools.common import effective_config, iter_scenes, load_config, load_timeline, save_timeline
from tools.timing import estimate_sec


def _read_chapters(run_dir: Path) -> list[dict]:
    chapters = []
    for path in sorted((run_dir / "script").glob("*.json")):
        try:
            chapters.append(json.loads(path.read_text("utf-8")))
        except ValueError as e:
            raise RuntimeError(f"{path.name}: неверный JSON ({e})") from None
    if not chapters:
        raise RuntimeError(f"нет глав в {run_dir / 'script'}")
    return sorted(chapters, key=lambda ch: ch["id"])


def _keep_chosen(scene: dict, old: dict) -> None:
    """Выбранный кадр и озвучка остаются, пока сценарист не поменял запрос к кадру."""
    old_visual = old.get("visual") or {}
    if old_visual.get("query") == scene["visual"].get("query"):
        scene["visual"] = old_visual
    if old.get("audio"):
        scene["audio"] = old["audio"]


def _script_text(chapters: list[dict]) -> str:
    scenes = [sc for ch in chapters for sc in ch["scenes"]]
    minutes = sum(estimate_sec(sc["voiceover"]) for sc in scenes) / 60
    lines = [f"# Сценарий\n\nОценка длительности: около {minutes:.0f} мин, сцен: {len(scenes)}\n"]
    for ch in chapters:
        lines.append(f"## Глава {ch['id']}: {ch['title']}\n")
        for sc in ch["scenes"]:
            mark = f" **[{sc['on_screen']}]**" if str(sc.get("on_screen") or "").strip() else ""
            lines.append(f"{sc['voiceover']}{mark}\n")
    return "\n".join(lines)


def merge_chapters(run_dir: Path, channel: str, target_sec: int, fmt: str | None = None) -> dict:
    run_dir = Path(run_dir)
    chapters = _read_chapters(run_dir)
    previous = load_timeline(run_dir) if (run_dir / "timeline.json").exists() else {}
    old_scenes = {sc["id"]: sc for sc in iter_scenes(previous)}
    for chapter in chapters:
        for scene in chapter["scenes"]:
            if scene["id"] in old_scenes:
                _keep_chosen(scene, old_scenes[scene["id"]])
    tl = {"channel": channel, "target_sec": target_sec, "music": previous.get("music") or [], "chapters": chapters}
    fmt = fmt or previous.get("format")
    if fmt:
        tl["format"] = fmt
    save_timeline(run_dir, tl)
    (run_dir / "script.md").write_text(_script_text(chapters), "utf-8")
    return tl


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Собрать главы сценария")
    ap.add_argument("--run", required=True)
    ap.add_argument("--channel", required=True)
    ap.add_argument("--target-sec", type=int, default=1200)
    ap.add_argument("--format", help="формат ролика, например stickman-joke")
    args = ap.parse_args(argv)
    try:
        effective_config(load_config(), {"format": args.format})
        tl = merge_chapters(Path(args.run), args.channel, args.target_sec, args.format)
    except (OSError, RuntimeError, KeyError, ValueError) as e:
        print(f"Не удалось собрать сценарий: {e}", file=sys.stderr)
        return 2
    print(f"глав: {len(tl['chapters'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
