"""Поиск архивных изображений на Wikimedia Commons и их скачивание."""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import urllib.parse
from pathlib import Path, PurePosixPath
from typing import Callable

from tools.common import find_scene, load_timeline, retry
from tools.stock_search import Candidate, _short, default_fetch, download, used_urls
from tools.stock_search import write_clip as write_image

COMMONS_API = "https://commons.wikimedia.org/w/api.php"
SOURCE = "Wikimedia Commons"
IMAGE_TYPES = ("image/jpeg", "image/png")
ALLOWED_LICENSE = re.compile(r"^(public domain|pd\b|cc0|cc by \d)", re.I)
BLOCKED_LICENSE = re.compile(r"\b(sa|nc|nd)\b", re.I)
TAG = re.compile(r"<[^>]+>")
REFS_DIR = "assets/refs"
REF_NAME = re.compile(r"^[a-z0-9_]+$")


def _allowed(license_name: str) -> bool:
    return bool(ALLOWED_LICENSE.match(license_name)) and not BLOCKED_LICENSE.search(license_name)


def _meta(info: dict, key: str) -> str:
    value = ((info.get("extmetadata") or {}).get(key) or {}).get("value") or ""
    return html.unescape(TAG.sub("", str(value))).strip()


def parse_commons(response: dict, min_width: int = 1280) -> list[Candidate]:
    result: list[Candidate] = []
    pages = sorted(((response.get("query") or {}).get("pages") or {}).values(),
                   key=lambda p: p.get("index", p.get("pageid", 0)))
    for page in pages:
        info = (page.get("imageinfo") or [{}])[0]
        width, height = info.get("width") or 0, info.get("height") or 0
        license_name = _meta(info, "LicenseShortName")
        if (info.get("mime") not in IMAGE_TYPES or width < min_width or width < height
                or not info.get("url") or not _allowed(license_name)):
            continue
        result.append({
            "id": str(page["pageid"]),
            "type": "archive",
            "title": page.get("title", ""),
            "url": info.get("descriptionurl", ""),
            "preview": info.get("url"),
            "source": SOURCE,
            "license": license_name,
            "width": width,
            "height": height,
            "download_url": info["url"],
            "author": _meta(info, "Artist"),
        })
    return result


def search(query: str, limit: int, fetch: Callable[[str], bytes] = default_fetch,
           delay_sec: float = 1.0) -> list[Candidate]:
    qs = urllib.parse.urlencode({
        "action": "query", "generator": "search", "gsrsearch": query, "gsrnamespace": 6,
        "gsrlimit": max(limit * 5, 20), "prop": "imageinfo",
        "iiprop": "url|size|mime|extmetadata", "format": "json",
    })
    try:
        data = retry(lambda: json.loads(fetch(f"{COMMONS_API}?{qs}").decode("utf-8")),
                     attempts=3, delay_sec=delay_sec)
    except (OSError, ValueError) as e:
        raise RuntimeError(f"Wikimedia не отвечает после 3 попыток: {_short(e)}") from None
    return parse_commons(data)[:limit]


def load_refs(run_dir: Path) -> dict[str, dict]:
    """Образцы предметов запуска из assets/refs/refs.json; без файла пусто."""
    path = Path(run_dir) / REFS_DIR / "refs.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text("utf-8"))


REF_MAX_SIDE = 1024  # образцу хватает; полноразмерное фото удлиняет кадр на Mac в разы


def _shrink_ref(src: Path, out: Path) -> None:
    """Образец в JPEG не больше REF_MAX_SIDE по длинной стороне; скачанный файл удаляется."""
    from PIL import Image, UnidentifiedImageError

    part = out.with_name(out.name + ".part")
    try:
        with Image.open(src) as image:
            image = image.convert("RGB")
            image.thumbnail((REF_MAX_SIDE, REF_MAX_SIDE), Image.LANCZOS)
            image.save(part, "JPEG", quality=90)
    except (UnidentifiedImageError, OSError) as e:
        part.unlink(missing_ok=True)
        raise RuntimeError(f"Образец не читается как картинка: {_short(e)}") from None
    finally:
        Path(src).unlink(missing_ok=True)
    os.replace(part, out)


def write_ref(run_dir: Path, name: str, candidate: dict, path: Path) -> dict:
    """Записывает образец в refs.json; path хранится относительно RUN."""
    run_dir = Path(run_dir)
    refs = load_refs(run_dir)
    rel = os.path.relpath(Path(path).resolve(), run_dir.resolve())
    from PIL import Image
    try:
        with Image.open(path) as im:
            width, height = im.size
    except OSError:
        width, height = candidate["width"], candidate["height"]
    refs[name] = {
        "path": Path(rel).as_posix(),
        "source": candidate["source"],
        "url": candidate["url"],
        "license": candidate["license"],
        "attribution": candidate.get("author") or "",
        "width": width,
        "height": height,
    }
    target = run_dir / REFS_DIR / "refs.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name("refs.json.part")
    part.write_text(json.dumps(refs, ensure_ascii=False, indent=2), "utf-8")
    os.replace(part, target)
    return refs[name]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Поиск изображений на Wikimedia Commons")
    ap.add_argument("query")
    ap.add_argument("--limit", type=int, default=5)
    ap.add_argument("--pick", metavar="ID", help="скачать изображение и записать в сцену")
    ap.add_argument("--run", metavar="RUN", help="скрыть уже использованные изображения")
    ap.add_argument("--scene", metavar="ID", help="id сцены, например 1-2")
    ap.add_argument("--ref", metavar="NAME", help="сохранить как образец предмета для рисованных кадров")
    args = ap.parse_args(argv)
    if args.ref:
        if args.scene:
            ap.error("--ref и --scene несовместимы: образец не привязан к сцене")
        if not (args.pick and args.run):
            ap.error("--ref работает только вместе с --run и --pick")
        if not REF_NAME.match(args.ref):
            ap.error("--ref: имя из латиницы a-z, цифр и _")
    elif args.pick and not (args.run and args.scene):
        ap.error("--pick работает только вместе с --run и --scene")
    try:
        used: set[str] = set()
        if args.run and not args.ref:
            tl = load_timeline(Path(args.run))
            used = used_urls(tl)
            if args.pick:
                find_scene(tl, args.scene)  # до скачивания
        cands = [c for c in search(args.query, args.limit + len(used)) if c["url"] not in used][:args.limit]
        if not args.pick:
            print(json.dumps(cands, ensure_ascii=False, indent=2))
            return 0
        matches = [c for c in cands if c["id"] == args.pick.strip()]
        if not matches:
            ids = ", ".join(c["id"] for c in cands)
            raise RuntimeError(f"Изображение {args.pick} не найдено в выдаче (есть: {ids}).")
        ext = PurePosixPath(urllib.parse.urlsplit(matches[0]["download_url"]).path).suffix.lstrip(".").lower()
        folder = Path(args.run) / (REFS_DIR if args.ref else "assets/images")
        try:
            path = download(matches[0], folder, ext=ext)
        except OSError as e:
            raise RuntimeError(f"Не удалось скачать изображение {args.pick}: {_short(e)}") from None
        if args.ref:
            final = folder / f"{args.ref}.jpg"
            _shrink_ref(path, final)
            write_ref(Path(args.run), args.ref, matches[0], final)
            print(final)
            return 0
        write_image(Path(args.run), args.scene, matches[0], path)
        print(path)
    except RuntimeError as e:
        print(str(e), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
