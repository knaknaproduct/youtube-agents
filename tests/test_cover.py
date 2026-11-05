import json
import subprocess

import pytest

from tests.helpers import make_clip, needs_ffmpeg
from tools.channels import load_style
from tools.common import load_config
from tools.cover import build_cover_ass, make_cover
from tools.probe import probe_video

cfg = load_config()
style = load_style("science")


def _run(tmp_path, visual=None):
    (tmp_path / "assets").mkdir()
    make_clip(tmp_path / "assets" / "a.mp4", 2, w=640, h=360)
    scenes = [{"id": "1-1", "visual": {"type": "chart", "path": "assets/none.mp4"}},
              {"id": "1-2", "visual": visual or {"type": "stock", "path": "assets/a.mp4"}}]
    tl = {"channel": "science", "chapters": [{"id": 1, "title": "Глава", "scenes": scenes}]}
    (tmp_path / "timeline.json").write_text(json.dumps(tl), "utf-8")
    return tmp_path


def test_cover_ass_uses_channel_font_accent_and_escapes():
    text = build_cover_ass("Город {и} остров", cfg, style)
    assert "Город \\{и\\} {\\c&HF7C34F&}остров" in text
    assert "Exo 2 ExtraBold" in text and "PlayResX: 1280" in text


@needs_ffmpeg
def test_cover_size_1280x720(tmp_path):
    out = make_cover(_run(tmp_path), cfg, "Почему небо синее")
    info = probe_video(out)
    assert out.name == "cover.jpg" and (info["width"], info["height"]) == (1280, 720)


@needs_ffmpeg
def test_cover_works_with_archive_image(tmp_path):
    image = tmp_path / "a.jpg"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=800x500",
                    "-frames:v", "1", str(image)], check=True)
    out = make_cover(_run(tmp_path, {"type": "archive", "path": str(image)}), cfg, "Заголовок")
    assert probe_video(out)["width"] == 1280


def test_cover_requires_title(tmp_path):
    with pytest.raises(RuntimeError, match="заголовка"):
        make_cover(_run(tmp_path), cfg, " ")


def test_cover_unknown_scene(tmp_path):
    with pytest.raises(RuntimeError, match="9-9"):
        make_cover(_run(tmp_path), cfg, "Заголовок", scene_id="9-9")


@needs_ffmpeg
def test_cover_works_with_drawing_when_no_stock(tmp_path):
    image = tmp_path / "d.png"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=800x500",
                    "-frames:v", "1", str(image)], check=True)
    out = make_cover(_run(tmp_path, {"type": "drawing", "path": str(image), "spec": {}}), cfg, "Заголовок")
    assert probe_video(out)["width"] == 1280
