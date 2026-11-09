import pytest

from tests.conftest import FakeProvider
from tools import produce
from tools.common import load_config


class NoAudioReceived(Exception):
    pass


class FlakyProvider(FakeProvider):
    """Первые `fails` вызовов edge-tts молчит, потом отвечает."""

    def __init__(self, fails):
        super().__init__()
        self.fails = fails

    def synthesize(self, text, voice, out_path):
        if self.fails:
            self.fails -= 1
            raise NoAudioReceived("No audio was received. Please verify that your parameters are correct.")
        return super().synthesize(text, voice, out_path)


def test_flaky_tts_retries_after_pause(run_dir_two_scenes):
    waits = []
    produce.tts_rounds(run_dir_two_scenes, FlakyProvider(fails=3), load_config(), wait_sec=60, sleep=waits.append)
    assert waits == [60]  # три отказа съел внутренний retry первого круга, второй круг прошёл


def test_other_tts_errors_stop_at_once(run_dir_two_scenes):
    class Broken(FakeProvider):
        def synthesize(self, text, voice, out_path):
            raise ValueError("неизвестный голос")

    waits = []
    with pytest.raises(ValueError):
        produce.tts_rounds(run_dir_two_scenes, Broken(), load_config(), sleep=waits.append)
    assert waits == []


def test_tts_gives_up_after_last_round(run_dir_two_scenes):
    waits = []
    with pytest.raises(NoAudioReceived):
        produce.tts_rounds(run_dir_two_scenes, FlakyProvider(fails=99), load_config(), rounds=2,
                           wait_sec=1, sleep=waits.append)
    assert waits == [1]


def test_produce_stops_on_failed_step(run_dir_two_scenes, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(produce.validate, "main", lambda argv: calls.append(argv) or 1)
    monkeypatch.setattr(produce.render, "main", lambda argv: calls.append(argv) or 0)
    assert produce.produce(run_dir_two_scenes, provider=FakeProvider(), sleep=lambda s: None) == 1
    assert len(calls) == 1 and "tts" in calls[0]
    assert "проверка озвучки" in capsys.readouterr().err


def test_produce_runs_all_steps_with_cover(run_dir_two_scenes, monkeypatch):
    calls = []
    for mod in (produce.validate, produce.render, produce.cover):
        monkeypatch.setattr(mod, "main", lambda argv, m=mod: calls.append((m.__name__, argv)) or 0)
    assert produce.produce(run_dir_two_scenes, "Флот за газировку?", provider=FakeProvider()) == 0
    assert [name for name, _ in calls] == ["tools.validate", "tools.render", "tools.validate", "tools.cover"]
    assert "--final" in calls[2][1] and "Флот за газировку?" in calls[3][1]
