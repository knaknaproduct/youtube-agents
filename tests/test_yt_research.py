from __future__ import annotations

import datetime as dt
import io
import json
import urllib.error

from tools import yt_research as yr

TODAY = dt.date(2026, 11, 13)

FLAT = {"entries": [
    {"id": "a1", "title": "How Pepsi got submarines", "channel": "Big", "view_count": 2_000_000, "duration": 900},
    {"id": "b2", "title": "Пепси и подлодки", "channel": "Малый", "view_count": 50_000, "duration": 600},
    {"id": "c3", "title": "Шорт", "channel": "Ещё", "view_count": 10, "duration": 40},
    None,
]}
DETAILS = {
    "a1": {"upload_date": "20250101", "channel_follower_count": 500_000, "view_count": 2_100_000,
           "language": "en", "title": "How Pepsi Got 17 Submarines"},
    "b2": {"upload_date": "20261103", "channel_follower_count": 10_000, "language": "ru"},
}


def fake_extract(url, flat):
    if flat:
        assert url.startswith("ytsearch3:")
        return FLAT
    vid = url.rsplit("=", 1)[1]
    if vid not in DETAILS:
        raise RuntimeError("нет данных")
    return DETAILS[vid]


def test_search_adds_details_only_for_top_videos():
    vids = {v["id"]: v for v in yr.search("pepsi", limit=3, details=2, extract=fake_extract)}
    assert set(vids) == {"a1", "b2", "c3"}
    assert vids["a1"]["subs"] == 500_000 and vids["a1"]["views"] == 2_100_000
    assert vids["a1"]["title"] == "How Pepsi Got 17 Submarines" and vids["a1"]["lang"] == "en"
    assert vids["c3"]["subs"] is None and vids["c3"]["lang"] is None


def test_search_survives_failed_details():
    vids = yr.search("pepsi", limit=3, details=3, extract=fake_extract)
    assert len(vids) == 3


def test_ratio_and_views_per_day():
    v = {"views": 50_000, "subs": 10_000, "date": "20261103"}
    assert yr.ratio(v) == 5
    assert yr.views_per_day(v, TODAY) == 5_000
    assert yr.ratio({"views": 1, "subs": None}) is None
    assert yr.views_per_day({"views": 1, "date": None}, TODAY) is None


def test_language_comes_from_details_and_title_is_only_a_guess():
    assert yr.is_ru({"lang": "ru", "cyr": False})
    assert not yr.is_ru({"lang": "en", "cyr": True})  # переведённое название
    assert yr.is_ru({"lang": None, "cyr": True})


def test_report_table_and_summary():
    vids = yr.search("pepsi", limit=3, details=2, extract=fake_extract)
    text = yr.report("pepsi", vids, TODAY)
    lines = text.splitlines()
    assert lines[0] == "## YouTube: «pepsi» (2026-11-13)"
    assert "2,1 млн" in lines[4] and "| en |" in lines[4]
    assert "| 5 тыс | 5,0 |" in lines[5] and "| ru |" in lines[5] and "2026-11-03" in lines[5]
    assert "длинных от 8 минут 2, из них на русском 1" in text
    assert "на русском 50 тыс, на любом языке 2,1 млн" in text
    assert "Просмотров больше, чем подписчиков: 2" in text


def test_brief_report_keeps_top_rows_and_summary():
    vids = yr.search("pepsi", limit=3, details=2, extract=fake_extract)
    text = yr.report("pepsi", vids, TODAY, top=1)
    assert "2,1 млн" in text and "](https://www.youtube.com/watch?v=b2)" not in text
    assert "из них на русском 1" in text


def test_main_brief_prints_short_but_saves_full(tmp_path, monkeypatch, capsys):
    extra = {"id": "d4", "title": "Ещё", "channel": "x", "view_count": 1, "duration": 30}
    many = [yr.parse_entry(e) for e in FLAT["entries"][:3] + [extra]]
    monkeypatch.setattr(yr, "search", lambda q, l, d: many)
    assert yr.main(["pepsi", "--brief", "--run", str(tmp_path)]) == 0
    assert "watch?v=d4" not in capsys.readouterr().out
    assert "watch?v=d4" in (tmp_path / "demand.md").read_text("utf-8")


def test_report_without_long_videos():
    text = yr.report("q", [yr.parse_entry({"id": "x", "title": "t", "duration": 30, "view_count": 5})], TODAY)
    assert "на русском нет, на любом языке нет" in text


def test_numbers():
    assert yr._num(1_000_000) == "1 млн" and yr._num(1_250) == "1,2 тыс" and yr._num(10_000) == "10 тыс"
    assert yr._num(None) == "?" and yr._num(999) == "999"
    assert yr._dur(605) == "10:05" and yr._dur(None) == "?"


def test_wiki_views_last_twelve_full_months():
    seen = []

    def fetch(url):
        seen.append(url)
        return json.dumps({"items": [{"views": 100}, {"views": 300}]}).encode()

    views = yr.wiki_views("Pepsi Cola", "ru", TODAY, fetch=fetch)
    assert views == [100, 300]
    assert "/ru.wikipedia/" in seen[0] and "/Pepsi_Cola/monthly/20251101/20261031" in seen[0]
    assert "В среднем 200 просмотров в месяц за 2 мес., последний месяц 300" in yr.wiki_report("Pepsi", "ru", views)


def test_wiki_missing_article_is_empty_without_retries():
    calls = []

    def fetch(url):
        calls.append(url)
        raise urllib.error.HTTPError(url, 404, "nf", {}, io.BytesIO())

    assert yr.wiki_views("Нет такой", "ru", TODAY, fetch=fetch) == []
    assert len(calls) == 1
    assert "Статьи нет" in yr.wiki_report("Нет такой", "ru", [])


def test_wiki_lookup_falls_back_to_search():
    def fetch(url):
        if "opensearch" in url:
            assert "search=%D0%92%D0%B0%D0%BD" in url and "redirects=resolve" in url
            return json.dumps(["Ван", ["Мегерен, Хан ван"], [""], ["u"]]).encode()
        assert "/%D0%9C%D0%B5%D0%B3%D0%B5%D1%80%D0%B5%D0%BD" in url
        return json.dumps({"items": [{"views": 50}]}).encode()

    title, views = yr.wiki_lookup("Ван", "ru", TODAY, fetch=fetch)
    assert (title, views) == ("Мегерен, Хан ван", [50])
    assert "«Мегерен, Хан ван» (найдено по запросу «Ван»)" in yr.wiki_report(title, "ru", views, query="Ван")


def test_wiki_lookup_nothing_found():
    def fetch(url):
        if "opensearch" in url:
            return json.dumps(["x", [], [], []]).encode()
        raise urllib.error.HTTPError(url, 404, "nf", {}, io.BytesIO())

    assert yr.wiki_lookup("x", "ru", TODAY, fetch=fetch) == ("x", [])


def test_caption_track_prefers_original_language():
    info = {"language": "ru", "subtitles": {},
            "automatic_captions": {"ru": [{"ext": "json3", "url": "tr"}],
                                   "ru-orig": [{"ext": "vtt", "url": "v"}, {"ext": "json3", "url": "orig"}]}}
    assert yr.caption_track(info)["url"] == "orig"
    info["subtitles"] = {"ru": [{"ext": "json3", "url": "manual"}]}
    assert yr.caption_track(info)["url"] == "manual"
    assert yr.caption_track({"language": "de", "subtitles": {}, "automatic_captions": {}}) is None


def test_json3_text_joins_segments():
    data = {"events": [{"segs": [{"utf8": "Привет,"}, {"utf8": " друзья"}]}, {"segs": [{"utf8": "\n"}]},
                       {}, {"segs": [{"utf8": "Pepsi  знают\nвсе."}]}]}
    assert yr.json3_text(data) == "Привет, друзья Pepsi знают все."


def test_save_captions_writes_text_with_header(tmp_path):
    info = {"id": "zz", "title": "Ролик", "channel": "Канал", "view_count": 1500, "duration": 125,
            "upload_date": "20210313", "language": "ru",
            "automatic_captions": {"ru-orig": [{"ext": "json3", "url": "u"}]}}
    out = yr.save_captions("https://youtu.be/zz", tmp_path, extract=lambda u, f: info,
                           fetch=lambda u: json.dumps({"events": [{"segs": [{"utf8": "текст"}]}]}).encode())
    text = out.read_text("utf-8")
    assert out == tmp_path / "research/competitors/zz.txt"
    assert text.startswith("# Ролик\nКанал: Канал\n") and "1,5 тыс" in text and text.endswith("текст\n")


def test_main_wiki_appends_to_demand(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(yr, "wiki_lookup", lambda a, l, t: (a, [10, 20]))
    assert yr.main(["--wiki", "Pepsi", "--run", str(tmp_path)]) == 0
    assert yr.main(["--wiki", "Pepsi", "--run", str(tmp_path)]) == 0
    assert (tmp_path / "demand.md").read_text("utf-8").count("## Википедия (ru): «Pepsi»") == 2


def test_main_needs_exactly_one_mode(capsys):
    import pytest
    with pytest.raises(SystemExit):
        yr.main([])
    with pytest.raises(SystemExit):
        yr.main(["pepsi", "--wiki", "Pepsi"])
    with pytest.raises(SystemExit):
        yr.main(["--subs", "https://youtu.be/x"])


def test_main_reports_network_error(monkeypatch, capsys):
    def boom(*a, **k):
        raise RuntimeError("сеть недоступна")

    monkeypatch.setattr(yr, "search", boom)
    assert yr.main(["pepsi"]) == 1
    assert "сеть недоступна" in capsys.readouterr().err
