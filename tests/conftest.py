import pytest

from tests.helpers import make_clip as _make_clip, make_tone as _make_tone, needs_ffmpeg  # noqa: F401


@pytest.fixture
def make_clip():
    return _make_clip


@pytest.fixture
def make_tone():
    return _make_tone


import json as _json
from pathlib import Path as _Path

from tests.helpers import FakeProvider  # noqa: F401


class FailingProvider:
    def __init__(self):
        self.calls = 0

    def synthesize(self, text, voice, out_path):
        self.calls += 1
        raise OSError("net")


@pytest.fixture
def run_dir_two_scenes(tmp_path):
    d = tmp_path / "2026-11-05-тема про космос"
    d.mkdir()
    tl = {"channel": "science", "chapters": [
        {"id": 1, "title": "Начало", "scenes": [
            {"id": "1-1", "voiceover": "Первая сцена про космос", "on_screen": "Космос",
             "visual": {"type": "stock", "query": "galaxy"}}]},
        {"id": 2, "title": "Продолжение", "scenes": [
            {"id": "2-1", "voiceover": "Вторая сцена про звёзды и планеты", "on_screen": "Звёзды",
             "visual": {"type": "stock", "query": "stars"}}]},
    ]}
    (d / "timeline.json").write_text(_json.dumps(tl, ensure_ascii=False, indent=2), "utf-8")
    return d
