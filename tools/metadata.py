"""Таймкоды глав и строки об авторах для описания на YouTube."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from tools.archive_search import load_refs
from tools.common import load_timeline, write_status
from tools.licenses import attribution_lines, parse_licenses
from tools.probe import clip_duration
from tools.render import DEFAULT_LICENSES, chapter_file

MIN_MARKS = 3
MIN_CHAPTER_SEC = 10


def chapter_marks(run_dir: Path) -> list[tuple[float, str]]:
    """Начало и название глав по реальным файлам: число совпадает с тем, что увидит зритель."""
    marks, t = [], 0.0
    for chapter in load_timeline(run_dir)["chapters"]:
        marks.append((t, chapter["title"]))
        t += clip_duration(chapter_file(run_dir, chapter))
    return marks


def format_mark(sec: float) -> str:
    total = int(sec)
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def check_marks(marks: list[tuple[float, str]], total_sec: float) -> list[str]:
    """Правила YouTube: первая метка 0:00, минимум 3 метки, глава не короче 10 секунд."""
    errs = []
    if len(marks) < MIN_MARKS:
        errs.append(f"таймкоды: нужно минимум {MIN_MARKS} главы, найдено {len(marks)}")
    if marks and marks[0][0] != 0:
        errs.append("таймкоды: первая глава должна начинаться с 0:00")
    ends = [m[0] for m in marks[1:]] + [total_sec]
    for (start, title), end in zip(marks, ends):
        if end - start < MIN_CHAPTER_SEC:
            errs.append(f"таймкоды: глава «{title}» короче {MIN_CHAPTER_SEC} секунд")
    return errs


def write_metadata_inputs(run_dir: Path, licenses_path: Path = DEFAULT_LICENSES) -> None:
    run_dir = Path(run_dir)
    tl = load_timeline(run_dir)
    marks = chapter_marks(run_dir)
    errs = check_marks(marks, clip_duration(run_dir / "final.mp4"))
    if errs:
        write_status(run_dir, "metadata", "failed", "; ".join(errs))
        raise RuntimeError("; ".join(errs))
    folder = run_dir / "youtube"
    folder.mkdir(exist_ok=True)
    (folder / "chapters.txt").write_text(
        "".join(f"{format_mark(sec)} {title}\n" for sec, title in marks), "utf-8")
    records = parse_licenses(Path(licenses_path)) if Path(licenses_path).exists() else {}
    (run_dir / "attribution.txt").write_text("\n".join(attribution_lines(tl, records, load_refs(run_dir))), "utf-8")
    write_status(run_dir, "metadata", "done")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Таймкоды и авторы для описания")
    ap.add_argument("--run", required=True)
    args = ap.parse_args(argv)
    try:
        write_metadata_inputs(Path(args.run))
    except (OSError, RuntimeError, ValueError) as e:
        print(str(e), file=sys.stderr)
        return 2
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
