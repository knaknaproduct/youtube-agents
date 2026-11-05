import json

from tools.licenses import attribution_lines, parse_licenses
from tools.music_search import parse_openverse, record_license, search, write_music

HEADER = "| file | source | url | license | attribution_required | downloaded | screenshot |\n|---|---|---|---|---|---|---|\n"


def track(**over) -> dict:
    base = {"id": "uuid-1", "foreign_identifier": "123", "title": "Calm", "creator": "Автор",
            "source": "jamendo", "license": "by", "license_version": "3.0",
            "license_url": "https://creativecommons.org/licenses/by/3.0/", "duration": 120000,
            "foreign_landing_url": "https://www.jamendo.com/track/123",
            "url": "https://prod-1.storage.jamendo.com/?trackid=123&format=mp32"}
    return {**base, **over}


def test_parse_keeps_only_commercial_licenses_and_long_enough():
    response = {"results": [track(), track(license="by-nc"), track(license="by-nd"),
                            track(license="cc0", foreign_identifier="7"), track(duration=30000)]}
    cands = parse_openverse(response, min_duration_sec=60)
    assert [c["id"] for c in cands] == ["123", "7"]
    assert cands[0]["license"] == "CC BY 3.0" and cands[0]["attribution_required"] is True
    assert cands[1]["attribution_required"] is False
    assert cands[0]["duration_sec"] == 120


def test_search_filters_by_license_on_the_server():
    urls = []

    def fetch(url):
        urls.append(url)
        return json.dumps({"results": [track()]}).encode()

    assert len(search("calm piano", 60, 5, fetch=fetch)) == 1
    assert "license=by,cc0" in urls[0] and "source=jamendo" in urls[0]


def test_record_license_gives_attribution_with_author(tmp_path):
    md = tmp_path / "LICENSES.md"
    md.write_text(HEADER, "utf-8")
    cand = parse_openverse({"results": [track(title="A | B")]}, 60)[0]
    path = tmp_path / "jamendo_123.mp3"
    record_license(cand, path, md)
    record_license(cand, path, md)  # повторный выбор не дублирует строку
    rec = parse_licenses(md)["jamendo_123.mp3"]
    assert md.read_text("utf-8").count("jamendo_123.mp3 |") == 1
    assert rec["license"] == "CC BY 3.0"
    assert (tmp_path / "licenses" / "jamendo_123.json").exists()
    line = attribution_lines({"music": [{"file": "assets/music/jamendo_123.mp3", "from_chapter": 1}]}, parse_licenses(md))[0]
    assert "Автор" in line and "CC BY 3.0" in line and "A | B" in line


def _music_after(tmp_path, *picks):
    (tmp_path / "timeline.json").write_text(json.dumps({"channel": "science", "chapters": []}), "utf-8")
    for path, chapter in picks:
        write_music(tmp_path, path, chapter)
    return json.loads((tmp_path / "timeline.json").read_text("utf-8"))


def test_write_music_keeps_other_fields(tmp_path):
    tl = _music_after(tmp_path, ("assets/music/a.mp3", 1))
    assert tl["music"] == [{"file": "assets/music/a.mp3", "from_chapter": 1}]
    assert tl["channel"] == "science"


def test_write_music_replaces_same_chapter(tmp_path):
    tl = _music_after(tmp_path, ("assets/music/a.mp3", 1), ("assets/music/b.mp3", 1))
    assert tl["music"] == [{"file": "assets/music/b.mp3", "from_chapter": 1}]


def test_write_music_sorts_by_chapter(tmp_path):
    tl = _music_after(tmp_path, ("assets/music/b.mp3", 4), ("assets/music/a.mp3", 1))
    assert [m["from_chapter"] for m in tl["music"]] == [1, 4]
