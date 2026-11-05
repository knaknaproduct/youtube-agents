import pytest

from tests.helpers import make_clip, make_tone, needs_ffmpeg
from tools.probe import clip_duration, media_duration, probe_video


@needs_ffmpeg
def test_probe_video_reports_fields(tmp_path):
    p = make_clip(tmp_path / "a.mp4", 2, 640, 360, audio=True)
    info = probe_video(p)
    assert (info["width"], info["height"]) == (640, 360)
    assert abs(info["fps"] - 30) < 0.01
    assert 1.8 < info["duration"] < 2.3
    assert info["has_audio"] is True


@needs_ffmpeg
def test_probe_video_no_audio_and_clip_duration(tmp_path):
    p = make_clip(tmp_path / "дом с пробелом.mp4", 2, 320, 240)
    assert probe_video(p)["has_audio"] is False
    assert 1.8 < clip_duration(p) < 2.3


@needs_ffmpeg
def test_probe_missing_file_raises(tmp_path):
    with pytest.raises(Exception):
        probe_video(tmp_path / "nope.mp4")


@needs_ffmpeg
def test_media_duration_reads_audio_only_file(tmp_path):
    p = make_tone(tmp_path / "голос сцены.mp3", 2)
    assert 1.8 < media_duration(p) < 2.3
    with pytest.raises(RuntimeError):
        clip_duration(p)  # клип обязан содержать видео
