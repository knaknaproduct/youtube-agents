import json
import warnings
from pathlib import Path

import pytest

import tools.graphics as graphics
from tests.helpers import needs_ffmpeg
from tools.channels import load_style
from tools.common import load_config, load_timeline
from tools.graphics import channel_font, render_card, render_chart, render_map, render_number, render_run, render_timeline
from tools.probe import probe_video

style = load_style("science")
CHART = {"kind": "bar", "title": "Масса планет", "x": ["Земля", "Марс"], "y": [1, 0.1], "unit": "масс Земли"}


@pytest.fixture(autouse=True)
def geo_sample(monkeypatch):
    monkeypatch.setattr(graphics, "GEO_FILE", Path("fixtures/geo_sample.geojson"))


def _exact(path, sec):
    info = probe_video(path)
    assert (info["width"], info["height"]) == (1920, 1080)
    assert info["duration"] == pytest.approx(sec, abs=0.05)


@needs_ffmpeg
def test_card_is_1920x1080_exact_sec(tmp_path):
    _exact(render_card("Откуда берутся звёзды", 2, style, 3, tmp_path / "c.mp4"), 3)


@needs_ffmpeg
@pytest.mark.parametrize("kind", ["bar", "line"])
def test_chart_clip_exact_sec(tmp_path, kind):
    _exact(render_chart({**CHART, "kind": kind}, style, 4, tmp_path / "g.mp4"), 4)


def test_chart_rejects_different_x_y_length(tmp_path):
    with pytest.raises(ValueError, match="x и y"):
        render_chart({**CHART, "y": [1]}, style, 4, tmp_path / "g.mp4")


def test_chart_rejects_unknown_kind(tmp_path):
    with pytest.raises(ValueError, match="pie"):
        render_chart({**CHART, "kind": "pie"}, style, 4, tmp_path / "g.mp4")


@needs_ffmpeg
def test_timeline_clip_exact_sec(tmp_path):
    spec = {"title": "Космическая гонка", "events": [{"year": 1957, "label": "Спутник"},
                                                     {"year": 1961, "label": "Гагарин"},
                                                     {"year": 1969, "label": "Луна"}]}
    _exact(render_timeline(spec, style, 4, tmp_path / "t.mp4"), 4)


def test_timeline_needs_events(tmp_path):
    with pytest.raises(ValueError, match="events"):
        render_timeline({"title": "т", "events": []}, style, 4, tmp_path / "t.mp4")


def test_map_unknown_country_lists_name(tmp_path):
    with pytest.raises(ValueError, match="Атлантида"):
        render_map({"title": "к", "highlight": ["Атлантида"]}, style, 4, tmp_path / "m.mp4")


@needs_ffmpeg
def test_map_with_highlight_renders(tmp_path):
    _exact(render_map({"title": "Италия", "highlight": ["Italy"]}, style, 4, tmp_path / "m.mp4"), 4)


@needs_ffmpeg
def test_map_with_route_renders(tmp_path):
    spec = {"title": "Маршрут", "highlight": [], "route": [[8, 45], [12, 42], [15, 40]]}
    _exact(render_map(spec, style, 4, tmp_path / "m.mp4"), 4)


def test_channel_font_points_to_font_file():
    assert channel_font(style).get_file().endswith("Exo2ExtraBold-Static.ttf")


@needs_ffmpeg
def test_cyrillic_title_uses_channel_font(tmp_path):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        render_card("Съешь ещё этих мягких булок", 1, style, 1, tmp_path / "c.mp4")


def test_missing_font_file_clear_error(tmp_path):
    with pytest.raises(RuntimeError, match="NoFont.ttf"):
        render_card("т", 1, {**style, "font_file": "NoFont.ttf"}, 1, tmp_path / "c.mp4")


def test_failed_encoder_leaves_no_output(tmp_path, monkeypatch):
    monkeypatch.setattr(graphics, "_encoder_cmd", lambda *a: ["ffmpeg", "-bad-option"])
    with pytest.raises(RuntimeError):
        render_card("т", 1, style, 1, tmp_path / "c.mp4")
    assert list(tmp_path.iterdir()) == []


def _run_dir(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    tl = {"channel": "science", "chapters": [{"id": 1, "title": "Глава", "scenes": [
        {"id": "1-1", "visual": {"type": "chart", "spec": CHART, "data_source": "https://x"}},
        {"id": "1-2", "visual": {"type": "stock", "path": "assets/clips/a.mp4"}}]}]}
    (run / "timeline.json").write_text(json.dumps(tl, ensure_ascii=False), "utf-8")
    return run


def _cfg():
    cfg = load_config()
    return {**cfg, "render": {**cfg["render"], "graphic_sec": 2, "card_sec": 1}}


@needs_ffmpeg
def test_render_run_writes_cards_and_visual_path(tmp_path):
    run = _run_dir(tmp_path)
    render_run(run, _cfg())
    tl = load_timeline(run)
    visual = tl["chapters"][0]["scenes"][0]["visual"]
    assert visual["path"] == "assets/graphics/chart_1-1.mp4" and visual["source"] == "generated"
    assert (run / visual["path"]).exists() and (run / "assets/graphics/card_1.mp4").exists()
    assert tl["chapters"][0]["scenes"][1]["visual"] == {"type": "stock", "path": "assets/clips/a.mp4"}


@needs_ffmpeg
def test_render_run_skips_unchanged_spec(tmp_path):
    run = _run_dir(tmp_path)
    render_run(run, _cfg())
    files = sorted((run / "assets/graphics").glob("*.mp4"))
    before = [p.stat().st_mtime_ns for p in files]
    render_run(run, _cfg())
    assert [p.stat().st_mtime_ns for p in files] == before


@needs_ffmpeg
def test_render_run_redraws_changed_title(tmp_path):
    run = _run_dir(tmp_path)
    render_run(run, _cfg())
    card = run / "assets/graphics/card_1.mp4"
    before = card.stat().st_mtime_ns
    tl = load_timeline(run)
    tl["chapters"][0]["title"] = "Новая глава"
    (run / "timeline.json").write_text(json.dumps(tl, ensure_ascii=False), "utf-8")
    render_run(run, _cfg())
    assert card.stat().st_mtime_ns != before


def test_render_run_failure_sets_status(tmp_path):
    run = _run_dir(tmp_path)
    tl = load_timeline(run)
    tl["chapters"][0]["scenes"][0]["visual"]["spec"] = {**CHART, "y": [1]}
    (run / "timeline.json").write_text(json.dumps(tl, ensure_ascii=False), "utf-8")
    with pytest.raises(ValueError):
        render_run(run, _cfg())
    assert json.loads((run / "status.json").read_text("utf-8"))["graphics"]["state"] == "failed"


def test_numbers_use_russian_comma():
    assert graphics.format_value(0.815) == "0,815" and graphics.format_value(12.0) == "12"


def test_set_visual_replaces_stock_with_chart(tmp_path):
    run = _run_dir(tmp_path)
    spec_file = tmp_path / "spec.json"
    spec_file.write_text(json.dumps(CHART, ensure_ascii=False), "utf-8")
    assert graphics.main(["--run", str(run), "--set", "1-2", "--type", "chart", "--spec-file", str(spec_file),
                          "--data-source", "https://nasa.gov"]) == 0
    visual = load_timeline(run)["chapters"][0]["scenes"][1]["visual"]
    assert visual == {"type": "chart", "spec": CHART, "data_source": "https://nasa.gov"}


def test_set_visual_rejects_wrong_type(tmp_path):
    with pytest.raises(SystemExit):
        graphics.main(["--run", str(_run_dir(tmp_path)), "--set", "1-2", "--type", "gif", "--spec-file", "x"])


def test_set_visual_reports_broken_spec_file(tmp_path, capsys):
    spec_file = tmp_path / "spec.json"
    spec_file.write_text("{", "utf-8")
    assert graphics.main(["--run", str(_run_dir(tmp_path)), "--set", "1-2", "--type", "map",
                          "--spec-file", str(spec_file)]) == 2
    assert "spec" in capsys.readouterr().err


def _drawing_run(tmp_path, scenes=("1-1",)):
    run = tmp_path / "run"
    (run / "assets" / "graphics").mkdir(parents=True)
    tl = {"channel": "history", "chapters": [{"id": 1, "title": "Глава", "scenes": [
        {"id": s, "voiceover": "Реплика", "visual": {"type": "drawing", "spec": {"background": "plain", "n": s}}}
        for s in scenes]}]}
    (run / "timeline.json").write_text(json.dumps(tl, ensure_ascii=False), "utf-8")
    return run


@pytest.fixture
def fake_drawing(monkeypatch):
    calls = []

    def draw(spec, font, out):
        calls.append(out.name)
        out.write_bytes(b"png")
        return out

    monkeypatch.setattr(graphics, "render_card", lambda *a: a[-1].write_bytes(b"card"))
    monkeypatch.setattr(graphics, "render_drawing", draw)
    return calls


def test_render_run_draws_png_and_records_path(tmp_path, fake_drawing):
    run = _drawing_run(tmp_path)
    render_run(run, _cfg())
    visual = load_timeline(run)["chapters"][0]["scenes"][0]["visual"]
    assert visual["path"] == "assets/graphics/drawing_1-1.png" and visual["source"] == "generated"
    assert (run / visual["path"]).exists()


def test_render_run_keeps_unchanged_drawing(tmp_path, fake_drawing):
    run = _drawing_run(tmp_path)
    render_run(run, _cfg())
    render_run(run, _cfg())
    assert fake_drawing == ["drawing_1-1.png"]


def test_library_change_redraws(tmp_path, fake_drawing, monkeypatch):
    run = _drawing_run(tmp_path)
    render_run(run, _cfg())
    monkeypatch.setattr(graphics, "library_digest", lambda spec: "другая библиотека")
    render_run(run, _cfg())
    assert len(fake_drawing) == 2


def test_failed_drawing_keeps_finished_ones(tmp_path, fake_drawing, monkeypatch):
    run = _drawing_run(tmp_path, ("1-1", "1-2"))
    ok = graphics.render_drawing

    def broken(spec, font, out):
        if out.name == "drawing_1-2.png":
            raise RuntimeError("Chrome упал")
        return ok(spec, font, out)

    monkeypatch.setattr(graphics, "render_drawing", broken)
    with pytest.raises(RuntimeError):
        render_run(run, _cfg())
    monkeypatch.setattr(graphics, "render_drawing", ok)
    render_run(run, _cfg())
    assert fake_drawing == ["drawing_1-1.png", "drawing_1-2.png"]


def _map_run(tmp_path, fmt=None):
    run = tmp_path / "run"
    (run / "assets" / "graphics").mkdir(parents=True)
    tl = {"channel": "history", "chapters": [{"id": 1, "title": "Глава", "scenes": [
        {"id": "1-1", "voiceover": " ".join(["слово"] * 10), "visual": {"type": "map", "spec": {"title": "Карта"}}}]}]}
    if fmt:
        tl["format"] = fmt
    (run / "timeline.json").write_text(json.dumps(tl, ensure_ascii=False), "utf-8")
    return run


@pytest.fixture
def fake_map(monkeypatch):
    seen = {}

    def draw(spec, style, sec, out):
        seen.update(accent=style["accent"])
        out.write_bytes(b"clip")

    monkeypatch.setitem(graphics.RENDERERS, "map", draw)
    monkeypatch.setattr(graphics, "render_card",
                        lambda title, number, style, sec, out: (seen.update(card=style["accent"]), out.write_bytes(b"c")))
    return seen


def _format_config():
    return {**_cfg(), "formats": {"stickman-joke": {"style": {"accent": "E0A92E"}}}}


def test_card_and_map_take_format_colors(tmp_path, fake_map):
    render_run(_map_run(tmp_path, "stickman-joke"), _format_config())
    assert fake_map["accent"] == "E0A92E" and fake_map["card"] == "E0A92E"


def test_chart_label_replaces_value_above_bar(tmp_path, monkeypatch):
    from matplotlib.axes import Axes
    seen = []
    original = Axes.text
    monkeypatch.setattr(Axes, "text", lambda self, x, y, s, *a, **k: seen.append(s) or original(self, x, y, s, *a, **k))
    render_chart({**CHART, "kind": "bar", "labels": {"0": "200+"}}, style, 4, tmp_path / "g.mp4")
    assert "200+" in seen


def _chapter_run(tmp_path):
    run = tmp_path / "run"
    specs = run / "assets" / "graphics" / "specs"
    specs.mkdir(parents=True)
    tl = {"channel": "history", "chapters": [
        {"id": 1, "title": "Глава", "scenes": [
            {"id": "1-1", "voiceover": "а", "visual": {"type": "drawing", "query": "q1"}},
            {"id": "1-2", "voiceover": "б", "visual": {"type": "chart", "spec": CHART, "data_source": "https://x"}},
            {"id": "1-3", "voiceover": "в", "visual": {"type": "drawing"}}]},
        {"id": 2, "title": "Другая", "scenes": [{"id": "2-1", "voiceover": "г", "visual": {"type": "drawing"}}]}]}
    (run / "timeline.json").write_text(json.dumps(tl, ensure_ascii=False), "utf-8")
    for sid in ("1-1", "1-2", "2-1"):
        (specs / f"{sid}.json").write_text(json.dumps({"background": "plain", "n": sid}), "utf-8")
    return run


def test_set_drawings_assigns_whole_chapter_and_keeps_charts(tmp_path, capsys):
    run = _chapter_run(tmp_path)
    assert graphics.main(["--run", str(run), "--set-drawings", "1"]) == 1  # у 1-3 нет описания
    out = capsys.readouterr().out
    assert "назначено рисунков 1" in out and "1-3" in out
    s11, s12, s13 = load_timeline(run)["chapters"][0]["scenes"]
    assert s11["visual"] == {"type": "drawing", "spec": {"background": "plain", "n": "1-1"}, "query": "q1"}
    assert s12["visual"]["type"] == "chart" and s12["visual"]["spec"] == CHART
    assert "spec" not in s13["visual"]
    assert "spec" not in load_timeline(run)["chapters"][1]["scenes"][0]["visual"]


def test_set_drawings_unknown_chapter(tmp_path, capsys):
    assert graphics.main(["--run", str(_chapter_run(tmp_path)), "--set-drawings", "9"]) == 2
    assert "главы 9" in capsys.readouterr().err


def _painted_run(tmp_path):
    run = tmp_path / "run"
    (run / "assets" / "graphics").mkdir(parents=True)
    spec = {"painting": {"prompt": "площадь", "cast": [], "refs": []}, "items": []}
    tl = {"channel": "history", "chapters": [{"id": 2, "title": "Глава", "scenes": [
        {"id": "2-3", "voiceover": "Реплика", "visual": {"type": "drawing", "spec": spec}}]}]}
    (run / "timeline.json").write_text(json.dumps(tl, ensure_ascii=False), "utf-8")
    return run


def _put_picture(run, data):
    path = run / "assets" / "images" / "paint" / "2-3.jpg"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def test_render_run_painted_drawing_redraws_when_picture_changes(tmp_path, monkeypatch):
    run = _painted_run(tmp_path)
    calls = []

    def draw(spec, font, out, picture=None):
        calls.append(picture)
        out.write_bytes(b"png")
        return out

    monkeypatch.setattr(graphics, "render_card", lambda *a: a[-1].write_bytes(b"card"))
    monkeypatch.setattr(graphics, "render_drawing", draw)
    _put_picture(run, b"one")
    render_run(run, _cfg())
    render_run(run, _cfg())
    assert len(calls) == 1 and calls[0] == run / "assets" / "images" / "paint" / "2-3.jpg"
    _put_picture(run, b"two")
    render_run(run, _cfg())
    assert len(calls) == 2


def test_render_run_painted_drawing_without_picture_names_tools_paint(tmp_path, monkeypatch):
    run = _painted_run(tmp_path)
    monkeypatch.setattr(graphics, "render_card", lambda *a: a[-1].write_bytes(b"card"))
    with pytest.raises(RuntimeError, match=r"сцена 2-3: нет рисунка.*python3 -m tools\.paint --run"):
        render_run(run, _cfg())
    status = run / "status.json"
    assert not status.exists() or "нет рисунка" in status.read_text("utf-8")


NUMBERS = {
    "single": {"kind": "single", "label": "Средний чек", "value": "1 840 000 ₽", "note": "за год"},
    "change": {"kind": "change", "label": "Выручка", "from": "120 млн", "to": "480 млн", "note": "за пять лет"},
    "pair": {"kind": "pair", "label": "До и после", "left": ["12", "дней"], "right": ["3", "дня"]},
}


def _last_frame(clip, tmp_path):
    import subprocess
    from PIL import Image
    png = tmp_path / "last.png"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-sseof", "-0.2", "-i", str(clip),
                    "-frames:v", "1", "-update", "1", str(png)], check=True)
    return Image.open(png).convert("RGB")


@needs_ffmpeg
@pytest.mark.parametrize("kind", ["single", "change", "pair"])
def test_number_kinds_render(tmp_path, kind):
    _exact(render_number(NUMBERS[kind], style, 2, tmp_path / "n.mp4"), 2)


@needs_ffmpeg
def test_number_alarm_uses_alarm_color(tmp_path):
    spec = {"kind": "single", "label": "Потери", "value": "-47%", "alarm": True}
    img = _last_frame(render_number(spec, style, 2, tmp_path / "n.mp4"), tmp_path)
    import numpy as np
    near = int((np.abs(np.asarray(img, dtype=int) - (0xB0, 0x3A, 0x2E)).max(axis=2) < 40).sum())
    assert near > 2000


@needs_ffmpeg
def test_long_number_fits_frame(tmp_path):
    spec = {"kind": "single", "label": "Много", "value": "9" * 30}
    img = _last_frame(render_number(spec, style, 2, tmp_path / "n.mp4"), tmp_path)
    bg = img.getpixel((0, 540))
    for x in (0, 1, 2, 1917, 1918, 1919):
        for y in range(300, 760, 20):
            assert all(abs(a - b) < 12 for a, b in zip(img.getpixel((x, y)), bg))


def test_unknown_number_kind_is_error(tmp_path):
    with pytest.raises(ValueError, match="kind"):
        render_number({"kind": "triple", "label": "x"}, style, 2, tmp_path / "n.mp4")
    with pytest.raises(ValueError, match="kind"):
        render_number({"label": "x"}, style, 2, tmp_path / "n.mp4")
    with pytest.raises(ValueError, match="value"):
        render_number({"kind": "single", "label": "x"}, style, 2, tmp_path / "n.mp4")


@needs_ffmpeg
def test_number_label_is_uppercase(tmp_path, monkeypatch):
    import tools.graphics as g
    seen = []
    real = g.textwrap.fill
    monkeypatch.setattr(g.textwrap, "fill", lambda t, *a, **k: (seen.append(t), real(t, *a, **k))[1])
    render_number({"kind": "single", "label": "Средний чек", "value": "1"}, style, 1, tmp_path / "n.mp4")
    assert "СРЕДНИЙ ЧЕК" in seen
