import json
import subprocess

import pytest

from tests.helpers import make_clip, needs_ffmpeg, prepare_run, small_config
from tools.channels import load_style
from tools.common import iter_scenes, load_config, load_timeline, save_timeline
from tools.probe import clip_duration, media_duration, probe_video
from tools.render import (
    build_chapter_ass, build_chapter_cmd, chapter_fingerprint, concat_file_line, render, render_chapter,
)
from tools.tts import synthesize_scenes
from tests.helpers import FakeProvider

cfg = small_config(load_config())
style = load_style("science")


@pytest.fixture
def run(tmp_path):
    d = tmp_path / "run"
    prepare_run(d, cfg)
    return d


def _chapter(run, n=0):
    return load_timeline(run)["chapters"][n]


def _edit(run, text="Совсем другая реплика про далёкие звёзды"):
    tl = load_timeline(run)
    tl["chapters"][1]["scenes"][0]["voiceover"] = text
    save_timeline(run, tl)
    synthesize_scenes(run, FakeProvider(real_audio=True), cfg)


def test_fingerprint_changes_with_scene_text_or_audio(run):
    before = chapter_fingerprint(_chapter(run, 1), run, cfg, style)
    _edit(run)
    assert chapter_fingerprint(_chapter(run, 1), run, cfg, style) != before


def test_fingerprint_changes_with_on_screen_text(run):
    ch = _chapter(run)
    before = chapter_fingerprint(ch, run, cfg, style)
    ch["scenes"][0]["on_screen"] = "Другое"
    assert chapter_fingerprint(ch, run, cfg, style) != before


def test_fingerprint_same_when_other_chapter_changes(run):
    before = chapter_fingerprint(_chapter(run, 0), run, cfg, style)
    _edit(run)
    tl = load_timeline(run)
    assert chapter_fingerprint(tl["chapters"][0], run, cfg, style) == before


@needs_ffmpeg
def test_chapter_video_and_voice_same_length(run):
    out = render_chapter(_chapter(run), run, cfg, style)
    assert abs(clip_duration(out) - media_duration(out.with_suffix(".wav"))) < 0.05


@needs_ffmpeg
def test_chapter_length_matches_timeline(run):
    ch = _chapter(run)
    assert clip_duration(render_chapter(ch, run, cfg, style)) == pytest.approx(ch["end"] - ch["start"], abs=0.05)


def _mtimes(run):
    return {p.name: p.stat().st_mtime_ns for p in (run / "chapters").glob("*.mp4")}


@needs_ffmpeg
def test_rerender_skips_unchanged_chapter(run):
    render(run, cfg, licenses_path=run / "LICENSES.md")
    before = _mtimes(run)
    render(run, cfg, licenses_path=run / "LICENSES.md")
    assert _mtimes(run) == before


@needs_ffmpeg
def test_edit_chapter_2_rerenders_only_it(run):
    render(run, cfg, licenses_path=run / "LICENSES.md")
    before = _mtimes(run)
    old = clip_duration(run / "final.mp4")
    _edit(run)
    render(run, cfg, licenses_path=run / "LICENSES.md")
    after = _mtimes(run)
    assert [k for k in after if after[k] != before[k]] == ["02.mp4"]
    tl = load_timeline(run)
    assert clip_duration(run / "final.mp4") > old
    assert clip_duration(run / "final.mp4") == pytest.approx(tl["chapters"][-1]["end"], abs=0.1)


@needs_ffmpeg
def test_interrupted_chapter_is_not_reused(run):
    ch = _chapter(run)
    out = render_chapter(ch, run, cfg, style)
    out.with_suffix(".hash").unlink()
    out.write_bytes(b"broken")
    assert probe_video(render_chapter(ch, run, cfg, style))["width"] == 320


@needs_ffmpeg
def test_failed_ffmpeg_keeps_previous_chapter_and_sets_failed(run):
    render(run, cfg, licenses_path=run / "LICENSES.md")
    good = (run / "chapters" / "01.mp4").read_bytes()
    tl = load_timeline(run)
    clip = run / tl["chapters"][0]["scenes"][0]["visual"]["path"]
    clip.write_bytes(b"not a video")
    with pytest.raises(RuntimeError):
        render(run, cfg, licenses_path=run / "LICENSES.md")
    assert (run / "chapters" / "01.mp4").read_bytes() == good
    assert json.loads((run / "status.json").read_text("utf-8"))["render"]["state"] == "failed"


@needs_ffmpeg
def test_path_with_cyrillic_space_comma_apostrophe(tmp_path):
    d = tmp_path / "тема's, про [космос]"
    prepare_run(d, cfg)
    out = render(d, cfg, licenses_path=d / "LICENSES.md")
    assert probe_video(out)["width"] == 320


def test_concat_line_escapes_apostrophe(tmp_path):
    assert concat_file_line(tmp_path / "it's.mp4") == "file '" + str(tmp_path) + "/it'\\''s.mp4'"


@needs_ffmpeg
def test_final_has_all_chapters_and_audio(run):
    out = render(run, cfg, licenses_path=run / "LICENSES.md")
    info = probe_video(out)
    assert info["has_audio"] and info["duration"] == pytest.approx(_chapter(run, 2)["end"], abs=0.1)


def test_missing_license_blocks_render(run):
    tl = load_timeline(run)
    tl["chapters"][0]["scenes"][0]["visual"]["license"] = ""
    save_timeline(run, tl)
    with pytest.raises(RuntimeError, match="license"):
        render(run, cfg, licenses_path=run / "LICENSES.md")


def test_repeated_clip_blocks_render(run):
    tl = load_timeline(run)
    first, second = iter_scenes(tl)[:2]
    second["visual"]["url"] = first["visual"]["url"]
    save_timeline(run, tl)
    with pytest.raises(RuntimeError, match="повтор"):
        render(run, cfg, licenses_path=run / "LICENSES.md")


def test_missing_voice_file_blocks_render(run):
    (run / "assets/voice/scene_1-1.mp3").unlink()
    with pytest.raises(RuntimeError, match="1-1"):
        render(run, cfg, licenses_path=run / "LICENSES.md")


def test_image_scene_has_motion_stock_does_not(run, tmp_path):
    ch = _chapter(run)
    assert "perspective=" not in " ".join(build_chapter_cmd(ch, run, cfg, tmp_path / "s.ass", tmp_path / "o.mp4"))
    ch["scenes"][0]["visual"]["type"] = "archive"
    cmd = build_chapter_cmd(ch, run, cfg, tmp_path / "s.ass", tmp_path / "o.mp4")
    assert "perspective=" in " ".join(cmd) and "-loop" in cmd


@needs_ffmpeg
def test_archive_image_renders(run):
    ch = _chapter(run)
    image = run / "assets" / "a.jpg"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=400x300",
                    "-frames:v", "1", str(image)], check=True)
    ch["scenes"][0]["visual"].update(type="archive", path="assets/a.jpg")
    assert probe_video(render_chapter(ch, run, cfg, style))["height"] == 180


@needs_ffmpeg
def test_jpeg_scene_keeps_chapter_in_tv_range(run):
    """JPEG в полном диапазоне не должен менять диапазон главы: склейка копирует видео как есть."""
    ch = _chapter(run)
    image = run / "assets" / "a.jpg"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:size=400x300",
                    "-frames:v", "1", "-pix_fmt", "yuvj420p", str(image)], check=True)
    for sc in ch["scenes"]:
        sc["visual"].update(type="archive", path="assets/a.jpg")
    out = render_chapter(ch, run, cfg, style)
    fields = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries",
                             "stream=pix_fmt,color_range", "-of", "csv=p=0", str(out)],
                            check=True, capture_output=True, text=True).stdout.strip()
    assert fields == "yuv420p,unknown", "как у обычных глав: в H.264 это ограниченный диапазон"
    stats = subprocess.run(["ffmpeg", "-v", "error", "-sseof", "-0.2", "-i", str(out), "-frames:v", "1", "-vf",
                            "signalstats,metadata=print:key=lavfi.signalstats.YMIN:file=-", "-f", "null", "-"],
                           check=True, capture_output=True, text=True).stdout
    assert 14 <= float(stats.split("YMIN=")[1].split()[0]) <= 18, "чёрный переведён в диапазон, а не только помечен"


def test_on_screen_uses_channel_font_and_sec(run):
    ch = _chapter(run)
    ass = build_chapter_ass(ch, cfg, style)
    assert "Exo 2 ExtraBold" in ass and "Факт 1" in ass
    assert "Dialogue: 0,0:00:01.00,0:00:05.00" in ass or "Dialogue: 0,0:00:01.00,0:00:0" in ass


def test_on_screen_does_not_outlast_scene(run):
    ch = _chapter(run)
    start = ch["scenes"][0]["start"] - ch["start"]
    end = ch["scenes"][0]["end"] - ch["start"]
    ass = build_chapter_ass(ch, cfg, style)
    assert f"0:00:{end:05.2f}" in ass and start == 1


def test_no_caption_over_frames_with_own_text(run):
    ch = _chapter(run)
    sc = ch["scenes"][0]
    sc["visual"] = {**sc["visual"], "type": "number", "spec": {"kind": "single", "label": "L", "value": "1"}}
    assert "Факт 1" not in build_chapter_ass(ch, cfg, style)
    sc["visual"] = {**sc["visual"], "type": "drawing",
                    "spec": {"painting": {"prompt": "p"}, "items": [{"kind": "board", "title": "Т"}]}}
    assert "Факт 1" not in build_chapter_ass(ch, cfg, style)
    sc["visual"]["spec"] = {"painting": {"prompt": "p"}}
    assert "Факт 1" in build_chapter_ass(ch, cfg, style), "рисунок без плашки надпись сохраняет"


def test_empty_on_screen_has_no_event(run):
    ch = _chapter(run)
    ch["scenes"][0]["on_screen"] = " "
    assert "Dialogue" not in build_chapter_ass(ch, cfg, style).replace("Format: Layer", "")


def _stream_seconds(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,duration", "-of", "json",
                          str(path)], capture_output=True, text=True, check=True).stdout
    return {s["codec_type"]: float(s["duration"]) for s in json.loads(out)["streams"]}


@needs_ffmpeg
def test_final_av_difference_under_01_sec(run):
    secs = _stream_seconds(render(run, cfg, licenses_path=run / "LICENSES.md"))
    assert abs(secs["video"] - secs["audio"]) < 0.1


@needs_ffmpeg
def test_final_mixes_licensed_music(run, tmp_path):
    from tests.helpers import make_tone
    track = make_tone(tmp_path / "track.mp3", 3)
    tl = load_timeline(run)
    tl["music"] = [{"file": str(track), "from_chapter": 1}]
    save_timeline(run, tl)
    out = render(run, cfg, licenses_path=run / "LICENSES.md")
    assert (run / "chapters" / "mix.wav").exists() and probe_video(out)["has_audio"]


def _drawing_chapter(run, spec=None):
    chapter = _chapter(run)
    chapter["scenes"][0]["visual"] = {"type": "drawing", "path": "assets/graphics/d.png", "spec": spec or {"a": 1}}
    return chapter


def test_drawing_is_shown_as_still_with_camera_move(run):
    cmd = build_chapter_cmd(_drawing_chapter(run), run, cfg, run / "a.ass", run / "o.mp4")
    joined = " ".join(cmd)
    assert "-loop" in cmd and "perspective=" in joined and "zoompan" not in joined


def test_fingerprint_changes_with_drawing_spec(run):
    style = load_style("science")
    assert (chapter_fingerprint(_drawing_chapter(run, {"a": 1}), run, cfg, style)
            != chapter_fingerprint(_drawing_chapter(run, {"a": 2}), run, cfg, style))


def test_fingerprint_notices_same_size_redraw(run):
    style = load_style("science")
    chapter = _drawing_chapter(run)
    frame = run / "assets" / "graphics" / "d.png"
    frame.write_bytes(b"aaaa")
    before = chapter_fingerprint(chapter, run, cfg, style)
    frame.write_bytes(b"bbbb")
    assert chapter_fingerprint(chapter, run, cfg, style) != before
