import json
from pathlib import Path

import pytest

from tools.archive_search import parse_commons, search, write_image

FIXTURE = json.loads(Path("fixtures/commons_sample.json").read_text("utf-8"))


def _by_id():
    return {c["id"]: c for c in parse_commons(FIXTURE)}


def test_commons_keeps_pd_cc0_ccby():
    assert sorted(_by_id()) == ["1", "2", "3"]
    assert _by_id()["2"]["license"] == "CC BY 4.0"


def test_commons_drops_ccbysa_and_unknown_license():
    assert not {"4", "5"} & set(_by_id())


def test_commons_keeps_author_and_strips_html():
    assert _by_id()["1"]["author"] == "NASA"
    assert _by_id()["2"]["author"] == "Анна & Боб"


def test_commons_drops_small_and_non_image():
    assert not {"6", "7"} & set(_by_id())


def test_commons_drops_portrait_image():
    assert "8" not in _by_id()


def test_commons_candidate_fields():
    c = _by_id()["1"]
    assert c["source"] == "Wikimedia Commons" and c["download_url"].endswith("a.jpg")
    assert c["url"].startswith("https://commons.wikimedia.org/") and (c["width"], c["height"]) == (3000, 2000)


def test_search_sends_generic_user_agent_query():
    urls = []

    def fetch(url):
        urls.append(url)
        return json.dumps(FIXTURE).encode()

    assert len(search("луна", 2, fetch=fetch, delay_sec=0)) == 2
    assert "gsrnamespace=6" in urls[0] and "extmetadata" in urls[0]


def test_commons_retries_network_error_then_fails():
    calls = []

    def fetch(url):
        calls.append(url)
        raise OSError("net")

    with pytest.raises(RuntimeError, match="Wikimedia"):
        search("луна", 2, fetch=fetch, delay_sec=0)
    assert len(calls) == 3


def test_write_image_fills_visual(tmp_path):
    tl = {"chapters": [{"id": 1, "scenes": [{"id": "1-1", "visual": {"type": "archive", "query": "moon"}}]}]}
    (tmp_path / "timeline.json").write_text(json.dumps(tl), "utf-8")
    path = tmp_path / "assets" / "images" / "a.jpg"
    write_image(tmp_path, "1-1", _by_id()["1"], path)
    v = json.loads((tmp_path / "timeline.json").read_text("utf-8"))["chapters"][0]["scenes"][0]["visual"]
    assert v["type"] == "archive" and v["query"] == "moon" and v["path"] == "assets/images/a.jpg"
    assert v["license"] == "Public domain" and v["attribution"] == "NASA" and v["width"] == 3000
