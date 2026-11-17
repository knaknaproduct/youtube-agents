import subprocess

import pytest

from tests.helpers import make_tone, needs_ffmpeg
from tools.audio_mix import mix_audio, music_plan
from tools.common import load_config
from tools.probe import loudness, media_duration

cfg = load_config()
TL = {"music": [{"file": "a.mp3", "from_chapter": 1}, {"file": "b.mp3", "from_chapter": 3}],
      "chapters": [{"id": 1, "start": 0}, {"id": 2, "start": 40}, {"id": 3, "start": 70}]}


def _silence(path, sec):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"anullsrc=r=48000:cl=stereo:d={sec}",
                    str(path)], check=True)
    return path


def test_music_plan_splits_by_chapter_starts():
    plan = music_plan(TL, 100, 0)
    assert plan == [{"file": "a.mp3", "start": 0, "end": 70}, {"file": "b.mp3", "start": 70, "end": 100}]


def test_music_plan_overlaps_by_crossfade():
    assert music_plan(TL, 100, 3)[0]["end"] == 73


def test_music_plan_last_track_stays_within_video():
    assert music_plan(TL, 71, 3)[0]["end"] == 71


def test_music_plan_empty_without_music():
    assert music_plan({"music": []}, 100, 3) == []


@needs_ffmpeg
def test_mix_without_music_has_voice_at_minus_14(tmp_path):
    voice = make_tone(tmp_path / "v.wav", 5)
    out = mix_audio(voice, {"music": []}, 5, cfg, tmp_path / "o.wav")
    assert loudness([out]) == pytest.approx(-14, abs=1)


@needs_ffmpeg
def test_music_below_voice_by_config(tmp_path):
    track = make_tone(tmp_path / "t.mp3", 8)
    tl = {"music": [{"file": str(track), "from_chapter": 1}], "chapters": [{"id": 1, "start": 0}]}
    out = mix_audio(_silence(tmp_path / "v.wav", 8), tl, 8, cfg, tmp_path / "o.wav")
    r = cfg["render"]
    expected = float(r["target_lufs"]) - float(r["music_below_voice_db"])
    assert loudness([out]) == pytest.approx(expected, abs=1.5)


@needs_ffmpeg
def test_short_track_loops_to_its_end(tmp_path):
    track = make_tone(tmp_path / "t.mp3", 2)
    tl = {"music": [{"file": str(track), "from_chapter": 1}], "chapters": [{"id": 1, "start": 0}]}
    out = mix_audio(_silence(tmp_path / "v.wav", 9), tl, 9, cfg, tmp_path / "o.wav")
    cut = tmp_path / "cut.wav"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", "5", "-t", "1", "-i", str(out), str(cut)], check=True)
    assert loudness([cut]) is not None and media_duration(out) == pytest.approx(9, abs=0.1)


@needs_ffmpeg
def test_second_track_starts_at_its_chapter(tmp_path):
    track = make_tone(tmp_path / "t.mp3", 20)
    tl = {"music": [{"file": str(track), "from_chapter": 1}, {"file": str(track), "from_chapter": 2}],
          "chapters": [{"id": 1, "start": 0}, {"id": 2, "start": 4}]}
    out = mix_audio(_silence(tmp_path / "v.wav", 9), tl, 9, cfg, tmp_path / "o.wav")
    assert media_duration(out) == pytest.approx(9, abs=0.1)
