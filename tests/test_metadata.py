import pytest

from tests.helpers import FakeProvider, make_tone, needs_ffmpeg, prepare_run, small_config
from tools.common import load_config, load_timeline, save_timeline
from tools.metadata import chapter_marks, check_marks, format_mark, write_metadata_inputs
from tools.render import render
from tools.tts import synthesize_scenes

cfg = small_config(load_config())


@pytest.fixture
def run(tmp_path):
    d = tmp_path / "run"
    licenses = prepare_run(d, cfg)
    render(d, cfg, licenses_path=licenses)
    return d


def test_first_mark_is_zero():
    assert format_mark(0) == "0:00"


def test_format_minutes():
    assert format_mark(725.9) == "12:05"


def test_format_over_hour():
    assert format_mark(3723) == "1:02:03"


def test_check_ok():
    assert check_marks([(0, "a"), (20, "b"), (40, "c")], 60) == []


def test_check_needs_three_marks():
    assert any("3" in e for e in check_marks([(0, "a"), (20, "b")], 40))


def test_check_rejects_chapter_under_10_sec():
    errs = check_marks([(0, "a"), (9, "b"), (30, "c")], 50)
    assert any("«a»" in e for e in errs)


def test_check_rejects_short_last_chapter():
    assert any("«c»" in e for e in check_marks([(0, "a"), (20, "b"), (40, "c")], 45))


def test_check_first_mark_must_be_zero():
    assert any("0:00" in e for e in check_marks([(1, "a"), (20, "b"), (40, "c")], 60))


@needs_ffmpeg
def test_marks_use_real_chapter_files(run):
    tl = load_timeline(run)
    marks = chapter_marks(run)
    assert [m[1] for m in marks] == ["Глава 1", "Глава 2", "Глава 3"]
    assert marks[0][0] == 0
    assert marks[2][0] == pytest.approx(tl["chapters"][2]["start"], abs=0.05)


@needs_ffmpeg
def test_marks_update_after_chapter_edit(run):
    before = chapter_marks(run)[2][0]
    tl = load_timeline(run)
    tl["chapters"][1]["scenes"][0]["voiceover"] = "Намного более длинная реплика про далёкие яркие звёзды галактики"
    save_timeline(run, tl)
    synthesize_scenes(run, FakeProvider(real_audio=True), cfg)
    render(run, cfg, licenses_path=run / "LICENSES.md")
    assert chapter_marks(run)[2][0] > before


@needs_ffmpeg
def test_write_inputs_blocks_too_short_chapters(run):
    with pytest.raises(RuntimeError, match="10"):
        write_metadata_inputs(run, run / "LICENSES.md")


@needs_ffmpeg
def test_write_inputs_creates_files(tmp_path):
    run = tmp_path / "run"
    licenses = prepare_run(run, cfg)
    tl = load_timeline(run)
    for ch in tl["chapters"]:
        ch["scenes"][0]["voiceover"] = " ".join(["слово"] * 24)
    tl["music"] = [{"file": str(make_tone(tmp_path / "track.mp3", 3)), "from_chapter": 1}]
    save_timeline(run, tl)
    synthesize_scenes(run, FakeProvider(real_audio=True), cfg)
    render(run, cfg, licenses_path=licenses)
    write_metadata_inputs(run, licenses)
    assert (run / "youtube" / "chapters.txt").read_text("utf-8").startswith("0:00 Глава 1\n")
    assert (run / "attribution.txt").exists()
