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


# ---------- голоса из «Голоса для ИИ» ----------

from tools.tts import VoiceRouter, VoicesToolProvider, VoiceSetupError, set_voice  # noqa: E402


class _Spy:
    def __init__(self):
        self.calls = []

    def synthesize(self, text, voice, out_path):
        self.calls.append(voice)
        return types.SimpleNamespace(sec=1.0, words=[])


def _fake_tool(tmp_path, body):
    """Папка как «Голоса для ИИ»: .venv/bin/python и tts.py, который печатает body."""
    tool = tmp_path / "voices_tool"
    (tool / ".venv/bin").mkdir(parents=True)
    (tool / ".venv/bin/python").symlink_to(sys.executable)
    (tool / "tts.py").write_text(body, "utf-8")
    return tool


def test_router_plain_and_edge_prefix_go_to_edge(tmp_path):
    spy = _Spy()
    r = VoiceRouter({"voices_tool": str(tmp_path)}, edge=spy)
    r.synthesize("т", "ru-RU-DmitryNeural", tmp_path / "a.mp3")
    r.synthesize("т", "edge:ru-RU-SvetlanaNeural", tmp_path / "b.mp3")
    assert spy.calls == ["ru-RU-DmitryNeural", "ru-RU-SvetlanaNeural"]


def test_router_unknown_engine_is_setup_error(tmp_path):
    with pytest.raises(VoiceSetupError):
        VoiceRouter({}, edge=_Spy()).synthesize("т", "ttsmaker:70001", tmp_path / "a.mp3")


def test_tool_provider_passes_args_and_reads_json(tmp_path):
    tool = _fake_tool(tmp_path, (
        "import json, sys\n"
        "a = sys.argv[1:]\n"
        "out = a[a.index('--out') + 1]\n"
        "open(out, 'wb').write(b'x')\n"
        "print('лог загрузки')\n"
        "print(json.dumps({'sec': 1.5, 'words': [{'text': a[0] + ':' + a[a.index('--voice') + 1],"
        " 'start': 0, 'end': 1}]}))\n"))
    res = VoiceRouter({"voices_tool": str(tool)}).synthesize("текст", "piper:ru_RU-denis-medium",
                                                             tmp_path / "v/a.mp3")
    assert res.sec == 1.5 and res.words[0]["text"] == "piper:ru_RU-denis-medium"
    assert (tmp_path / "v/a.mp3").exists()
    res = VoiceRouter({"voices_tool": str(tool)}).synthesize("текст", "voicestudio:Мой голос",
                                                             tmp_path / "v/b.mp3")
    assert res.words[0]["text"] == "voicestudio:Мой голос"


@pytest.mark.parametrize("code,error", [(2, VoiceSetupError), (1, RuntimeError)])
def test_tool_provider_errors(tmp_path, code, error):
    tool = _fake_tool(tmp_path, f"import sys\nprint('нет ключа', file=sys.stderr)\nsys.exit({code})\n")
    with pytest.raises(error, match="нет ключа"):
        VoicesToolProvider("elevenlabs", tool).synthesize("т", "v", tmp_path / "a.mp3")


def test_missing_tool_is_setup_error(tmp_path):
    with pytest.raises(VoiceSetupError):
        VoicesToolProvider("piper", tmp_path / "нет").synthesize("т", "v", tmp_path / "a.mp3")


def test_run_voice_overrides_channel_and_is_remembered(run_dir_two_scenes):
    set_voice(run_dir_two_scenes, "silero:aidar")
    p = FakeProvider()
    synthesize_scenes(run_dir_two_scenes, p, load_config())
    assert p.voices == ["silero:aidar"] * 2
    synthesize_scenes(run_dir_two_scenes, p, load_config())
    assert p.calls == 2


class _SetupFails(FakeProvider):
    def synthesize(self, text, voice, out_path):
        self.calls += 1
        raise VoiceSetupError("нет ключа")


def test_setup_error_is_not_retried(run_dir_two_scenes):
    p = _SetupFails()
    with pytest.raises(VoiceSetupError):
        synthesize_scenes(run_dir_two_scenes, p, {**load_config(), "retry_delay_sec": 0})
    assert p.calls == 1


# --- словарь ударений ---

from tools.tts import apply_pronunciation, load_pronunciation  # noqa: E402


class _TextProvider(FakeProvider):
    def __init__(self):
        super().__init__()
        self.texts = []

    def synthesize(self, text, voice, out_path):
        self.texts.append(text)
        return super().synthesize(text, voice, out_path)


def test_pronunciation_file_accepts_caps_and_acute(tmp_path):
    f = tmp_path / "p.yaml"
    f.write_text("договор: договОр\nзвонит: звони́т\nОтрасль: Отрасль\n", "utf-8")
    assert load_pronunciation(f) == {"договор": "догово́р", "звонит": "звони́т", "отрасль": "о́трасль"}
    assert load_pronunciation(tmp_path / "нет.yaml") == {}


def test_apply_pronunciation_whole_words_keeps_capital():
    rules = {"договор": "догово́р", "звонит": "звони́т"}
    text = "Договор готов, банк звонит. Договорённость и созвонится не трогаем."
    assert apply_pronunciation(text, rules) == (
        "Догово́р готов, банк звони́т. Договорённость и созвонится не трогаем.")
    assert apply_pronunciation("уже звони́т", rules) == "уже звони́т"


def test_stress_goes_to_engine_not_to_subtitles(run_dir_two_scenes, monkeypatch):
    monkeypatch.setattr("tools.tts.load_pronunciation", lambda: {"космос": "ко́смос"})
    p = _TextProvider()
    synthesize_scenes(run_dir_two_scenes, p, load_config())
    assert p.texts[0] == "Первая сцена про ко́смос"
    first = _scenes(run_dir_two_scenes)[0]
    assert first["voiceover"] == "Первая сцена про космос"
    assert "́" not in json.dumps(first["audio"]["words"], ensure_ascii=False)
    assert "́" not in (run_dir_two_scenes / "subtitles.srt").read_text("utf-8")


def test_dictionary_change_revoices_only_affected_scenes(run_dir_two_scenes, monkeypatch):
    p = _TextProvider()
    monkeypatch.setattr("tools.tts.load_pronunciation", lambda: {})
    synthesize_scenes(run_dir_two_scenes, p, load_config())
    monkeypatch.setattr("tools.tts.load_pronunciation", lambda: {"звёзды": "звёзды́"})
    synthesize_scenes(run_dir_two_scenes, p, load_config())
    assert p.calls == 3 and p.texts[-1].startswith("Вторая")
