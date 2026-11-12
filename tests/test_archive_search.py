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


CC_BY = {"id": "7", "type": "archive", "title": "File:Vase.jpg", "url": "https://commons.wikimedia.org/wiki/File:Vase.jpg",
         "preview": "https://x/v.jpg", "source": "Wikimedia Commons", "license": "CC BY 4.0",
         "width": 2000, "height": 1200, "download_url": "https://upload.wikimedia.org/v.jpg", "author": "Иван"}


def _fake_ref_env(monkeypatch):
    import tools.archive_search as mod

    monkeypatch.setattr(mod, "search", lambda q, n, **kw: [CC_BY])

    def fake_download(cand, dest_dir, ext="jpg", **kw):
        dest_dir = Path(dest_dir)
        dest_dir.mkdir(parents=True, exist_ok=True)
        p = dest_dir / f"wikimedia_commons_{cand['id']}.{ext}"
        from PIL import Image
        Image.new("RGB", (3000, 1500), "white").save(p, "PNG")
        return p

    monkeypatch.setattr(mod, "download", fake_download)
    return mod


def test_pick_ref_downloads_into_refs_and_records_license(tmp_path, monkeypatch):
    mod = _fake_ref_env(monkeypatch)
    assert mod.main(["ваза", "--run", str(tmp_path), "--pick", "7", "--ref", "vase"]) == 0
    from PIL import Image
    with Image.open(tmp_path / "assets" / "refs" / "vase.jpg") as im:
        assert (im.format, im.size) == ("JPEG", (1024, 512))
    assert sorted(p.name for p in (tmp_path / "assets" / "refs").iterdir()) == ["refs.json", "vase.jpg"]
    rec = mod.load_refs(tmp_path)["vase"]
    assert rec == {"path": "assets/refs/vase.jpg", "source": "Wikimedia Commons", "url": CC_BY["url"],
                   "license": "CC BY 4.0", "attribution": "Иван", "width": 2000, "height": 1200}
    assert not list((tmp_path / "assets" / "refs").glob("*.part"))


def test_load_refs_empty_without_file(tmp_path):
    from tools.archive_search import load_refs
    assert load_refs(tmp_path) == {}


def test_ref_and_scene_together_is_error(tmp_path, monkeypatch):
    mod = _fake_ref_env(monkeypatch)
    with pytest.raises(SystemExit) as e:
        mod.main(["ваза", "--run", str(tmp_path), "--pick", "7", "--ref", "vase", "--scene", "1-1"])
    assert e.value.code == 2


def test_ref_name_must_be_simple(tmp_path, monkeypatch):
    mod = _fake_ref_env(monkeypatch)
    with pytest.raises(SystemExit) as e:
        mod.main(["ваза", "--run", str(tmp_path), "--pick", "7", "--ref", "../Vase"])
    assert e.value.code == 2


def test_pick_ref_ignores_query_in_download_url(tmp_path, monkeypatch):
    """Wikimedia дописывает ?utm_...: расширение берём из пути ссылки."""
    mod = _fake_ref_env(monkeypatch)
    cand = dict(CC_BY, download_url="https://upload.wikimedia.org/v.jpg?utm_source=commons.wikimedia.org&utm_content=original")
    monkeypatch.setattr(mod, "search", lambda q, n, **kw: [cand])
    assert mod.main(["ваза", "--run", str(tmp_path), "--pick", "7", "--ref", "vase"]) == 0
    assert mod.load_refs(tmp_path)["vase"]["path"] == "assets/refs/vase.jpg"
