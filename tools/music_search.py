"""Поиск стоковой музыки через Openverse (без ключа), скачивание и запись лицензии."""
from __future__ import annotations
import argparse
import datetime
import json
import sys
import urllib.error
import urllib.parse
from pathlib import Path
from typing import Callable

from tools.common import load_timeline, retry, save_timeline
from tools.licenses import parse_licenses
from tools.stock_search import _short, default_fetch, download

OPENVERSE_URL = "https://api.openverse.org/v1/audio/"
MUSIC_DIR = Path("assets/music")
LICENSES_MD = MUSIC_DIR / "LICENSES.md"
# by и cc0 разрешают коммерческое использование и наложение на видео; nc и nd не разрешают.
ALLOWED_LICENSES = {"by", "cc0"}
PAGE_SIZE = 20


def parse_openverse(response: dict, min_duration_sec: float) -> list[dict]:
    cands = []
    for r in response.get("results", []):
        license_code = (r.get("license") or "").lower()
        duration = (r.get("duration") or 0) / 1000  # Openverse отдаёт миллисекунды
        if license_code not in ALLOWED_LICENSES or duration < min_duration_sec or not r.get("url"):
            continue
        version = r.get("license_version") or ""
        cands.append({
            "id": str(r.get("foreign_identifier") or r["id"]),
            "title": r.get("title") or "",
            "creator": r.get("creator") or "",
            "source": (r.get("source") or "openverse").capitalize(),
            "url": r.get("foreign_landing_url") or r["url"],
            "license": f"CC {license_code.upper()} {version}".strip(),
            "license_url": r.get("license_url") or "",
            "attribution_required": license_code != "cc0",
            "duration_sec": duration,
            "download_url": r["url"],
        })
    return cands


def search(query: str, min_duration_sec: float, limit: int,
           fetch: Callable[[str], bytes] = default_fetch, delay_sec: float = 1.0) -> list[dict]:
    params = {"q": query, "source": "jamendo", "license": ",".join(sorted(ALLOWED_LICENSES)),
              "page_size": PAGE_SIZE}
    url = f"{OPENVERSE_URL}?{urllib.parse.urlencode(params, safe=',')}"
    data = retry(lambda: fetch(url), attempts=3, delay_sec=delay_sec)
    return parse_openverse(json.loads(data), min_duration_sec)[:limit]


def _cell(value: str) -> str:
    return " ".join(str(value).split()).replace("|", "\\|")


def record_license(cand: dict, path: Path, licenses_md: Path = LICENSES_MD) -> None:
    """Строка в LICENSES.md. Вместо скриншота лежит ответ Openverse с условиями лицензии."""
    path = Path(path)
    if path.name in parse_licenses(licenses_md):
        return
    today = datetime.date.today().isoformat()
    proof = licenses_md.parent / "licenses" / f"{path.stem}.json"
    proof.parent.mkdir(parents=True, exist_ok=True)
    proof.write_text(json.dumps({**cand, "retrieved": today}, ensure_ascii=False, indent=2), "utf-8")
    source = f"{cand['source']} через Openverse: «{cand['title']}», {cand['creator']}, {cand['license']}"
    cells = [path.name, source, cand["url"], cand["license"],
             "yes" if cand["attribution_required"] else "no", today, proof.as_posix()]
    text = licenses_md.read_text("utf-8").rstrip("\n")
    row = "| " + " | ".join(_cell(c) for c in cells) + " |"
    licenses_md.write_text(f"{text}\n{row}\n", "utf-8")


def write_music(run_dir: Path, path: Path, from_chapter: int = 1) -> None:
    """Трек играет с главы from_chapter до начала следующего трека."""
    tl = load_timeline(run_dir)
    music = [m for m in tl.get("music") or [] if m.get("from_chapter") != from_chapter]
    music.append({"file": Path(path).as_posix(), "from_chapter": from_chapter})
    tl["music"] = sorted(music, key=lambda m: m["from_chapter"])
    save_timeline(run_dir, tl)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Поиск стоковой музыки (Openverse, Jamendo)")
    ap.add_argument("query")
    ap.add_argument("--min-duration", type=float, default=60.0)
    ap.add_argument("--limit", type=int, default=5)
    ap.add_argument("--pick", metavar="ID", help="скачать трек с этим id и записать лицензию")
    ap.add_argument("--run", metavar="RUN", help="с --pick: записать music в RUN/timeline.json")
    ap.add_argument("--from-chapter", type=int, default=1, help="с какой главы играет трек")
    args = ap.parse_args(argv)
    if args.run is not None and not args.pick:
        ap.error("--run работает только вместе с --pick")
    try:
        try:
            cands = search(args.query, args.min_duration, args.limit)
        except OSError as e:
            raise RuntimeError(f"Не удалось выполнить поиск музыки: {_short(e)}") from None
        if not args.pick:
            print(json.dumps(cands, ensure_ascii=False, indent=2))
            return 0
        matches = [c for c in cands if c["id"] == args.pick.strip()]
        if not matches:
            ids = ", ".join(c["id"] for c in cands)
            raise RuntimeError(f"Трек {args.pick} не найден в выдаче по этому запросу (есть: {ids}).")
        try:
            path = download(matches[0], MUSIC_DIR, ext="mp3")
        except OSError as e:
            raise RuntimeError(f"Не удалось скачать трек {args.pick}: {_short(e)}") from None
        record_license(matches[0], path)
        if args.run is not None:
            write_music(Path(args.run), path, args.from_chapter)
        print(path)
    except RuntimeError as e:
        print(str(e), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
