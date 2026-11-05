"""Поиск горизонтальных стоковых видео на Pixabay и их скачивание."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import ssl
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable, Protocol

from tools.common import find_scene, iter_scenes, load_timeline, retry, save_timeline
from tools.env import read_dotenv_key

Candidate = dict  # id, url, tags, preview, source, license, duration_sec, width, height, download_url

PIXABAY_SEARCH_URL = "https://pixabay.com/api/videos/"
PIXABAY_CACHE_DIR = Path(".cache/pixabay")
PIXABAY_CACHE_SEC = 24 * 3600  # условия Pixabay просят кэшировать запросы на сутки
USER_AGENT = "youtube-agents/0.1"
TARGET_HEIGHT = 1080
MIN_WIDTH = 1280


class PixabayFatalError(RuntimeError):
    """Ошибка, которую бессмысленно повторять (неверный ключ, лимит запросов)."""


def _short(e: BaseException) -> str:
    if isinstance(e, urllib.error.HTTPError):
        return f"HTTP {e.code}"
    if isinstance(e, urllib.error.URLError):
        return str(e.reason)
    return f"{type(e).__name__}: {e}"


class StockProvider(Protocol):
    def search(self, query: str, min_duration_sec: float, limit: int) -> list[Candidate]: ...


def ssl_context() -> ssl.SSLContext:
    """Python с python.org на macOS не видит системные сертификаты, поэтому берём certifi."""
    try:
        import certifi
    except ImportError:
        return ssl.create_default_context()
    return ssl.create_default_context(cafile=certifi.where())


def default_fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60, context=ssl_context()) as resp:
        return resp.read()


def _pick_pixabay_file(video: dict) -> dict | None:
    """Самый лёгкий горизонтальный файл, который закрывает 1080 по высоте, иначе самый большой."""
    files = [
        f for f in (video.get("videos") or {}).values()
        if f.get("url") and f.get("size") != 0 and (f.get("width") or 0) >= MIN_WIDTH
        and f["width"] > (f.get("height") or 0)
    ]
    tall = [f for f in files if f["height"] >= TARGET_HEIGHT]
    if tall:
        return min(tall, key=lambda f: f["height"])
    return max(files, key=lambda f: f["height"], default=None)


def _http_json(url: str, headers: dict) -> dict:
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=60, context=ssl_context()) as resp:
        return json.loads(resp.read().decode("utf-8"))


def parse_pixabay(response: dict, min_duration_sec: float) -> list[Candidate]:
    result: list[Candidate] = []
    for v in response.get("hits", []):
        duration = v.get("duration") or 0
        if duration < min_duration_sec:
            continue
        f = _pick_pixabay_file(v)
        if f is None:
            continue
        result.append({
            "id": str(v["id"]),
            "type": "stock",
            "url": v.get("pageURL", ""),
            "tags": v.get("tags", ""),
            "preview": f.get("thumbnail", ""),
            "source": "Pixabay",
            "license": "Pixabay Content License",
            "duration_sec": float(duration),
            "width": f["width"],
            "height": f["height"],
            "download_url": f["url"],
            "author": v.get("user", ""),
        })
    return result


class PixabayProvider:
    def __init__(self, api_key: str, fetch_json: Callable[[str, dict], dict] | None = None,
                 delay_sec: float = 1.0, cache_dir: Path | None = PIXABAY_CACHE_DIR):
        self.api_key = api_key
        self.delay_sec = delay_sec
        self.cache_dir = cache_dir
        self._fetch_json = fetch_json or _http_json

    def _cache_path(self, params: dict) -> Path | None:
        if self.cache_dir is None:
            return None
        digest = hashlib.sha256(urllib.parse.urlencode(params).encode("utf-8")).hexdigest()
        return Path(self.cache_dir) / f"{digest}.json"

    @staticmethod
    def _read_cache(path: Path | None) -> dict | None:
        if path is None or not path.is_file():
            return None
        if time.time() - path.stat().st_mtime > PIXABAY_CACHE_SEC:
            return None
        try:
            return json.loads(path.read_text("utf-8"))
        except ValueError:
            return None

    def search(self, query: str, min_duration_sec: float = 4.0, limit: int = 5) -> list[Candidate]:
        # Просим с запасом: вертикальных клипов мало, часть отсеется по длительности.
        params = {"q": query[:100], "video_type": "film", "safesearch": "true",
                  "per_page": min(200, max(limit * 6, 30))}
        cache_path = self._cache_path(params)
        data = self._read_cache(cache_path)
        if data is None:
            data = self._request(params)
            if cache_path is not None:
                cache_path.parent.mkdir(parents=True, exist_ok=True)
                cache_path.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        return parse_pixabay(data, min_duration_sec)[:limit]

    def _request(self, params: dict) -> dict:
        qs = urllib.parse.urlencode({"key": self.api_key, **params})
        headers = {"User-Agent": USER_AGENT}

        def fetch() -> dict:
            try:
                return self._fetch_json(f"{PIXABAY_SEARCH_URL}?{qs}", headers)
            except urllib.error.HTTPError as e:
                if e.code in (400, 401, 403):
                    raise PixabayFatalError(
                        f"PIXABAY_API_KEY неверный или не активирован (Pixabay ответил HTTP {e.code}). "
                        "Проверьте ключ на https://pixabay.com/api/docs/ и строку "
                        "PIXABAY_API_KEY=... в .env"
                    ) from None
                if e.code == 429:
                    raise PixabayFatalError(
                        "Превышен лимит запросов к Pixabay (HTTP 429). Подождите минуту и повторите."
                    ) from None
                raise

        try:
            return retry(fetch, attempts=3, delay_sec=self.delay_sec, no_retry=(PixabayFatalError,))
        except PixabayFatalError:
            raise
        except (OSError, ValueError) as e:  # URLError/HTTPError/таймаут/битый JSON
            raise RuntimeError(f"Pixabay не отвечает после 3 попыток: {_short(e)}") from None


_read_dotenv_key = read_dotenv_key  # совместимость


def _key(name: str) -> str:
    return os.environ.get(name, "").strip() or read_dotenv_key(name)


def provider_from_env() -> StockProvider:
    pixabay = _key("PIXABAY_API_KEY")
    if pixabay:
        return PixabayProvider(pixabay)
    raise RuntimeError("Не задан PIXABAY_API_KEY: впишите ключ в файл .env (строка PIXABAY_API_KEY=...).")


def download(
    candidate: Candidate,
    dest_dir: Path,
    fetch: Callable[[str], bytes] = default_fetch,
    delay_sec: float = 1.0,
    ext: str = "mp4",
) -> Path:
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    source = candidate["source"].lower().replace(" ", "_")
    dest = dest_dir / f"{source}_{candidate['id']}.{ext}"
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    data = retry(lambda: fetch(candidate["download_url"]), attempts=3, delay_sec=delay_sec)
    fd, tmp = tempfile.mkstemp(dir=dest_dir, suffix=".part")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, dest)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return dest


def used_urls(tl: dict) -> set[str]:
    return {v["url"] for v in ((sc.get("visual") or {}) for sc in iter_scenes(tl)) if v.get("url")}


def write_clip(run_dir: Path, scene_id: str, cand: Candidate, path: Path) -> dict:
    """Записывает выбранный кадр в visual сцены; из прежнего visual остаётся только query."""
    run_dir = Path(run_dir)
    tl = load_timeline(run_dir)
    scene = find_scene(tl, scene_id)
    rel = os.path.relpath(Path(path).resolve(), run_dir.resolve())
    scene["visual"] = {
        "type": cand["type"],
        "query": (scene.get("visual") or {}).get("query", ""),
        "path": Path(rel).as_posix(),
        "source": cand["source"],
        "url": cand["url"],
        "license": cand["license"],
        "attribution": cand.get("author") or "",
        "width": cand["width"],
        "height": cand["height"],
    }
    save_timeline(run_dir, tl)
    return scene["visual"]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Поиск стоковых видео (Pixabay)")
    ap.add_argument("query")
    ap.add_argument("--min-duration", type=float, default=4.0)
    ap.add_argument("--limit", type=int, default=5)
    ap.add_argument("--download", metavar="DIR",
                    help="скачать кандидата в DIR (первого или указанного через --pick)")
    ap.add_argument("--pick", metavar="ID", help="с --download: скачать кандидата с этим id")
    ap.add_argument("--run", metavar="RUN",
                    help="скрыть уже использованные кадры; с --download, --pick и --scene записать в сцену")
    ap.add_argument("--scene", metavar="ID", help="id сцены, например 1-2")
    args = ap.parse_args(argv)
    if args.pick and not args.download:
        ap.error("--pick работает только вместе с --download")
    if args.scene is not None and not (args.run and args.download and args.pick):
        ap.error("--scene работает только вместе с --run, --download и --pick")
    try:
        used: set[str] = set()
        if args.run is not None:
            tl = load_timeline(Path(args.run))
            used = used_urls(tl)
            if args.scene is not None:
                find_scene(tl, args.scene)  # до скачивания
        found = provider_from_env().search(args.query, args.min_duration, args.limit + len(used))
        cands = [c for c in found if c["url"] not in used][:args.limit]
        if args.download:
            if not cands:
                raise RuntimeError("Ничего не найдено по запросу")
            cand = cands[0]
            if args.pick:
                matches = [c for c in cands if str(c["id"]) == str(args.pick).strip()]
                if not matches:
                    ids = ", ".join(str(c["id"]) for c in cands)
                    raise RuntimeError(
                        f"Кандидат с id {args.pick} не найден в выдаче по этому запросу "
                        f"(есть: {ids}). Повторите поиск с тем же запросом, --min-duration и --limit."
                    )
                cand = matches[0]
            try:
                path = download(cand, Path(args.download))
            except OSError as e:
                raise RuntimeError(f"Не удалось скачать клип {cand['id']}: {_short(e)}") from None
            if args.scene is not None:
                write_clip(Path(args.run), args.scene, cand, path)
            print(path)
        else:
            print(json.dumps(cands, ensure_ascii=False, indent=2))
    except RuntimeError as e:
        print(str(e), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
