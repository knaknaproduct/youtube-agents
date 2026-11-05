from pathlib import Path

import pytest
from PIL import Image

import tools.graphics as graphics
from tests.helpers import FakeProvider, needs_ffmpeg, prepare_run, small_config
from tools.common import effective_config, load_config, load_timeline, save_timeline
from tools.graphics import render_run
from tools.metadata import write_metadata_inputs
from tools.render import render
from tools.tts import synthesize_scenes
from tools.validate import check_final

cfg = small_config(load_config())


@needs_ffmpeg
def test_full_local_pipeline_three_chapters(tmp_path):
    run = tmp_path / "science" / "2026-11-05-тема про космос"
    licenses = prepare_run(run, cfg)
    tl = load_timeline(run)
    for ch in tl["chapters"]:
        ch["scenes"][0]["voiceover"] = " ".join(["слово"] * 24)
    save_timeline(run, tl)
    synthesize_scenes(run, FakeProvider(real_audio=True), cfg)
    tl = load_timeline(run)
    tl["target_sec"] = round(tl["chapters"][-1]["end"])
    save_timeline(run, tl)
    out = render(run, cfg, licenses_path=licenses)
    assert check_final(out, cfg, tl) == []
    write_metadata_inputs(run, licenses)
    lines = (run / "youtube" / "chapters.txt").read_text("utf-8").splitlines()
    assert len(lines) == 3 and lines[0] == "0:00 Глава 1"


@needs_ffmpeg
def test_stickman_format_with_drawing_and_map(tmp_path, monkeypatch):
    monkeypatch.setattr(graphics, "GEO_FILE", Path("fixtures/geo_sample.geojson"))
    monkeypatch.setattr(graphics, "render_drawing", lambda spec, font, out: Image.new("RGB", (320, 180), "green").save(out))
    fmt = {**cfg, "render": {**cfg["render"], "graphic_sec": 1}}
    run = tmp_path / "history" / "2026-11-05-стикмен"
    licenses = prepare_run(run, fmt)
    tl = load_timeline(run)
    tl["format"] = "stickman-joke"
    specs = [{"background": "plain", "items": [{"kind": "hero", "x": 500, "y": 900, "mood": mood}]}
             for mood in ("shock", "happy")]
    visuals = [{"type": "drawing", "spec": specs[0]}, {"type": "map", "spec": {"title": "Карта", "highlight": ["Italy"]}},
               {"type": "drawing", "spec": specs[1]}]
    for ch, visual in zip(tl["chapters"], visuals):
        ch["scenes"][0]["visual"] = visual
        ch["scenes"][0]["voiceover"] = " ".join(["слово"] * 12)
    save_timeline(run, tl)
    render_run(run, fmt)
    synthesize_scenes(run, FakeProvider(real_audio=True), fmt)
    tl = load_timeline(run)
    tl["target_sec"] = round(tl["chapters"][-1]["end"])
    save_timeline(run, tl)
    out = render(run, fmt, licenses_path=licenses)
    assert check_final(out, effective_config(fmt, tl), tl) == []
    assert (run / "assets" / "graphics" / "drawing_1-1.png").exists()
