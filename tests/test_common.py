import json

import pytest

from tools.common import effective_config, effective_style, find_scene, iter_scenes, load_config, load_timeline, retry, save_timeline, write_status


def always_fails():
    raise OSError("net")


def test_retry_succeeds_on_third_attempt():
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise OSError("net")
        return "ok"

    assert retry(flaky, attempts=3, delay_sec=0) == "ok" and len(calls) == 3


def test_retry_raises_last_error_after_three_attempts():
    with pytest.raises(OSError, match="net"):
        retry(always_fails, attempts=3, delay_sec=0)


def test_write_status_works_in_cyrillic_run_dir(tmp_path):
    run = tmp_path / "2026-11-03-тема про кофе"
    run.mkdir()
    write_status(run, "tts", "failed", "сеть")
    data = json.loads((run / "status.json").read_text("utf-8"))
    assert data["tts"] == {"state": "failed", "detail": "сеть"}


def test_timeline_roundtrip_keeps_cyrillic(tmp_path):
    save_timeline(tmp_path, {"lang": "ru", "scenes": [{"voiceover": "Привет, «мир»"}]})
    assert load_timeline(tmp_path)["scenes"][0]["voiceover"] == "Привет, «мир»"
    assert "Привет" in (tmp_path / "timeline.json").read_text("utf-8")


def test_config_has_pinned_values():
    cfg = load_config()
    assert cfg["pause_sec"] == 0.3 and cfg["render"]["fps"] == 30
    assert cfg["render"]["width"] == 1920 and cfg["render"]["height"] == 1080
    assert cfg["voices"]["ru"] == "ru-RU-DmitryNeural" and cfg["target_sec"] == 1200


def test_retry_does_not_repeat_no_retry_errors():
    calls = []

    def fatal():
        calls.append(1)
        raise PermissionError("bad key")

    with pytest.raises(PermissionError):
        retry(fatal, attempts=3, delay_sec=0, no_retry=(PermissionError,))
    assert len(calls) == 1


TL = {"chapters": [{"id": 1, "scenes": [{"id": "1-1"}, {"id": "1-2"}]}, {"id": 2, "scenes": [{"id": "2-1"}]}]}


def test_iter_scenes_keeps_chapter_order():
    assert [s["id"] for s in iter_scenes(TL)] == ["1-1", "1-2", "2-1"]


def test_iter_scenes_returns_same_objects():
    iter_scenes(TL)[0]["mark"] = 1
    assert TL["chapters"][0]["scenes"][0].pop("mark") == 1


def test_find_scene_reports_known_ids():
    assert find_scene(TL, "2-1") is TL["chapters"][1]["scenes"][0]
    with pytest.raises(RuntimeError, match="1-1, 1-2, 2-1"):
        find_scene(TL, "9-9")


FORMAT_CFG = {"pause_sec": 0.3, "max_scene_sec": 15,
              "formats": {"stickman-joke": {"max_scene_sec": 8, "pause_sec": 0.2, "graphics": True,
                                            "style": {"accent": "E0A92E"}}}}


def test_format_overrides_numbers_without_touching_source():
    got = effective_config(FORMAT_CFG, {"format": "stickman-joke"})
    assert got["max_scene_sec"] == 8 and got["pause_sec"] == 0.2 and FORMAT_CFG["max_scene_sec"] == 15


def test_no_format_returns_config_as_is():
    assert effective_config(FORMAT_CFG, {}) == FORMAT_CFG


def test_unknown_format_is_an_error():
    with pytest.raises(ValueError, match="stickman-x"):
        effective_config(FORMAT_CFG, {"format": "stickman-x"})


def test_format_style_replaces_only_its_keys():
    cfg = effective_config(FORMAT_CFG, {"format": "stickman-joke"})
    assert effective_style({"accent": "000000", "text": "FFFFFF"}, cfg) == {"accent": "E0A92E", "text": "FFFFFF"}
    assert effective_style({"accent": "000000"}, FORMAT_CFG) == {"accent": "000000"}
