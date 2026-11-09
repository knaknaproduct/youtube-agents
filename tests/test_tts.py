import asyncio
import json
import sys
import types

import pytest

from tests.conftest import FailingProvider, FakeProvider
from tools.common import iter_scenes, load_config, load_timeline, save_timeline
from tools.tts import EdgeTTSProvider, pick_voice, synthesize_scenes


def _scenes(run):
    return iter_scenes(load_timeline(run))


def test_pick_voice_uses_dmitry():
    assert pick_voice(load_config()) == "ru-RU-DmitryNeural"
    assert pick_voice(load_config(), "science") == "ru-RU-DmitryNeural"


def test_channel_can_have_its_own_voice():
    cfg = {"voices": {"ru": "ru-RU-DmitryNeural", "business": "it-IT-GiuseppeMultilingualNeural"}}
    assert pick_voice(cfg, "business") == "it-IT-GiuseppeMultilingualNeural"
    assert pick_voice(cfg, "history") == "ru-RU-DmitryNeural"


def test_synthesize_fills_audio_timings_and_srt(run_dir_two_scenes):
    p = FakeProvider()
    synthesize_scenes(run_dir_two_scenes, p, load_config())
    tl = load_timeline(run_dir_two_scenes)
    first, second = iter_scenes(tl)
    assert first["audio"]["sec"] == 2.0 and first["start"] == 3
    assert second["start"] == tl["chapters"][1]["start"] + 3
    assert first["audio"]["path"] == "assets/voice/scene_1-1.mp3"
    assert (run_dir_two_scenes / "assets/voice/scene_1-1.mp3").exists()
    assert p.voices == [load_config()["voices"]["ru"]] * 2
    assert (run_dir_two_scenes / "subtitles.srt").read_text("utf-8").startswith("1\n00:00:03")
    status = json.loads((run_dir_two_scenes / "status.json").read_text("utf-8"))
    assert status["tts"]["state"] == "done"


def test_rerun_does_not_resynthesize_or_shift_timings(run_dir_two_scenes):
    p = FakeProvider()
    synthesize_scenes(run_dir_two_scenes, p, load_config())
    before = load_timeline(run_dir_two_scenes)
    synthesize_scenes(run_dir_two_scenes, p, load_config())
    assert p.calls == 2 and load_timeline(run_dir_two_scenes) == before


def test_edit_one_scene_resynthesizes_only_it(run_dir_two_scenes):
    p = FakeProvider()
    synthesize_scenes(run_dir_two_scenes, p, load_config())
    tl = load_timeline(run_dir_two_scenes)
    iter_scenes(tl)[1]["voiceover"] = "Совсем другой текст сцены"
    save_timeline(run_dir_two_scenes, tl)
    synthesize_scenes(run_dir_two_scenes, p, load_config())
    assert p.calls == 3
    assert _scenes(run_dir_two_scenes)[1]["audio"]["sec"] == 2.0


def test_missing_audio_file_resynthesizes(run_dir_two_scenes):
    p = FakeProvider()
    synthesize_scenes(run_dir_two_scenes, p, load_config())
    (run_dir_two_scenes / "assets/voice/scene_1-1.mp3").unlink()
    synthesize_scenes(run_dir_two_scenes, p, load_config())
    assert p.calls == 3


def test_tts_failure_writes_failed_status(run_dir_two_scenes):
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


class FailsOnSecondScene(FakeProvider):
    def synthesize(self, text, voice, out_path):
        if "Вторая" in text:
            raise OSError("net")
        return super().synthesize(text, voice, out_path)


def test_failure_midway_keeps_finished_scenes(run_dir_two_scenes):
    cfg = {**load_config(), "retry_delay_sec": 0}
    with pytest.raises(OSError):
        synthesize_scenes(run_dir_two_scenes, FailsOnSecondScene(), cfg)
    p = FakeProvider()
    synthesize_scenes(run_dir_two_scenes, p, cfg)
    assert p.calls == 1


@pytest.mark.parametrize("words,probe,expected", [
    ([{"text": "a", "start": 0.0, "end": 1.5}], 3.0, 1.8),   # хвост тишины обрезаем
    ([{"text": "a", "start": 0.0, "end": 1.5}], 1.6, 1.6),   # но не длиннее самого файла
    ([], 2.4, 2.4),                                           # без слов — длительность файла
])
def test_edge_sec_keeps_last_syllable(words, probe, expected):
    from tools.tts import edge_sec
    assert edge_sec(words, probe) == pytest.approx(expected)


class _FakeCommunicate:
    """Как edge-tts: stream_sync теряет ошибку потока, поэтому использовать его нельзя."""
    behaviour = "fail"

    def __init__(self, text, voice, boundary=None):
        pass

    async def stream(self):
        if self.behaviour == "fail":
            raise ConnectionError("обрыв связи")
        await asyncio.sleep(3600)
        yield {"type": "audio", "data": b""}

    def stream_sync(self):
        return iter(())


def _fake_edge(monkeypatch, behaviour):
    fake = types.ModuleType("edge_tts")
    fake.Communicate = type("Communicate", (_FakeCommunicate,), {"behaviour": behaviour})
    monkeypatch.setitem(sys.modules, "edge_tts", fake)


def test_edge_provider_raises_network_error_so_retry_can_work(tmp_path, monkeypatch):
    _fake_edge(monkeypatch, "fail")
    with pytest.raises(ConnectionError):
        EdgeTTSProvider().synthesize("текст", "голос", tmp_path / "a.mp3")


def test_edge_provider_gives_up_on_silent_server(tmp_path, monkeypatch):
    _fake_edge(monkeypatch, "hang")
    with pytest.raises(asyncio.TimeoutError):
        EdgeTTSProvider(timeout_sec=0.05).synthesize("текст", "голос", tmp_path / "a.mp3")
