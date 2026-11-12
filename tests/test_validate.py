import json
import subprocess
import sys

import pytest

from tests.helpers import make_clip, needs_ffmpeg, scene, stock_visual, timeline
from tools.common import iter_scenes, load_config
from tools.validate import allowed_visuals, check_final, duration_limits, validate, validate_topics

cfg = load_config()


def test_limits_for_20_minutes():
    assert duration_limits({"target_sec": 1200}, cfg) == (1020, 1380)


def test_limits_use_config_target_without_timeline_value():
    assert duration_limits({}, cfg) == (1020, 1380)


def test_script_ok():
    tl = timeline(chapters=3, scenes_per_chapter=4)
    assert validate(tl, "script", config=cfg) == []


def test_script_rejects_empty_voiceover():
    tl = timeline()
    tl["chapters"][0]["scenes"][0]["voiceover"] = "  "
    assert any("1-1" in e and "voiceover" in e for e in validate(tl, "script", config=cfg))


def test_script_rejects_scene_over_15_sec():
    tl = timeline()
    tl["chapters"][0]["scenes"][0]["voiceover"] = " ".join(["слово"] * 50)
    assert any("1-1" in e and "15" in e for e in validate(tl, "script", config=cfg))


def test_script_chapter_count_long_needs_6_to_10():
    assert any("6" in e and "глав" in e for e in validate(timeline(chapters=5, target_sec=1200), "script", config=cfg))
    assert any("глав" in e for e in validate(timeline(chapters=11, target_sec=1200), "script", config=cfg))


def test_script_chapter_count_short_needs_3():
    assert any("глав" in e for e in validate(timeline(chapters=2), "script", config=cfg))


def test_script_rejects_total_outside_limits():
    assert any("оценка" in e for e in validate(timeline(chapters=6, target_sec=1200), "script", config=cfg))


def test_script_rejects_duplicate_scene_id():
    tl = timeline()
    tl["chapters"][1]["scenes"][0]["id"] = "1-1"
    assert any("1-1" in e and "повтор" in e for e in validate(tl, "script", config=cfg))


def test_script_rejects_empty_chapter_title():
    tl = timeline()
    tl["chapters"][1]["title"] = " "
    assert any("глава 2" in e for e in validate(tl, "script", config=cfg))


def test_script_rejects_unknown_visual_type():
    tl = timeline()
    tl["chapters"][0]["scenes"][0]["visual"]["type"] = "gif"
    assert any("gif" in e for e in validate(tl, "script", config=cfg))


def test_unknown_stage_raises():
    with pytest.raises(ValueError):
        validate(timeline(), "bogus", config=cfg)


def test_visuals_ok():
    assert validate(timeline(), "visuals", config=cfg) == []


@pytest.mark.parametrize("vtype", ["stock", "archive"])
def test_visuals_requires_license_for_stock_and_archive(vtype):
    tl = timeline()
    v = tl["chapters"][0]["scenes"][0]["visual"]
    v.update(type=vtype, license="")
    assert any("1-1" in e and "license" in e for e in validate(tl, "visuals", config=cfg))


def test_visuals_rejects_repeated_url():
    tl = timeline()
    tl["chapters"][1]["scenes"][0]["visual"]["url"] = tl["chapters"][0]["scenes"][0]["visual"]["url"]
    assert any("1-1" in e and "2-1" in e for e in validate(tl, "visuals", config=cfg))


def test_visuals_rejects_repeated_path():
    tl = timeline()
    tl["chapters"][1]["scenes"][0]["visual"]["path"] = tl["chapters"][0]["scenes"][0]["visual"]["path"]
    assert any("1-1" in e and "2-1" in e for e in validate(tl, "visuals", config=cfg))


def test_visuals_rejects_portrait_clip():
    tl = timeline()
    tl["chapters"][0]["scenes"][0]["visual"].update(width=1080, height=1920)
    assert any("1-1" in e and "горизонт" in e for e in validate(tl, "visuals", config=cfg))


def _chart(data_source="https://nasa.gov/data"):
    return {"type": "chart", "spec": {"kind": "bar"}, "data_source": data_source}


def test_visuals_chart_needs_data_source_from_sources():
    tl = timeline()
    tl["chapters"][0]["scenes"][0]["visual"] = _chart()
    assert validate(tl, "visuals", config=cfg, sources="см. https://nasa.gov/data") == []
    assert any("data_source" in e for e in validate(tl, "visuals", config=cfg, sources="другое"))
    tl["chapters"][0]["scenes"][0]["visual"] = _chart("")
    assert any("data_source" in e for e in validate(tl, "visuals", config=cfg, sources="другое"))


def test_visuals_map_needs_spec():
    tl = timeline()
    tl["chapters"][0]["scenes"][0]["visual"] = {"type": "map"}
    assert any("spec" in e for e in validate(tl, "visuals", config=cfg))


def _with_audio(sec):
    tl = timeline()
    for s in iter_scenes(tl):
        s["audio"] = {"sec": sec}
    return tl


def test_tts_rejects_clip_shorter_than_scene():
    tl = _with_audio(5.0)
    errs = validate(tl, "tts", durations={"assets/clips/1.mp4": 4.0}, config=cfg)
    assert any("1-1" in e and "4.0" in e for e in errs)


def test_tts_accepts_long_enough_clip():
    assert validate(_with_audio(5.0), "tts", durations={"assets/clips/1.mp4": 5.3}, config=cfg) == []


def test_tts_requires_positive_audio_sec():
    assert any("audio.sec" in e for e in validate(_with_audio(0), "tts", durations={}, config=cfg))


def test_tts_rejects_voice_over_15_sec():
    assert any("1-1" in e and "15" in e for e in validate(_with_audio(15.5), "tts", durations={}, config=cfg))


def test_render_requires_music_license():
    tl = timeline(music=[{"file": "assets/music/a.mp3", "from_chapter": 1}])
    assert any("LICENSES.md" in e for e in validate(tl, "render", licenses={}, config=cfg))


def test_render_music_first_track_must_start_at_chapter_1():
    tl = timeline(music=[{"file": "assets/music/a.mp3", "from_chapter": 2}])
    errs = validate(tl, "render", licenses={"a.mp3": {}}, config=cfg)
    assert any("главы 1" in e for e in errs)


def test_render_music_chapter_must_exist():
    tl = timeline(music=[{"file": "assets/music/a.mp3", "from_chapter": 1},
                         {"file": "assets/music/b.mp3", "from_chapter": 9}])
    errs = validate(tl, "render", licenses={"a.mp3": {}, "b.mp3": {}}, config=cfg)
    assert any("9" in e for e in errs)


def test_render_without_music_is_valid():
    assert validate(timeline(), "render", licenses={}, config=cfg) == []


def _topic(i):
    return {"id": i, "title": "t", "hook": "h", "why": "w", "demand": "d", "gap": "g", "risks": "r",
            "packaging": {"video_title": "Название", "thumbnail": "обложка"},
            "scores": {"demand": 3, "gap": 4, "story": 5, "visuals": 2, "facts": 1}, "sources": ["u1", "u2"]}


def _topics():
    return {"topics": [_topic(i) for i in range(5)],
            "rejected": [{"title": f"r{i}", "reason": "слабый спрос"} for i in range(10)]}


def test_topics_need_five_with_two_sources_each():
    ok = _topics()
    assert validate_topics(ok) == []
    ok["topics"][2]["sources"] = ["u1"]
    assert any("topic 2" in e for e in validate_topics(ok))
    assert any("5" in e for e in validate_topics({**ok, "topics": ok["topics"][:4]}))


def test_topics_need_hook_demand_gap_and_packaging():
    data = _topics()
    t = data["topics"][1]
    t["gap"] = " "
    del t["hook"]
    t["packaging"] = {"video_title": "x" * 71}
    errs = validate_topics(data)
    assert "topic 1: пустое поле 'gap'" in errs and "topic 1: пустое поле 'hook'" in errs
    assert "topic 1: пустое поле 'packaging.thumbnail'" in errs
    assert any("video_title длиннее 70" in e for e in errs)


def test_topic_scores_are_integers_one_to_five():
    data = _topics()
    data["topics"][0]["scores"] = {"demand": 6, "gap": 0, "story": "5", "visuals": True}
    errs = validate_topics(data)
    assert {e.split(":")[1].split()[0] for e in errs} == {"scores.demand", "scores.gap", "scores.story",
                                                           "scores.visuals", "scores.facts"}


def test_topics_need_ten_rejected_with_reason():
    data = _topics()
    data["rejected"] = data["rejected"][:9] + [{"title": "без причины", "reason": ""}]
    assert any(e.startswith("rejected: нужно минимум 10") and "найдено 9" in e for e in validate_topics(data))

def _cli(run, stage):
    return subprocess.run([sys.executable, "-m", "tools.validate", "--run", str(run), "--stage", stage],
                          capture_output=True, text=True, encoding="utf-8")


def test_cli_exit_code_1_on_errors_in_cyrillic_run_dir(tmp_path):
    run = tmp_path / "2026-11-03-тема про космос"
    run.mkdir()
    tl = timeline()
    tl["chapters"][0]["scenes"][0]["voiceover"] = " "
    (run / "timeline.json").write_text(json.dumps(tl, ensure_ascii=False), "utf-8")
    r = _cli(run, "script")
    assert r.returncode == 1 and "voiceover" in r.stdout


def test_cli_ok_exit_0(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    (run / "timeline.json").write_text(json.dumps(timeline(chapters=3, scenes_per_chapter=4), ensure_ascii=False), "utf-8")
    r = _cli(run, "script")
    assert r.returncode == 0 and "OK" in r.stdout


def test_cli_visuals_reads_sources_file(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    tl = timeline()
    tl["chapters"][0]["scenes"][0]["visual"] = _chart()
    (run / "timeline.json").write_text(json.dumps(tl, ensure_ascii=False), "utf-8")
    (run / "sources.md").write_text("https://nasa.gov/data", "utf-8")
    r = _cli(run, "visuals")
    assert "data_source" not in r.stdout


def _final(tmp_path, sec=2, target=2, w=1920, h=1080, audio=True):
    clip = make_clip(tmp_path / "f.mp4", sec, w, h, audio=audio)
    return check_final(clip, cfg, {"target_sec": target})


@needs_ffmpeg
def test_final_ok(tmp_path):
    assert _final(tmp_path) == []


@needs_ffmpeg
def test_final_flags_wrong_resolution(tmp_path):
    assert any("1920x1080" in e for e in _final(tmp_path, w=640, h=360))


@needs_ffmpeg
def test_final_flags_missing_audio(tmp_path):
    assert any("audio" in e for e in _final(tmp_path, audio=False))


@needs_ffmpeg
def test_final_rejects_short_video(tmp_path):
    assert any("длительность" in e for e in _final(tmp_path, target=10))


@needs_ffmpeg
def test_final_rejects_video_over_limit(tmp_path):
    assert any("длительность" in e for e in _final(tmp_path, sec=3, target=2))


@needs_ffmpeg
def test_final_rejects_audio_shorter_than_video(tmp_path):
    video = make_clip(tmp_path / "v.mp4", 2, 1920, 1080)
    out = tmp_path / "o.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), "-f", "lavfi", "-i",
                    "anullsrc=r=44100:cl=stereo:d=1", "-c:v", "copy", "-c:a", "aac", str(out)], check=True)
    assert any("расход" in e for e in check_final(out, cfg, {"target_sec": 2}))


def test_allowed_visuals_follow_the_switch():
    assert allowed_visuals({"graphics": True}) == ("drawing", "map", "chart", "timeline")
    assert allowed_visuals({"graphics": False}) == ("drawing",)


def _format_timeline(vtype="drawing", text="Короткая реплика про налог на репу и сборщика"):
    tl = timeline(chapters=6)
    tl["format"] = "stickman-joke"
    tl["target_sec"] = 60
    for sc in iter_scenes(tl):
        sc["voiceover"] = text
        sc["visual"] = {"type": vtype, "query": "герой", "spec": {"background": "plain"}}
    return tl


def _format_cfg(graphics=True):
    return {**cfg, "formats": {"stickman-joke": {"max_scene_sec": 8, "pause_sec": 0.3, "graphics": graphics}}}


def _type_errors(errs):
    return [e for e in errs if "формат" in e]


def test_format_rejects_long_scene():
    tl = _format_timeline(text=" ".join(["слово"] * 24))
    assert any("больше 8" in e for e in validate(tl, "script", config=_format_cfg()))


def test_format_rejects_stock_scene():
    assert _type_errors(validate(_format_timeline("stock"), "script", config=_format_cfg()))


def test_format_rejects_map_when_graphics_off():
    assert _type_errors(validate(_format_timeline("map"), "script", config=_format_cfg(False)))


def test_format_accepts_map_when_graphics_on():
    assert not _type_errors(validate(_format_timeline("map"), "script", config=_format_cfg(True)))


def test_format_drawing_needs_spec():
    tl = _format_timeline()
    iter_scenes(tl)[0]["visual"].pop("spec")
    assert any("visual.spec" in e for e in validate(tl, "visuals", config=_format_cfg()))


def _format_visuals(monkeypatch, specs):
    monkeypatch.setattr("tools.validate.text_measure", lambda font: lambda s, size: len(s) * size * .5)
    tl = _format_timeline()
    scenes = iter_scenes(tl)
    for sc, spec in zip(scenes, specs):
        sc["visual"]["spec"] = spec
    tl["chapters"][len(specs):] = []
    return validate(tl, "visuals", config=_format_cfg())


def test_same_drawing_twice_is_reported_with_both_scenes(monkeypatch):
    spec = {"background": "plain", "items": []}
    errs = _format_visuals(monkeypatch, [spec, dict(spec)])
    assert any("повтор" in e and "1-1" in e for e in errs)


def test_drawing_error_names_the_scene(monkeypatch):
    errs = _format_visuals(monkeypatch, [{"background": "moon", "items": []}])
    assert any(e.startswith("scene 1-1") and "moon" in e for e in errs)


def test_map_scene_skips_drawing_checks(monkeypatch):
    tl = _format_timeline("map")
    monkeypatch.setattr("tools.validate.text_measure", lambda font: lambda s, size: 0)
    assert not any("неизвестно" in e for e in validate(tl, "visuals", config=_format_cfg()))


def test_long_line_error_reads_sensibly():
    tl = _format_timeline(text=" ".join(["слово"] * 17))
    errs = [e for e in validate(tl, "script", config=_format_cfg()) if "реплика" in e]
    assert errs and "около 8.5 с" in errs[0]


def test_number_allowed_only_with_painting():
    assert "number" not in allowed_visuals({"graphics": True})
    assert allowed_visuals({"graphics": True, "painting": True}) == ("drawing", "number", "map", "chart", "timeline")
    tl = _format_timeline("number")
    painted = {**_format_cfg(), "formats": {"stickman-joke": {"max_scene_sec": 8, "pause_sec": 0.3,
                                                             "graphics": True, "painting": True}}}
    assert not _type_errors(validate(tl, "script", config=painted))
    assert _type_errors(validate(tl, "script", config=_format_cfg()))


def test_number_card_needs_data_source_from_sources():
    tl = _format_timeline("number")
    sc = iter_scenes(tl)[0]
    sc["visual"]["spec"] = {"kind": "single", "value": "5"}
    assert any("data_source" in e for e in validate(tl, "visuals", config=_format_cfg(), sources="https://a.org"))
    sc["visual"]["data_source"] = "https://a.org"
    assert not any("data_source" in e and "scene 1-1" in e
                   for e in validate(tl, "visuals", config=_format_cfg(), sources="https://a.org"))


def _painted(monkeypatch, tmp_path, painting, refs=None, cast_ids=("miner",)):
    import yaml

    monkeypatch.setattr("tools.validate.text_measure", lambda font: lambda s, size: 0)
    root = tmp_path / "channels" / "science" / "cast"
    root.mkdir(parents=True)
    (root / "cast.yaml").write_text(yaml.safe_dump({c: {"role": "hero"} for c in cast_ids}), "utf-8")
    run = tmp_path / "run"
    (run / "assets" / "refs").mkdir(parents=True)
    (run / "assets" / "refs" / "refs.json").write_text(json.dumps(refs or {}), "utf-8")
    tl = _format_timeline()
    tl["chapters"][1:] = []
    iter_scenes(tl)[0]["visual"]["spec"] = {"painting": {"prompt": "шахта", **painting}}
    return validate(tl, "visuals", config=_format_cfg(), run_dir=run, channels_root=tmp_path / "channels")


def test_painting_known_cast_and_ref_ok(monkeypatch, tmp_path):
    refs = {"lamp": {"license": "CC BY 4.0", "url": "u", "attribution": "a", "path": "p"}}
    assert _painted(monkeypatch, tmp_path, {"cast": ["miner"], "refs": ["lamp"]}, refs) == []


def test_painting_unknown_cast_is_error(monkeypatch, tmp_path):
    errs = _painted(monkeypatch, tmp_path, {"cast": ["ghost"]})
    assert any(e.startswith("scene 1-1") and "неизвестный герой ghost" in e for e in errs)


def test_painting_ref_without_license_is_error(monkeypatch, tmp_path):
    errs = _painted(monkeypatch, tmp_path, {"refs": ["lamp"]})
    assert any(e.startswith("scene 1-1") and "lamp" in e for e in errs)


def test_painting_ref_with_cc_by_sa_is_error(monkeypatch, tmp_path):
    refs = {"lamp": {"license": "CC BY-SA 4.0", "url": "u", "attribution": "a", "path": "p"}}
    errs = _painted(monkeypatch, tmp_path, {"refs": ["lamp"]}, refs)
    assert any(e.startswith("scene 1-1") and "lamp" in e and "лиценз" in e for e in errs)
