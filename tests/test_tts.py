import json

import pytest

from tests.conftest import FailingProvider, FakeProvider
from tools.common import load_config, load_timeline, save_timeline
from tools.tts import pick_voice, synthesize_scenes


def test_pick_voice_ru_en_and_unknown():
    cfg = load_config()
    assert pick_voice(cfg, "ru") == cfg["voices"]["ru"] and pick_voice(cfg, "en") == cfg["voices"]["en"]
    with pytest.raises(ValueError):
        pick_voice(cfg, "de")


def test_synthesize_fills_audio_timings_and_srt(run_dir_two_scenes):
    p = FakeProvider()
    synthesize_scenes(run_dir_two_scenes, p, load_config())
    tl = load_timeline(run_dir_two_scenes)
    assert tl["scenes"][0]["audio"]["sec"] == 2.0 and tl["scenes"][1]["start"] == 2.3
    assert tl["scenes"][0]["audio"]["path"] == "assets/voice/scene_1.mp3"
    assert (run_dir_two_scenes / "assets/voice/scene_1.mp3").exists()
    assert p.voices == [load_config()["voices"]["ru"]] * 2
    assert (run_dir_two_scenes / "subtitles.srt").read_text("utf-8").startswith("1\n")
    status = json.loads((run_dir_two_scenes / "status.json").read_text("utf-8"))
    assert status["tts"]["state"] == "done"


def test_rerun_does_not_resynthesize_or_shift_timings(run_dir_two_scenes):
    p = FakeProvider()
    synthesize_scenes(run_dir_two_scenes, p, load_config())
    before = load_timeline(run_dir_two_scenes)
    synthesize_scenes(run_dir_two_scenes, p, load_config())
    assert p.calls == 2 and load_timeline(run_dir_two_scenes) == before


def test_changed_voiceover_resynthesizes_only_that_scene(run_dir_two_scenes):
    p = FakeProvider()
    synthesize_scenes(run_dir_two_scenes, p, load_config())
    tl = load_timeline(run_dir_two_scenes)
    tl["scenes"][1]["voiceover"] = "Совсем другой текст сцены"
    save_timeline(run_dir_two_scenes, tl)
    synthesize_scenes(run_dir_two_scenes, p, load_config())
    assert p.calls == 3
    assert load_timeline(run_dir_two_scenes)["scenes"][1]["audio"]["sec"] == 2.0


def test_missing_audio_file_resynthesizes(run_dir_two_scenes):
    p = FakeProvider()
    synthesize_scenes(run_dir_two_scenes, p, load_config())
    (run_dir_two_scenes / "assets/voice/scene_1.mp3").unlink()
    synthesize_scenes(run_dir_two_scenes, p, load_config())
    assert p.calls == 3


def test_provider_failure_after_three_attempts_sets_failed_and_keeps_timeline(run_dir_two_scenes):
    original = load_timeline(run_dir_two_scenes)
    p = FailingProvider()
    cfg = {**load_config(), "retry_delay_sec": 0}
    with pytest.raises(OSError):
        synthesize_scenes(run_dir_two_scenes, p, cfg)
    assert p.calls == 3
    assert json.loads((run_dir_two_scenes / "status.json").read_text("utf-8"))["tts"]["state"] == "failed"
    assert load_timeline(run_dir_two_scenes) == original


def test_changed_voice_resynthesizes(run_dir_two_scenes):
    p = FakeProvider()
    cfg = load_config()
    synthesize_scenes(run_dir_two_scenes, p, cfg)
    cfg2 = {**cfg, "voices": {**cfg["voices"], "ru": "ru-RU-SvetlanaNeural"}}
    synthesize_scenes(run_dir_two_scenes, p, cfg2)
    assert p.calls == 4 and p.voices[-2:] == ["ru-RU-SvetlanaNeural"] * 2
    synthesize_scenes(run_dir_two_scenes, p, cfg2)
    assert p.calls == 4


@pytest.mark.parametrize("words,probe,expected", [
    ([{"text": "a", "start": 0.0, "end": 1.5}], 3.0, 1.8),   # хвост тишины обрезаем
    ([{"text": "a", "start": 0.0, "end": 1.5}], 1.6, 1.6),   # но не длиннее самого файла
    ([], 2.4, 2.4),                                           # без слов — длительность файла
])
def test_edge_sec_keeps_last_syllable(words, probe, expected):
    from tools.tts import edge_sec
    assert edge_sec(words, probe) == pytest.approx(expected)
