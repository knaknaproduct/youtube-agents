import json
import subprocess
import sys

from tests.helpers import make_clip, needs_ffmpeg
from tools.common import load_config
from tools.validate import check_final, validate, validate_topics

cfg = load_config()


def scenes_with_words(words: int) -> dict:
    return {"lang": "ru", "scenes": [{"id": 1, "voiceover": " ".join(["слово"] * words),
                                      "on_screen": "", "stock_query": "кофе"}]}


def _base() -> dict:
    return {"lang": "ru", "scenes": [{"id": 1, "voiceover": "Привет", "on_screen": "", "stock_query": "кофе"}]}


def tl_with_clip(clip, audio_sec=None) -> dict:
    tl = _base()
    tl["scenes"][0]["clip"] = clip
    if audio_sec is not None:
        tl["scenes"][0]["audio"] = {"sec": audio_sec}
    return tl


def tl_with_audio_sec(sec) -> dict:
    tl = _base()
    tl["scenes"][0]["audio"] = {"sec": sec}
    return tl


def test_script_stage_rejects_empty_voiceover():
    tl = {"lang": "ru", "scenes": [{"id": 1, "voiceover": "  ", "on_screen": "", "stock_query": "кофе"}]}
    assert any("scene 1" in e and "voiceover" in e for e in validate(tl, "script"))


def test_script_stage_requires_stock_query():
    tl = {"lang": "ru", "scenes": [{"id": 1, "voiceover": "Привет", "on_screen": "", "stock_query": ""}]}
    assert any("stock_query" in e for e in validate(tl, "script"))


def test_script_stage_rejects_estimated_total_over_max():
    tl = scenes_with_words(words=200)
    assert any("max_duration_sec" in e for e in validate(tl, "script", config={"max_duration_sec": 60}))


def test_script_stage_rejects_bad_lang_and_duplicate_ids():
    tl = _base()
    tl["lang"] = "de"
    tl["scenes"].append(dict(tl["scenes"][0]))
    errs = validate(tl, "script")
    assert any("lang" in e for e in errs) and any("id" in e for e in errs)


def test_script_stage_ok():
    assert validate(_base(), "script") == []


def test_unknown_stage_raises():
    import pytest
    with pytest.raises(ValueError):
        validate(_base(), "bogus")


def test_visuals_stage_requires_clip_license_fields():
    tl = tl_with_clip({"path": "a.mp4", "source": "Pexels", "url": "", "license": ""})
    errs = validate(tl, "visuals")
    assert any("license" in e for e in errs) and any("url" in e for e in errs)


def test_visuals_stage_requires_clip():
    assert any("scene 1" in e and "clip" in e for e in validate(_base(), "visuals"))


def test_tts_stage_rejects_clip_shorter_than_scene():
    tl = tl_with_clip({"path": "c1.mp4", "source": "s", "url": "u", "license": "l"}, audio_sec=5.0)
    errs = validate(tl, "tts", durations={"c1.mp4": 4.0})
    assert any("scene 1" in e and "4.0" in e for e in errs)


def test_tts_stage_accepts_long_enough_clip():
    tl = tl_with_clip({"path": "c1.mp4", "source": "s", "url": "u", "license": "l"}, audio_sec=5.0)
    assert validate(tl, "tts", durations={"c1.mp4": 5.3}) == []


def test_tts_stage_requires_positive_audio_sec():
    assert any("audio.sec" in e for e in validate(tl_with_audio_sec(0), "tts", durations={}))


def test_render_stage_requires_music_license():
    tl = {"music": {"file": "assets/music/a.mp3"}, "scenes": []}
    assert any("LICENSES.md" in e for e in validate(tl, "render", licenses={}))


def test_topics_need_five_with_two_sources_each():
    ok = {"topics": [{"id": i, "title": "t", "why": "w", "risks": "r", "sources": ["u1", "u2"]} for i in range(5)]}
    assert validate_topics(ok) == []
    ok["topics"][2]["sources"] = ["u1"]
    assert any("topic 2" in e for e in validate_topics(ok))
    assert any("5" in e for e in validate_topics({"topics": ok["topics"][:4]}))


def test_cli_exit_code_1_on_errors_in_cyrillic_run_dir(tmp_path):
    run = tmp_path / "2026-11-03-тема про кофе"
    run.mkdir()
    tl = {"lang": "ru", "scenes": [{"id": 1, "voiceover": " ", "on_screen": "", "stock_query": "кофе"}]}
    (run / "timeline.json").write_text(json.dumps(tl, ensure_ascii=False), "utf-8")
    r = subprocess.run([sys.executable, "-m", "tools.validate", "--run", str(run), "--stage", "script"],
                       capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 1 and "voiceover" in r.stdout


def test_cli_ok_exit_0(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    (run / "timeline.json").write_text(json.dumps(_base(), ensure_ascii=False), "utf-8")
    r = subprocess.run([sys.executable, "-m", "tools.validate", "--run", str(run), "--stage", "script"],
                       capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0 and "OK" in r.stdout


@needs_ffmpeg
def test_check_final_flags_wrong_resolution(tmp_path):
    clip = make_clip(tmp_path / "f.mp4", 2, 640, 360, audio=True)
    assert any("1080x1920" in e for e in check_final(clip, cfg))


@needs_ffmpeg
def test_check_final_flags_missing_audio_and_too_long(tmp_path):
    clip = make_clip(tmp_path / "s.mp4", 3, 1080, 1920)
    errs = check_final(clip, {**cfg, "max_duration_sec": 1})
    assert any("audio" in e for e in errs) and any("max_duration_sec" in e for e in errs)


@needs_ffmpeg
def test_check_final_ok(tmp_path):
    clip = make_clip(tmp_path / "g.mp4", 2, 1080, 1920, audio=True)
    assert check_final(clip, cfg) == []
