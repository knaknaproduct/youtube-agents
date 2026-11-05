import json

import pytest

from tests.helpers import make_clip, needs_ffmpeg
from tools.common import load_config
from tools.cover import build_cover_ass, make_cover
from tools.probe import probe_video

cfg = load_config()


def _run(tmp_path, on_screen="5 фактов о Сингапуре"):
    (tmp_path / "assets").mkdir()
    make_clip(tmp_path / "assets" / "a.mp4", 2, w=640, h=360)
    scene = {"id": 1, "on_screen": on_screen, "clip": {"path": "assets/a.mp4"}}
    (tmp_path / "timeline.json").write_text(json.dumps({"lang": "ru", "scenes": [scene]}), "utf-8")
    return tmp_path


def test_cover_ass_highlights_last_word_and_escapes():
    text = build_cover_ass("Город {и} остров", cfg)
    assert "Город \\{и\\} {\\c&H00D4FF&}остров" in text
    assert ",Cover,,0,0,0,," in text


@needs_ffmpeg
def test_make_cover_uses_first_scene_title_and_frame_size(tmp_path):
    out = make_cover(_run(tmp_path), cfg)
    info = probe_video(out)
    assert out.name == "cover.jpg" and (info["width"], info["height"]) == (1080, 1920)


@needs_ffmpeg
def test_make_cover_needs_a_title(tmp_path):
    with pytest.raises(RuntimeError, match="заголовка"):
        make_cover(_run(tmp_path, on_screen=""), cfg)
