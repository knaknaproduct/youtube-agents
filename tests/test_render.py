import json
from pathlib import Path

import pytest

from tests.helpers import make_clip, make_tone, needs_ffmpeg
from tools.common import load_config
from tools.probe import loudness, probe_video
from tools.render import audio_gains, build_ffmpeg_cmd, render
from tools.validate import check_final

cfg = load_config()

LIC_HEADER = (
    "| file | source | url | license | attribution_required | downloaded | screenshot |\n"
    "|---|---|---|---|---|---|---|\n"
)
LIC_ROW = "| bed.mp3 | Pixabay | https://pixabay.com/x | Pixabay License | no | 2026-11-03 | s.png |\n"


def _clip(path):
    return {"path": path, "source": "Pexels", "url": "https://www.pexels.com/video/1/",
            "license": "Pexels License", "attribution": ""}


def _scenes(with_music=True):
    tl = {
        "lang": "ru",
        "scenes": [
            {"id": 1, "voiceover": "Первая", "on_screen": "Кофе", "stock_query": "coffee",
             "clip": _clip("assets/clips/a.mp4"),
             "audio": {"path": "assets/voice/scene_1.mp3", "sec": 2.0},
             "start": 0.0, "end": 2.0},
            {"id": 2, "voiceover": "Вторая", "on_screen": "Зерна", "stock_query": "beans",
             "clip": _clip("assets/clips/b.mp4"),
             "audio": {"path": "assets/voice/scene_2.mp3", "sec": 3.5},
             "start": 2.3, "end": 5.8},
        ],
    }
    if with_music:
        tl["music"] = {"file": "assets/music/bed.mp3"}
    return tl


def test_cmd_is_argument_list_with_cyrillic_and_spaces(tmp_path):
    run = tmp_path / "2026-11-03-тема про кофе"
    out = run / "final.mp4"
    cmd = build_ffmpeg_cmd(_scenes(), run, cfg, run / "subtitles.srt", out)
    assert isinstance(cmd, list) and all(isinstance(a, str) for a in cmd) and cmd[-1] == str(out)


def test_cmd_has_format_fps_and_audio_gains(tmp_path):
    run = tmp_path / "run"
    cmd = build_ffmpeg_cmd(_scenes(), run, cfg, run / "subtitles.srt", run / "final.mp4", 6.0, -11.5)
    joined = " ".join(cmd)
    assert "1080" in joined and "1920" in joined and "-r" in cmd and "30" in cmd
    assert "volume=6.00dB" in joined and "volume=-11.50dB" in joined
    assert "afade=t=out" in joined and "alimiter" in joined


def test_audio_gains_set_voice_to_target_and_music_below_it(tmp_path, monkeypatch):
    levels = iter([-20.0, -30.0])
    monkeypatch.setattr("tools.render.loudness", lambda paths, max_sec=None: next(levels))
    config = {**cfg, "render": {**cfg["render"], "target_lufs": -14, "music_below_voice_db": 12}}
    assert audio_gains(_scenes(), tmp_path, config) == (6.0, 4.0)


def test_audio_gains_leave_silence_alone(tmp_path, monkeypatch):
    monkeypatch.setattr("tools.render.loudness", lambda paths, max_sec=None: None)
    assert audio_gains(_scenes(), tmp_path, cfg) == (0.0, 0.0)


@needs_ffmpeg
def test_loudness_measures_tone_and_reports_silence_as_none(tmp_path):
    assert -30 < loudness([make_tone(tmp_path / "tone.mp3", 2)]) < 0
    assert loudness([make_clip(tmp_path / "silent.mp4", 2, audio=True)]) is None


def test_cmd_has_transition_and_alternating_zoom(tmp_path):
    run = tmp_path / "run"
    config = {**cfg, "render": {**cfg["render"], "transition": "fade", "transition_sec": 0.4, "motion_zoom": 0.06}}
    joined = " ".join(build_ffmpeg_cmd(_scenes(), run, config, run / "s.srt", run / "final.mp4"))
    assert "xfade=transition=fade:duration=0.4" in joined
    assert "zoompan=z='1+0.06*on/" in joined and "zoompan=z='1+0.06-0.06*on/" in joined


def test_cmd_without_music_has_no_music_input(tmp_path):
    run = tmp_path / "run"
    cmd = build_ffmpeg_cmd(_scenes(False), run, cfg, run / "s.srt", run / "final.mp4")
    assert "-stream_loop" not in cmd and "amix" not in " ".join(cmd)


def _make_run(tmp_path, licensed: bool):
    run = tmp_path / "2026-11-03-тема про кофе"
    (run / "assets/clips").mkdir(parents=True)
    (run / "assets/voice").mkdir(parents=True)
    make_clip(run / "assets/clips/a.mp4", 4, 1080, 1920)
    make_clip(run / "assets/clips/b.mp4", 5, 1280, 720)
    make_tone(run / "assets/voice/scene_1.mp3", 2.0)
    make_tone(run / "assets/voice/scene_2.mp3", 3.5)
    music = tmp_path / "music dir" / "bed.mp3"
    music.parent.mkdir()
    make_tone(music, 1.0)
    tl = _scenes()
    tl["music"] = {"file": str(music)}
    (run / "timeline.json").write_text(json.dumps(tl, ensure_ascii=False), "utf-8")
    (run / "subtitles.srt").write_text(
        "1\n00:00:00,000 --> 00:00:02,000\nПервая «сцена» про кофе\n\n"
        "2\n00:00:02,300 --> 00:00:05,800\nВторая сцена, \"зерна\"\n",
        "utf-8",
    )
    lic = tmp_path / "LICENSES.md"
    lic.write_text(LIC_HEADER + (LIC_ROW if licensed else ""), "utf-8")
    return run, lic


@pytest.fixture
def run_two_scenes_in_cyrillic_dir(tmp_path):
    return _make_run(tmp_path, True)


@pytest.fixture
def run_with_unlicensed_music(tmp_path):
    return _make_run(tmp_path, False)


def test_render_refuses_track_without_license(run_with_unlicensed_music):
    run, lic = run_with_unlicensed_music
    with pytest.raises(RuntimeError, match="LICENSES.md"):
        render(run, cfg, licenses_path=lic)
    assert json.loads((run / "status.json").read_text("utf-8"))["render"]["state"] == "failed"


def test_render_refuses_missing_licenses_file(run_with_unlicensed_music, tmp_path):
    run, _ = run_with_unlicensed_music
    with pytest.raises(RuntimeError, match="LICENSES.md"):
        render(run, cfg, licenses_path=tmp_path / "nope.md")


def test_render_refuses_scene_without_audio(run_two_scenes_in_cyrillic_dir):
    run, lic = run_two_scenes_in_cyrillic_dir
    tl = json.loads((run / "timeline.json").read_text("utf-8"))
    del tl["scenes"][1]["audio"]
    (run / "timeline.json").write_text(json.dumps(tl, ensure_ascii=False), "utf-8")
    with pytest.raises(RuntimeError, match="scene 2"):
        render(run, cfg, licenses_path=lic)


@needs_ffmpeg
def test_render_produces_valid_final(run_two_scenes_in_cyrillic_dir):
    run, lic = run_two_scenes_in_cyrillic_dir
    out = render(run, cfg, licenses_path=lic)
    assert out == run / "final.mp4"
    assert check_final(out, cfg) == []
    assert abs(probe_video(out)["duration"] - (2.0 + 0.3 + 3.5)) < 0.3
    assert not (run / "_subs_render.srt").exists()
    assert json.loads((run / "status.json").read_text("utf-8"))["render"]["state"] == "done"


@needs_ffmpeg
def test_subtitles_are_in_lower_part_and_inside_frame(tmp_path):
    import subprocess
    run = tmp_path / "run"
    (run / "assets/clips").mkdir(parents=True)
    (run / "assets/voice").mkdir(parents=True)
    make_clip(run / "assets/clips/a.mp4", 4, 1080, 1920, color="black")
    make_tone(run / "assets/voice/scene_1.mp3", 3.0)
    tl = {"lang": "ru", "scenes": [{"id": 1, "voiceover": "x", "on_screen": "", "stock_query": "q",
                                    "clip": _clip("assets/clips/a.mp4"),
                                    "audio": {"path": "assets/voice/scene_1.mp3", "sec": 3.0},
                                    "start": 0.0, "end": 3.0}]}
    (run / "timeline.json").write_text(json.dumps(tl, ensure_ascii=False), "utf-8")
    (run / "subtitles.srt").write_text(
        "1\n00:00:00,000 --> 00:00:03,000\nОчень длинная строка субтитров про кофе и зерна, "
        "которая обязана перенестись на несколько строк внутри кадра\n", "utf-8")
    out = render(run, cfg)
    W, H = 1080, 1920
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", "1", "-i", str(out), "-frames:v", "1",
                          "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
    assert len(raw) == W * H
    ys = [i // W for i, v in enumerate(raw) if v > 200]
    xs = [i % W for i, v in enumerate(raw) if v > 200]
    assert ys, "subtitle not visible"
    assert min(ys) > H * 0.55 and max(ys) < H - 150
    assert min(xs) >= 20 and max(xs) < W - 20
    assert max(ys) - min(ys) < 400  # not scaled up several times


def test_render_wraps_missing_ffmpeg_in_runtimeerror(run_two_scenes_in_cyrillic_dir, monkeypatch):
    import tools.render as r
    run, lic = run_two_scenes_in_cyrillic_dir
    monkeypatch.setattr(r.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError("ffmpeg")))
    with pytest.raises(RuntimeError):
        render(run, cfg, licenses_path=lic)
    assert json.loads((run / "status.json").read_text("utf-8"))["render"]["state"] == "failed"


def _recording_run(monkeypatch, stdout=""):
    """Подменяет subprocess.run: записывает команды и отвечает `stdout`."""
    import subprocess as sp

    import tools.render as r
    calls = []

    def fake_run(cmd, *a, **k):
        calls.append(cmd)
        return sp.CompletedProcess(cmd, 0, stdout=stdout, stderr="")

    monkeypatch.setattr(r.subprocess, "run", fake_run)
    return calls


FILTERS_WITHOUT_LIBASS = (
    "Filters:\n ... aresample         A->A       Resample audio data.\n"
    " ... scale             V->V       Scale the input video size.\n"
)


def test_render_fails_when_ffmpeg_has_no_subtitles_filter(run_two_scenes_in_cyrillic_dir, monkeypatch):
    run, lic = run_two_scenes_in_cyrillic_dir
    calls = _recording_run(monkeypatch, FILTERS_WITHOUT_LIBASS)
    with pytest.raises(RuntimeError, match="ffmpeg-full"):
        render(run, cfg, licenses_path=lic)
    assert calls == [["ffmpeg", "-hide_banner", "-filters"]]
    status = json.loads((run / "status.json").read_text("utf-8"))["render"]
    assert status["state"] == "failed" and "ffmpeg-full" in status["detail"]


@pytest.mark.parametrize("field", ["source", "url", "license"])
def test_render_refuses_clip_without_license_metadata(run_two_scenes_in_cyrillic_dir, monkeypatch, field):
    run, lic = run_two_scenes_in_cyrillic_dir
    tl = json.loads((run / "timeline.json").read_text("utf-8"))
    tl["scenes"][1]["clip"][field] = ""
    (run / "timeline.json").write_text(json.dumps(tl, ensure_ascii=False), "utf-8")
    calls = _recording_run(monkeypatch)
    with pytest.raises(RuntimeError, match=f"scene 2: clip.{field}"):
        render(run, cfg, licenses_path=lic)
    assert calls == []
    assert json.loads((run / "status.json").read_text("utf-8"))["render"]["state"] == "failed"


def test_ass_escape_special_chars():
    from tools.render import ass_escape
    assert ass_escape("a{b}c") == "a\\{b\\}c"
    assert ass_escape("строка 1\nстрока 2") == "строка 1\\Nстрока 2"
    assert ass_escape("x\r\ny") == "x\\Ny"
    out = ass_escape("путь\\N")
    assert "\\N" not in out and out.startswith("путь\\")


def test_build_ass_has_onscreen_style_and_events():
    from tools.render import build_ass
    tl = _scenes()
    tl["scenes"].append({"id": 3, "voiceover": "Третья", "on_screen": "  ", "start": 6.1, "end": 7.0})
    tl["scenes"][1]["on_screen"] = "Зерна {свежие}"
    text = build_ass(tl, cfg)
    r = cfg["render"]
    assert "PlayResX: 1080" in text and "PlayResY: 1920" in text and "PlayResX: 384" not in text
    styles = {ln.split(",")[0]: ln.split(",") for ln in text.splitlines() if ln.startswith("Style:")}
    assert set(styles) == {"Style: Default", "Style: OnScreen", "Style: Hook"}
    on = styles["Style: OnScreen"]
    fmt = [f.strip() for f in next(ln for ln in text.splitlines()
                                   if ln.startswith("Format: Name")).split(":", 1)[1].split(",")]
    on = dict(zip(fmt, [on[0].split(": ", 1)[1]] + on[1:]))
    assert on["Alignment"] == "8" and on["Bold"] == "-1"
    assert on["Fontsize"] == str(r.get("on_screen_size_px", 72))
    assert on["MarginV"] == str(r["safe_zone_px"] + r.get("on_screen_margin_top_px", 250))
    assert on["Fontname"] == r["subtitle_font"]
    events = [ln for ln in text.splitlines() if ln.startswith("Dialogue:")]
    assert "Dialogue: 0,0:00:00.00,0:00:02.00,Default,,0,0,0,,Первая" in events
    assert "Dialogue: 1,0:00:00.00,0:00:02.00,Hook,,0,0,0,,{\\c&H00D4FF&}Кофе" in events
    onscreen = [e for e in events if ",OnScreen," in e]
    assert onscreen == [
                "Dialogue: 1,0:00:02.30,0:00:05.80,OnScreen,,0,0,0,,Зерна \\{свежие\\}",
    ]


@needs_ffmpeg
def test_on_screen_text_is_in_upper_part_inside_side_margins(tmp_path):
    import subprocess
    run = tmp_path / "run"
    (run / "assets/clips").mkdir(parents=True)
    (run / "assets/voice").mkdir(parents=True)
    make_clip(run / "assets/clips/a.mp4", 4, 1080, 1920, color="black")
    make_tone(run / "assets/voice/scene_1.mp3", 3.0)
    tl = {"lang": "ru", "scenes": [{"id": 1, "voiceover": "x", "stock_query": "q",
                                    "on_screen": "Три ошибки при заваривании кофе дома",
                                    "clip": _clip("assets/clips/a.mp4"),
                                    "audio": {"path": "assets/voice/scene_1.mp3", "sec": 3.0},
                                    "start": 0.0, "end": 3.0}]}
    (run / "timeline.json").write_text(json.dumps(tl, ensure_ascii=False), "utf-8")
    (run / "subtitles.srt").write_text("1\n00:00:00,000 --> 00:00:03,000\nСубтитры внизу\n", "utf-8")
    out = render(run, cfg)
    W, H = 1080, 1920
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", "1", "-i", str(out), "-frames:v", "1",
                          "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
    assert len(raw) == W * H
    bright = [(i % W, i // W) for i, v in enumerate(raw) if v > 200]
    top = [(x, y) for x, y in bright if y < H / 2]
    bottom = [(x, y) for x, y in bright if y >= H / 2]
    assert top, "on_screen text not visible"
    assert bottom, "subtitles not visible"
    ys = [y for _, y in top]
    xs = [x for x, _ in top]
    assert min(ys) > cfg["render"]["safe_zone_px"] and max(ys) < H * 0.45  # заголовок первой сцены крупный
    assert min(xs) >= 20 and max(xs) < W - 20
