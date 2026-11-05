import pytest

from tests.helpers import FakeProvider, needs_ffmpeg, prepare_run, small_config
from tools.common import load_config, load_timeline, save_timeline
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
