"""Признаки спроса на тему: ролики YouTube, просмотры статей Википедии, субтитры конкурентов.

Без ключей и платных API: YouTube через yt-dlp, Википедия через открытый API Wikimedia.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import urllib.error
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Optional

from tools.common import retry
from tools.stock_search import _short, default_fetch

LONG_SEC = 8 * 60
CYRILLIC = re.compile(r"[а-яё]", re.I)
WIKI_API = ("https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/"
            "{lang}.wikipedia/all-access/user/{title}/monthly/{start}/{end}")
DEMAND_FILE = "demand.md"
COMPETITORS_DIR = "research/competitors"

Extract = Callable[[str, bool], dict]


def _extract(url: str, flat: bool) -> dict:
    import yt_dlp
    opts = {"quiet": True, "no_warnings": True, "skip_download": True}
    if flat:
        opts["extract_flat"] = "in_playlist"
    with yt_dlp.YoutubeDL(opts) as ydl:
        return ydl.extract_info(url, download=False)


def video_url(vid: str) -> str:
    return f"https://www.youtube.com/watch?v={vid}"


def parse_entry(e: dict) -> dict:
    title = e.get("title") or ""
    return {"id": e.get("id") or "", "title": title, "channel": e.get("channel") or e.get("uploader") or "",
            "views": e.get("view_count"), "duration": e.get("duration"),
            "date": e.get("upload_date"), "subs": e.get("channel_follower_count"),
            "lang": None, "cyr": bool(CYRILLIC.search(title))}


def add_details(v: dict, info: dict) -> dict:
    for key, src in (("views", "view_count"), ("date", "upload_date"), ("subs", "channel_follower_count"),
                     ("duration", "duration"), ("title", "title"), ("lang", "language")):
        if info.get(src) is not None:
            v[key] = info[src]
    return v


def is_ru(v: dict) -> bool:
    """Язык звука из подробных данных; без них догадка по названию (YouTube переводит названия)."""
    return str(v["lang"]).startswith("ru") if v.get("lang") else v["cyr"]


def _lang(v: dict) -> str:
    if v.get("lang"):
        return str(v["lang"])[:2]
    return "ru?" if v["cyr"] else "?"


def search(query: str, limit: int = 15, details: int = 8, extract: Extract = _extract) -> list[dict]:
    """Плоский поиск, затем дата и подписчики для `details` самых просматриваемых роликов."""
    flat = retry(lambda: extract(f"ytsearch{limit}:{query}", True))
    videos = [parse_entry(e) for e in (flat.get("entries") or []) if e and e.get("id")]
    top = sorted(videos, key=lambda v: v["views"] or 0, reverse=True)[:details]

    def detail(v: dict) -> None:
        try:
            add_details(v, retry(lambda: extract(video_url(v["id"]), False)))
        except Exception:
            pass  # остаются данные плоского поиска

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(detail, top))
    return videos


def _date(s: Optional[str]) -> Optional[dt.date]:
    try:
        return dt.datetime.strptime(str(s), "%Y%m%d").date()
    except (TypeError, ValueError):
        return None


def views_per_day(v: dict, today: dt.date) -> Optional[float]:
    d = _date(v.get("date"))
    if d is None or v.get("views") is None:
        return None
    return v["views"] / max((today - d).days, 1)


def ratio(v: dict) -> Optional[float]:
    """Во сколько раз просмотры больше подписчиков канала: выше 1 — ролик вышел за пределы своей аудитории."""
    if not v.get("subs") or v.get("views") is None:
        return None
    return v["views"] / v["subs"]


def _num(n: Optional[float]) -> str:
    if n is None:
        return "?"
    for limit, suffix in ((1e6, " млн"), (1e3, " тыс")):
        if n >= limit:
            return f"{n / limit:.1f}".replace(".0", "").replace(".", ",") + suffix
    return str(int(round(n)))


def _dur(sec: Optional[float]) -> str:
    if not sec:
        return "?"
    sec = int(sec)
    return f"{sec // 60}:{sec % 60:02d}"


def report(query: str, videos: list[dict], today: dt.date, top: Optional[int] = None) -> str:
    """Таблица роликов и итоги; `top` оставляет в таблице только самые просматриваемые."""
    rows = sorted(videos, key=lambda v: v["views"] or 0, reverse=True)
    lines = [f"## YouTube: «{query}» ({today.isoformat()})", "",
             "| Просмотры | В день | Просм./подп. | Длит. | Дата | Яз. | Канал | Ролик |",
             "|---|---|---|---|---|---|---|---|"]
    for v in rows[:top]:
        r, pd = ratio(v), views_per_day(v, today)
        d = _date(v.get("date"))
        title = v["title"].replace("|", "/")
        lines.append(f"| {_num(v['views'])} | {_num(pd) if pd is not None else '?'} | "
                     f"{f'{r:.1f}'.replace('.', ',') if r is not None else '?'} | {_dur(v['duration'])} | "
                     f"{d.isoformat() if d else '?'} | {_lang(v)} | {v['channel']} | "
                     f"[{title}]({video_url(v['id'])}) |")
    long_ = [v for v in rows if (v["duration"] or 0) >= LONG_SEC]
    long_ru = [v for v in long_ if is_ru(v)]
    best_ru = max((v["views"] or 0 for v in long_ru), default=0)
    best_all = max((v["views"] or 0 for v in long_), default=0)
    outliers = [v for v in rows if (ratio(v) or 0) >= 1]
    lines += ["", f"Найдено {len(rows)}, длинных от 8 минут {len(long_)}, из них на русском {len(long_ru)}.",
              f"Лучший длинный ролик: на русском {_num(best_ru) if long_ru else 'нет'}, "
              f"на любом языке {_num(best_all) if long_ else 'нет'}.",
              f"Просмотров больше, чем подписчиков: {len(outliers)}"
              + (" (" + "; ".join(f"{v['title'][:50]} ×{ratio(v):.1f}".replace(".", ",") for v in outliers[:3]) + ")"
                 if outliers else "") + ".",
              "Подписчики, дата и язык известны только для самых просматриваемых роликов; «ru?» — догадка по названию, "
              "YouTube переводит названия чужих роликов.", ""]
    return "\n".join(lines)


def wiki_views(article: str, lang: str, today: dt.date, fetch: Callable[[str], bytes] = default_fetch) -> list[int]:
    """Просмотры статьи по месяцам за последние 12 полных месяцев. Пустой список — статьи нет."""
    end = today.replace(day=1) - dt.timedelta(days=1)
    start = (end.replace(day=1) - dt.timedelta(days=330)).replace(day=1)
    title = urllib.parse.quote(article.strip().replace(" ", "_"), safe="")
    url = WIKI_API.format(lang=lang, title=title, start=start.strftime("%Y%m%d"), end=end.strftime("%Y%m%d"))
    try:
        data = json.loads(retry(lambda: fetch(url), no_retry=(urllib.error.HTTPError,)).decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return []
        raise
    return [int(i.get("views") or 0) for i in data.get("items") or []]


def wiki_find(query: str, lang: str, fetch: Callable[[str], bytes] = default_fetch) -> Optional[str]:
    """Название статьи по поиску Википедии с раскрытием перенаправлений: первый результат или None."""
    url = (f"https://{lang}.wikipedia.org/w/api.php?action=opensearch&limit=1&namespace=0&redirects=resolve"
           "&format=json&search="
           + urllib.parse.quote(query.strip()))
    found = json.loads(retry(lambda: fetch(url)).decode("utf-8"))
    return found[1][0] if len(found) > 1 and found[1] else None


def wiki_lookup(article: str, lang: str, today: dt.date,
                fetch: Callable[[str], bytes] = default_fetch) -> tuple:
    """Просмотры статьи, найденной поиском Википедии: перенаправление считается отдельно и почти пустое."""
    title = wiki_find(article, lang, fetch) or article
    return title, wiki_views(title, lang, today, fetch)


def wiki_report(article: str, lang: str, views: list[int], query: Optional[str] = None) -> str:
    head = f"## Википедия ({lang}): «{article}»"
    if query and query != article:
        head += f" (найдено по запросу «{query}»)"
    if not views:
        return f"{head}\n\nСтатьи нет ни по точному названию, ни в поиске Википедии.\n"
    avg = sum(views) / len(views)
    return (f"{head}\n\nВ среднем {_num(avg)} просмотров в месяц за {len(views)} мес., "
            f"последний месяц {_num(views[-1])}, максимум {_num(max(views))}.\n")


def caption_track(info: dict) -> Optional[dict]:
    """Ручные субтитры на языке ролика, иначе автоматические на языке оригинала; формат json3."""
    lang = str(info.get("language") or "ru")
    manual, auto = info.get("subtitles") or {}, info.get("automatic_captions") or {}
    for tracks, key in ((manual, lang), (auto, f"{lang}-orig"), (auto, lang), (manual, "ru"), (manual, "en"),
                        (auto, "ru-orig"), (auto, "en-orig")):
        for t in tracks.get(key) or []:
            if t.get("ext") == "json3" and t.get("url"):
                return t
    return None


def json3_text(data: dict) -> str:
    parts = ["".join(s.get("utf8", "") for s in ev.get("segs") or []) for ev in data.get("events") or []]
    text = " ".join(p.replace("\n", " ").strip() for p in parts if p.strip())
    return re.sub(r"\s+", " ", text).strip()


def save_captions(url: str, run: Path, extract: Extract = _extract,
                  fetch: Callable[[str], bytes] = default_fetch) -> Path:
    info = retry(lambda: extract(url, False))
    track = caption_track(info)
    if not track:
        raise RuntimeError("у ролика нет субтитров на русском или английском")
    text = json3_text(json.loads(retry(lambda: fetch(track["url"])).decode("utf-8")))
    out = run / COMPETITORS_DIR / f"{info['id']}.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    head = (f"# {info.get('title', '')}\nКанал: {info.get('channel', '')}\nСсылка: {video_url(info['id'])}\n"
            f"Просмотры: {_num(info.get('view_count'))}, длительность {_dur(info.get('duration'))}, "
            f"дата {info.get('upload_date', '?')}\nТекст: автоматические субтитры, возможны ошибки распознавания.\n\n")
    out.write_text(head + text + "\n", "utf-8")
    return out


def _append(run: Optional[str], text: str) -> None:
    if run:
        with (Path(run) / DEMAND_FILE).open("a", encoding="utf-8") as f:
            f.write(text + "\n")


def main(argv: Optional[list] = None) -> int:
    ap = argparse.ArgumentParser(prog="tools.yt_research",
                                 description="Признаки спроса: YouTube, Википедия, субтитры конкурентов")
    ap.add_argument("query", nargs="?", help="поисковый запрос YouTube")
    ap.add_argument("--limit", type=int, default=15, help="сколько роликов искать")
    ap.add_argument("--details", type=int, default=8, help="для скольких самых просматриваемых узнать дату и подписчиков")
    ap.add_argument("--wiki", metavar="СТАТЬЯ", help="просмотры статьи Википедии за 12 месяцев")
    ap.add_argument("--lang", default="ru", help="язык Википедии: ru или en")
    ap.add_argument("--subs", metavar="URL", help="сохранить текст субтитров ролика в RUN/research/competitors/")
    ap.add_argument("--run", metavar="RUN", help="дописать результат в RUN/demand.md")
    ap.add_argument("--brief", action="store_true",
                    help="на экран только 3 самых просматриваемых ролика и итоги; в demand.md всё")
    a = ap.parse_args(argv)
    if sum(bool(x) for x in (a.query, a.wiki, a.subs)) != 1:
        ap.error("нужно одно из: запрос, --wiki или --subs")
    if a.subs and not a.run:
        ap.error("--subs работает только вместе с --run")
    today = dt.date.today()
    try:
        if a.subs:
            out = save_captions(a.subs, Path(a.run))
            print(f"{out} ({len(out.read_text('utf-8').split())} слов)")
            return 0
        if a.wiki:
            title, views = wiki_lookup(a.wiki, a.lang, today)
            text = shown = wiki_report(title, a.lang, views, query=a.wiki)
        else:
            videos = search(a.query, a.limit, a.details)
            text = report(a.query, videos, today)
            shown = report(a.query, videos, today, top=3) if a.brief else text
    except Exception as e:
        print(f"Ошибка: {_short(e)}", file=sys.stderr)
        return 1
    print(shown)
    _append(a.run, text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
