import json
import os
import ssl
from pathlib import Path

import pytest

from tools.stock_search import (
    PixabayProvider,
    download,
    parse_pixabay,
    provider_from_env,
    ssl_context,
)


@pytest.fixture(autouse=True)
def no_pixabay_key_from_host(monkeypatch):
    monkeypatch.delenv("PIXABAY_API_KEY", raising=False)


def load_fixture(name: str) -> dict:
    path = Path(__file__).resolve().parent.parent / "fixtures" / name
    return json.loads(path.read_text("utf-8"))








def test_provider_from_env_reads_dotenv(monkeypatch, tmp_path):
    monkeypatch.delenv("PIXABAY_API_KEY", raising=False)
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text('# c\n\nOTHER=1\nPIXABAY_API_KEY="abc123"\n', "utf-8")
    assert isinstance(provider_from_env(), PixabayProvider)
    assert provider_from_env().api_key == "abc123"


def test_provider_from_env_env_wins(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("PIXABAY_API_KEY=fromfile\n", "utf-8")
    monkeypatch.setenv("PIXABAY_API_KEY", "fromenv")
    assert provider_from_env().api_key == "fromenv"


def _cand():
    return parse_pixabay(load_fixture("pixabay_sample.json"), 4.0)[0]


def test_download_retries_then_raises(tmp_path):
    calls = []

    def always_fails(url):
        calls.append(url)
        raise OSError("boom")

    with pytest.raises(OSError):
        download(_cand(), tmp_path, fetch=always_fails, delay_sec=0)
    assert len(calls) == 3
    assert not list(tmp_path.glob("*.mp4"))


def test_download_writes_file_and_skips_existing(tmp_path):
    calls = []

    def ok(url):
        calls.append(url)
        return b"video-bytes"

    dest = tmp_path / "sub"
    p = download(_cand(), dest, fetch=ok, delay_sec=0)
    assert p == dest / "pixabay_1001.mp4" and p.read_bytes() == b"video-bytes"
    assert download(_cand(), dest, fetch=ok, delay_sec=0) == p
    assert len(calls) == 1


def _cli_env(monkeypatch, fetched):
    """main() с подставленными fetch_json (фикстура) и fetch (без сети)."""
    import tools.stock_search as ss

    fixture = load_fixture("pixabay_sample.json")
    monkeypatch.setattr(ss, "provider_from_env",
                        lambda: PixabayProvider("k", fetch_json=lambda url, headers: fixture, cache_dir=None))
    real_download = ss.download

    def fake_download(cand, dest_dir):
        def fetch(url):
            fetched.append(url)
            return b"bytes"
        return real_download(cand, dest_dir, fetch=fetch, delay_sec=0)

    monkeypatch.setattr(ss, "download", fake_download)
    return ss


def test_cli_download_pick_takes_candidate_with_that_id(monkeypatch, tmp_path, capsys):
    fetched = []
    ss = _cli_env(monkeypatch, fetched)
    code = ss.main(["coffee", "--min-duration", "4", "--download", str(tmp_path), "--pick", "1001"])
    assert code == 0
    out = capsys.readouterr().out.strip()
    assert out == str(tmp_path / "pixabay_1001.mp4")
    assert len(fetched) == 1 and "1001" in fetched[0]


def test_cli_download_without_pick_keeps_first(monkeypatch, tmp_path, capsys):
    ss = _cli_env(monkeypatch, [])
    assert ss.main(["coffee", "--download", str(tmp_path)]) == 0
    assert capsys.readouterr().out.strip() == str(tmp_path / "pixabay_1001.mp4")


def test_cli_download_pick_unknown_id_exits_2(monkeypatch, tmp_path, capsys):
    fetched = []
    ss = _cli_env(monkeypatch, fetched)
    # клип есть в выдаче, но короче --min-duration, поэтому не кандидат
    code = ss.main(["coffee", "--min-duration", "4", "--download", str(tmp_path), "--pick", "5550001"])
    assert code == 2
    assert "5550001" in capsys.readouterr().err
    assert fetched == [] and not list(tmp_path.glob("*.mp4"))


def test_cli_pick_requires_download(monkeypatch, capsys):
    ss = _cli_env(monkeypatch, [])
    with pytest.raises(SystemExit) as e:
        ss.main(["coffee", "--pick", "1001"])
    assert e.value.code == 2


# --- --run/--scene: запись clip в timeline.json -------------------------------------------

def _run_with_timeline(tmp_path):
    run = tmp_path / "2026-11-05-тема про космос"
    (run / "assets" / "clips").mkdir(parents=True)
    tl = {"music": [], "chapters": [{"id": 1, "title": "Глава", "scenes": [
        {"id": "1-1", "voiceover": "Первая", "on_screen": "", "visual": {"type": "stock", "query": "galaxy"}},
        {"id": "1-2", "voiceover": "Вторая", "on_screen": "", "visual": {"type": "stock", "query": "stars"},
         "audio": {"path": "assets/voice/scene_1-2.mp3", "sec": 2.0}},
    ]}]}
    (run / "timeline.json").write_text(json.dumps(tl, ensure_ascii=False, indent=2), "utf-8")
    return run, tl


def test_write_clip_keeps_type_and_query(monkeypatch, tmp_path, capsys):
    run, before = _run_with_timeline(tmp_path)
    ss = _cli_env(monkeypatch, [])
    code = ss.main(["stars", "--min-duration", "4", "--download", str(run / "assets" / "clips"),
                    "--pick", "1001", "--run", str(run), "--scene", "1-2"])
    assert code == 0, capsys.readouterr().err
    tl = json.loads((run / "timeline.json").read_text("utf-8"))
    visual = tl["chapters"][0]["scenes"][1]["visual"]
    assert visual == {
        "type": "stock", "query": "stars",
        "path": "assets/clips/pixabay_1001.mp4",
        "source": "Pixabay",
        "url": "https://pixabay.com/videos/id-1001/",
        "license": "Pixabay Content License",
        "attribution": "anna",
        "width": 1920, "height": 1080,
    }
    assert (run / visual["path"]).exists()
    tl["chapters"][0]["scenes"][1]["visual"] = before["chapters"][0]["scenes"][1]["visual"]
    assert tl == before


def test_used_urls_excluded_from_candidates(monkeypatch, tmp_path, capsys):
    run, _ = _run_with_timeline(tmp_path)
    tl = json.loads((run / "timeline.json").read_text("utf-8"))
    tl["chapters"][0]["scenes"][0]["visual"]["url"] = "https://pixabay.com/videos/id-1001/"
    (run / "timeline.json").write_text(json.dumps(tl), "utf-8")
    ss = _cli_env(monkeypatch, [])
    assert ss.main(["stars", "--run", str(run)]) == 0
    assert [c["id"] for c in json.loads(capsys.readouterr().out)] == ["3003"]


def test_cli_run_scene_missing_scene_exits_2_without_download(monkeypatch, tmp_path, capsys):
    run, before = _run_with_timeline(tmp_path)
    fetched = []
    ss = _cli_env(monkeypatch, fetched)
    code = ss.main(["latte", "--download", str(run / "assets" / "clips"), "--pick", "1001",
                    "--run", str(run), "--scene", "7-7"])
    assert code == 2
    assert "7" in capsys.readouterr().err
    assert fetched == []
    assert json.loads((run / "timeline.json").read_text("utf-8")) == before


@pytest.mark.parametrize("args", [
    ["--scene", "1-1"],                                               # без --run
    ["--download", "D", "--run", "R", "--scene", "1-1"],                # без --pick
    ["--download", "D", "--pick", "1", "--scene", "1-1"],               # без --run
])
def test_cli_run_scene_argument_combinations(monkeypatch, args):
    ss = _cli_env(monkeypatch, [])
    with pytest.raises(SystemExit) as e:
        ss.main(["latte", *args])
    assert e.value.code == 2


# --- ошибки HTTP --------------------------------------------------------------------

import urllib.error  # noqa: E402

SECRET = "secret-key-123"


def _http_error(code):
    return urllib.error.HTTPError(PIXABAY_SEARCH, code, "err", {}, None)


PIXABAY_SEARCH = "https://pixabay.com/api/videos/?q=x"


def _raising(exc):
    calls = []

    def fetch_json(url, headers):
        calls.append(url)
        raise exc

    return fetch_json, calls








def test_cli_bad_key_exits_2_with_message(monkeypatch, capsys):
    import tools.stock_search as ss
    fetch, _ = _raising(_http_error(401))
    monkeypatch.setattr(ss, "provider_from_env",
                        lambda: PixabayProvider(SECRET, fetch_json=fetch, delay_sec=0, cache_dir=None))
    assert ss.main(["coffee"]) == 2
    err = capsys.readouterr().err
    assert "PIXABAY_API_KEY" in err and SECRET not in err and "Traceback" not in err


def test_cli_download_network_failure_exits_2(monkeypatch, tmp_path, capsys):
    import tools.stock_search as ss
    fixture = load_fixture("pixabay_sample.json")
    monkeypatch.setattr(ss, "provider_from_env",
                        lambda: PixabayProvider("k", fetch_json=lambda url, headers: fixture, cache_dir=None))
    real = ss.download

    def failing(cand, dest_dir):
        def fetch(url):
            raise urllib.error.URLError("no route")
        return real(cand, dest_dir, fetch=fetch, delay_sec=0)

    monkeypatch.setattr(ss, "download", failing)
    assert ss.main(["coffee", "--download", str(tmp_path)]) == 2
    assert "скачать" in capsys.readouterr().err


# --- Pixabay --------------------------------------------------------------------------------

PIXABAY_SECRET = "pixabay-secret-value"


def pixabay_provider(fetch, cache_dir=None):
    return PixabayProvider(PIXABAY_SECRET, fetch_json=fetch, delay_sec=0, cache_dir=cache_dir)






def test_parse_pixabay_skips_empty_large_file():
    by_id = {c["id"]: c for c in parse_pixabay(load_fixture("pixabay_sample.json"), 4.0)}
    assert by_id["3003"]["download_url"].endswith("3003_medium.mp4")


def test_pixabay_search_sends_query_and_respects_limit():
    urls = []

    def fetch(url, headers):
        urls.append(url)
        return load_fixture("pixabay_sample.json")

    cands = pixabay_provider(fetch).search("coffee pour", 4.0, 2)
    assert [c["id"] for c in cands] == ["1001", "3003"]
    assert urls[0].startswith("https://pixabay.com/api/videos/?")
    assert "q=coffee+pour" in urls[0] and "safesearch=true" in urls[0]
    assert "video_type=film" in urls[0]






def test_missing_keys_error_names_pixabay(monkeypatch, tmp_path):
    monkeypatch.delenv("PIXABAY_API_KEY", raising=False)
    monkeypatch.chdir(tmp_path)
    with pytest.raises(RuntimeError, match="PIXABAY_API_KEY"):
        provider_from_env()


def test_pixabay_cache_reuses_response_and_keeps_key_out(tmp_path):
    calls = []

    def fetch(url, headers):
        calls.append(url)
        return load_fixture("pixabay_sample.json")

    provider = pixabay_provider(fetch, cache_dir=tmp_path)
    assert provider.search("coffee") == provider.search("coffee")
    assert len(calls) == 1
    provider.search("tea")
    assert len(calls) == 2
    for f in tmp_path.iterdir():
        assert PIXABAY_SECRET not in f.name and PIXABAY_SECRET not in f.read_text("utf-8")


def test_pixabay_cache_expires_after_a_day(tmp_path):
    calls = []

    def fetch(url, headers):
        calls.append(url)
        return load_fixture("pixabay_sample.json")

    provider = pixabay_provider(fetch, cache_dir=tmp_path)
    provider.search("coffee")
    (cached,) = tmp_path.iterdir()
    os.utime(cached, (0, 0))
    provider.search("coffee")
    assert len(calls) == 2


def test_pixabay_broken_cache_is_ignored(tmp_path):
    provider = pixabay_provider(lambda url, headers: load_fixture("pixabay_sample.json"),
                                cache_dir=tmp_path)
    provider.search("coffee")
    (cached,) = tmp_path.iterdir()
    cached.write_text("{oops", "utf-8")
    assert provider.search("coffee")


@pytest.mark.parametrize("code", [400, 401, 403])
def test_pixabay_bad_key_is_not_retried_and_hides_key(code):
    calls = []

    def fetch(url, headers):
        calls.append(url)
        raise urllib.error.HTTPError(url, code, "err", {}, None)

    with pytest.raises(RuntimeError, match="PIXABAY_API_KEY неверный") as e:
        pixabay_provider(fetch).search("x")
    assert len(calls) == 1 and PIXABAY_SECRET not in str(e.value)


def test_pixabay_rate_limit_is_not_retried():
    calls = []

    def fetch(url, headers):
        calls.append(url)
        raise urllib.error.HTTPError(url, 429, "err", {}, None)

    with pytest.raises(RuntimeError, match="лимит запросов к Pixabay"):
        pixabay_provider(fetch).search("x")
    assert len(calls) == 1


def test_pixabay_server_error_retries_and_hides_key():
    calls = []

    def fetch(url, headers):
        calls.append(url)
        raise urllib.error.HTTPError(url, 500, "err", {}, None)

    with pytest.raises(RuntimeError, match="Pixabay не отвечает") as e:
        pixabay_provider(fetch).search("x")
    assert len(calls) == 3 and PIXABAY_SECRET not in str(e.value)


def test_download_names_file_after_source(tmp_path):
    cand = parse_pixabay(load_fixture("pixabay_sample.json"), 4.0)[0]
    path = download(cand, tmp_path, fetch=lambda url: b"video", delay_sec=0)
    assert path == tmp_path / "pixabay_1001.mp4"


def test_ssl_context_verifies_certificates():
    context = ssl_context()
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
    assert context.get_ca_certs()


def test_pixabay_picks_lightest_file_at_least_1080_high():
    by_id = {c["id"]: c for c in parse_pixabay(load_fixture("pixabay_sample.json"), 4.0)}
    assert by_id["1001"]["download_url"].endswith("1001_medium.mp4")
    assert (by_id["1001"]["width"], by_id["1001"]["height"]) == (1920, 1080)


def test_pixabay_drops_portrait_clips():
    ids = [c["id"] for c in parse_pixabay(load_fixture("pixabay_sample.json"), 4.0)]
    assert ids == ["1001", "3003"]


def test_pixabay_drops_clips_below_1280_wide():
    hit = {"id": 9, "duration": 10, "videos": {"small": {
        "url": "https://x/9.mp4", "width": 960, "height": 540, "size": 5}}}
    assert parse_pixabay({"hits": [hit]}, 4.0) == []


def test_write_clip_replaces_generated_visual(tmp_path):
    from tools.stock_search import write_clip
    tl = {"chapters": [{"id": 1, "scenes": [{"id": "1-1", "visual": {
        "type": "chart", "query": "q", "spec": {"kind": "bar"}, "data_source": "u"}}]}]}
    (tmp_path / "timeline.json").write_text(json.dumps(tl), "utf-8")
    cand = parse_pixabay(load_fixture("pixabay_sample.json"), 4.0)[0]
    visual = write_clip(tmp_path, "1-1", cand, tmp_path / "a.mp4")
    assert visual["type"] == "stock" and visual["query"] == "q" and "spec" not in visual


def test_parse_pixabay_keeps_tags_for_choosing_a_clip():
    hit = {"id": 7, "duration": 20, "pageURL": "https://pixabay.com/videos/id-7/", "tags": "comet, space",
           "videos": {"large": {"url": "https://x/7.mp4", "width": 1920, "height": 1080, "size": 10}}}
    assert parse_pixabay({"hits": [hit]}, 4.0)[0]["tags"] == "comet, space"
