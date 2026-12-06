"""Рисунки стикмена: описание кадра превращается в SVG."""
import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from PIL import Image

from tests.helpers import needs_ffmpeg

import tools.drawing as drawing
from tools.drawing import check_spec, chrome_path, compile_svg, library_digest, make_sheets, render_png

SPEC = {"background": "plain", "items": [
    {"kind": "hero", "x": 500, "y": 900, "scale": 1, "mood": "shock"},
    {"kind": "bubble", "x": 100, "y": 60, "w": 500, "h": 150, "tip": [400, 300], "lines": ["Мир & война <1>"]}]}


def test_svg_has_frame_size_and_hero_scarf():
    svg = compile_svg(SPEC, "Neucha")
    assert 'width="1920"' in svg and 'height="1080"' in svg and "#e0a92e" in svg


def test_text_is_escaped_and_xml_stays_valid():
    svg = compile_svg(SPEC, "Neucha")
    assert "Мир &amp; война &lt;1&gt;" in svg
    ET.fromstring(svg)


def test_panels_render_each_title_and_clip():
    spec = {"panels": [{"title": f"ДЕНЬ {i}", "background": "plain", "items": []} for i in (1, 2, 3)]}
    svg = compile_svg(spec, "Neucha")
    assert all(f"ДЕНЬ {i}" in svg for i in (1, 2, 3)) and svg.count("<clipPath") == 3


def test_crowd_is_stable_for_same_seed():
    spec = {"background": "plain", "items": [{"kind": "crowd", "rows": 3, "seed": 9}]}
    assert compile_svg(spec, "Neucha") == compile_svg(spec, "Neucha")


def test_board_shows_title_and_rows():
    spec = {"background": "plain", "items": [
        {"kind": "board", "x": 500, "y": 130, "w": 1100, "h": 700, "title": "ЧТО ОСТАЛОСЬ",
         "rows": [["Дороги", "ещё есть"]]}]}
    svg = compile_svg(spec, "Neucha")
    assert all(t in svg for t in ("ЧТО ОСТАЛОСЬ", "Дороги", "ещё есть"))


def test_prop_comes_from_library_and_unknown_raises(tmp_path):
    (tmp_path / "backgrounds").mkdir()
    (tmp_path / "props").mkdir()
    (tmp_path / "backgrounds" / "plain.svg").write_text("<g/>", "utf-8")
    (tmp_path / "props" / "cup.svg").write_text('<circle id="cup"/>', "utf-8")
    spec = {"background": "plain", "items": [{"kind": "prop", "name": "cup", "x": 1, "y": 2}]}
    assert 'id="cup"' in compile_svg(spec, "Neucha", tmp_path)
    spec["items"][0]["name"] = "nope"
    with pytest.raises(ValueError, match="nope"):
        compile_svg(spec, "Neucha", tmp_path)


def test_library_digest_changes_with_prop(tmp_path):
    (tmp_path / "props").mkdir()
    p = tmp_path / "props" / "cup.svg"
    spec = {"items": [{"kind": "prop", "name": "cup"}]}
    p.write_text("a", "utf-8")
    first = library_digest(spec, tmp_path)
    p.write_text("b", "utf-8")
    assert library_digest(spec, tmp_path) != first


needs_chrome = pytest.mark.skipif(chrome_path() is None, reason="нет Chrome")


@needs_chrome
def test_png_is_full_frame_in_folder_with_awkward_name(tmp_path):
    out = tmp_path / "Папка с пробелом и 'апострофом" / "a.png"
    render_png('<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080"/>', out)
    assert Image.open(out).size == (1920, 1080)


def test_empty_chrome_output_is_an_error(tmp_path, monkeypatch):
    monkeypatch.setattr(drawing, "_run_chrome", lambda svg, out: out.write_bytes(b""))
    with pytest.raises(RuntimeError):
        render_png("<svg/>", tmp_path / "a.png", attempts=1)
    assert not (tmp_path / "a.png").exists()


def test_failed_redraw_keeps_previous_picture(tmp_path, monkeypatch):
    out = tmp_path / "a.png"
    out.write_bytes(b"old")
    monkeypatch.setattr(drawing, "_run_chrome", lambda svg, part: part.write_bytes(b""))
    with pytest.raises(RuntimeError):
        render_png("<svg/>", out, attempts=1)
    assert out.read_bytes() == b"old"


def _library(tmp_path):
    (tmp_path / "backgrounds").mkdir()
    (tmp_path / "props").mkdir()
    (tmp_path / "backgrounds" / "plain.svg").write_text('<g id="vector"/>', "utf-8")
    Image.new("RGB", (32, 18), "red").save(tmp_path / "backgrounds" / "street.jpg")
    return tmp_path


def test_jpg_background_is_embedded_outside_the_wobble_filter(tmp_path):
    svg = compile_svg({"background": "street", "items": []}, "Neucha", _library(tmp_path))
    assert svg.index("data:image/jpeg;base64,") < svg.index('filter="url(#ink)"')


def test_svg_background_still_goes_through_the_filter(tmp_path):
    svg = compile_svg({"background": "plain", "items": []}, "Neucha", _library(tmp_path))
    assert svg.index('filter="url(#ink)"') < svg.index('id="vector"')


def test_jpg_background_works_inside_panels(tmp_path):
    spec = {"panels": [{"title": "1", "background": "street", "items": []}]}
    assert "data:image/jpeg;base64," in compile_svg(spec, "Neucha", _library(tmp_path))


def test_hero_wears_tunic_and_stands_on_a_shadow():
    svg = compile_svg({"background": "plain", "items": [{"kind": "hero", "x": 1, "y": 2}]}, "Neucha")
    assert drawing.HERO_TUNIC in svg and 'class="shadow"' in svg


def half(s, size):
    return len(s) * size * .5


HERO = {"kind": "hero", "x": 500, "y": 900, "scale": 1}


def errs(*items, background="plain"):
    return check_spec({"background": background, "items": list(items)}, half)


def test_good_frame_has_no_errors():
    assert errs(HERO) == []


def test_jpg_background_is_known(tmp_path):
    assert check_spec({"background": "street", "items": []}, half, _library(tmp_path)) == []


def test_unknown_names_are_reported():
    assert errs(dict(HERO, mood="angry")) and errs(HERO, background="moon")
    assert errs({"kind": "prop", "name": "nope", "x": 1, "y": 1})
    assert errs({"kind": "dragon"}) and errs(dict(HERO, arms=["wings", "down"]))


def test_broken_svg_markup_is_reported():
    assert errs({"kind": "svg", "markup": "<g>"})


def test_long_text_does_not_fit_bubble():
    b = {"kind": "bubble", "x": 0, "y": 0, "w": 200, "h": 100, "tip": [100, 200], "lines": ["о" * 60]}
    assert any("не влезает" in e for e in errs(b))


def test_too_many_lines_do_not_fit_bubble():
    b = {"kind": "bubble", "x": 0, "y": 0, "w": 900, "h": 80, "tip": [100, 200], "lines": ["да", "да", "да"]}
    assert any("не влезает" in e for e in errs(b))


def test_board_rows_below_its_edge_are_reported():
    b = {"kind": "board", "x": 0, "y": 0, "w": 900, "h": 220, "title": "Да", "rows": [["а"], ["б"], ["в"]]}
    assert any("не влезает" in e for e in errs(b))


def test_bubble_tip_on_head_is_reported():
    b = {"kind": "bubble", "x": 0, "y": 0, "w": 900, "h": 100, "tip": [500, 570], "lines": ["да"]}
    assert any("голов" in e for e in errs(HERO, b))


def test_figure_off_frame_by_more_than_ten_percent():
    assert errs(dict(HERO, x=-60)) and not errs(dict(HERO, x=160))


def test_checks_look_inside_panels():
    b = {"kind": "bubble", "x": 0, "y": 0, "w": 200, "h": 100, "tip": [100, 200], "lines": ["о" * 60]}
    assert check_spec({"panels": [{"title": "1", "background": "plain", "items": [b]}]}, half)


def _sheet_run(tmp_path, count, missing=()):
    run = tmp_path / "run"
    folder = run / "assets" / "graphics"
    folder.mkdir(parents=True)
    scenes = []
    for i in range(1, count + 1):
        scenes.append({"id": f"1-{i}", "visual": {"type": "drawing", "path": f"assets/graphics/d{i}.png"}})
        if i not in missing:
            Image.new("RGB", (192, 108), "green").save(folder / f"d{i}.png")
    (run / "timeline.json").write_text(json.dumps({"chapters": [{"id": 1, "scenes": scenes}]}), "utf-8")
    return run


def test_sheets_hold_twelve_frames(tmp_path):
    sheets = make_sheets(_sheet_run(tmp_path, 13))
    assert len(sheets) == 2 and all(p.exists() for p in sheets)
    assert sheets[0].parent.name == "sheets"


def test_sheet_labels_scene(tmp_path):
    sheet = make_sheets(_sheet_run(tmp_path, 1))[0]
    box = Image.open(sheet).convert("RGB").crop((0, 0, 100, 40))
    assert box.getcolors(100000) and len(box.getcolors(100000)) > 2


def test_missing_frame_does_not_stop_sheets(tmp_path, capsys):
    make_sheets(_sheet_run(tmp_path, 3, missing=(2,)))
    assert "1-2" in capsys.readouterr().out


@needs_ffmpeg
def test_map_clip_gets_on_the_sheet(tmp_path, make_clip):
    run = _sheet_run(tmp_path, 1)
    tl = json.loads((run / "timeline.json").read_text("utf-8"))
    make_clip(run / "assets/graphics/map.mp4", 1, 320, 180)
    tl["chapters"][0]["scenes"].append({"id": "1-2", "visual": {"type": "map", "path": "assets/graphics/map.mp4"}})
    (run / "timeline.json").write_text(json.dumps(tl), "utf-8")
    assert len(make_sheets(run)) == 1


def test_invalid_svg_never_reaches_chrome(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(drawing, "_run_chrome", lambda svg, out: calls.append(out))
    with pytest.raises(RuntimeError):
        render_png("<svg><g>", tmp_path / "a.png")
    assert calls == []


def test_bad_tunic_colour_is_reported():
    assert errs(dict(HERO, tunic='#123"'))


def test_quote_in_colour_keeps_svg_valid():
    ET.fromstring(compile_svg({"background": "plain", "items": [dict(HERO, tunic='#123"')]}, "Neucha"))


def test_broken_prop_file_is_reported(tmp_path):
    root = _library(tmp_path)
    (root / "props" / "bad.svg").write_text("<g>", "utf-8")
    spec = {"background": "plain", "items": [{"kind": "prop", "name": "bad", "x": 1, "y": 1}]}
    assert check_spec(spec, half, root)


def _digest_library(tmp_path):
    root = _library(tmp_path)
    (root / "props" / "cup.svg").write_text("a", "utf-8")
    (root / "props" / "other.svg").write_text("a", "utf-8")
    return root, {"background": "plain", "items": [{"kind": "prop", "name": "cup", "x": 1, "y": 1}]}


def test_digest_ignores_files_the_frame_does_not_use(tmp_path):
    root, spec = _digest_library(tmp_path)
    first = library_digest(spec, root)
    (root / "props" / "other.svg").write_text("b", "utf-8")
    (root / ".DS_Store").write_text("x", "utf-8")
    (root / "backgrounds.yaml").write_text("x: 1", "utf-8")
    assert library_digest(spec, root) == first


def test_digest_notices_prop_and_background_of_the_frame(tmp_path):
    root, spec = _digest_library(tmp_path)
    first = library_digest(spec, root)
    (root / "props" / "cup.svg").write_text("b", "utf-8")
    second = library_digest(spec, root)
    (root / "backgrounds" / "plain.svg").write_text("<g/>", "utf-8")
    assert len({first, second, library_digest(spec, root)}) == 3


def test_hero_has_long_hair_and_person_has_no_scarf():
    hero = compile_svg({"background": "plain", "items": [{"kind": "hero", "x": 1, "y": 2}]}, "Neucha")
    person = compile_svg({"background": "plain", "items": [{"kind": "person", "x": 1, "y": 2}]}, "Neucha")
    assert drawing.HERO_HAIR in hero and drawing.SCARF not in person


@pytest.mark.parametrize("legs", sorted(drawing.LEGS))
@pytest.mark.parametrize("mood", drawing.MOODS)
def test_every_pose_and_mood_gives_valid_svg(legs, mood):
    item = {"kind": "hero", "x": 1, "y": 2, "legs": legs, "mood": mood, "hat": "crown"}
    ET.fromstring(compile_svg({"background": "plain", "items": [item]}, "Neucha"))


def test_suit_outfit_has_tie_and_no_medieval_belt():
    svg = compile_svg({"background": "plain", "outfit": "suit",
                       "items": [{"kind": "person", "x": 900, "y": 900, "tunic": "#334455"}]}, "Neucha")
    assert 'class="tie"' in svg and drawing.BELT not in svg and "#334455" in svg


def test_hero_in_suit_keeps_scarf_and_drops_pouch():
    svg = compile_svg({"background": "plain", "outfit": "suit", "items": [{"kind": "hero", "x": 900, "y": 900}]}, "Neucha")
    assert drawing.SCARF in svg and 'class="tie"' in svg and "#8a5d34" not in svg


def test_figure_outfit_overrides_frame_outfit():
    svg = compile_svg({"background": "plain", "outfit": "suit",
                       "items": [{"kind": "person", "x": 900, "y": 900, "outfit": "tunic"}]}, "Neucha")
    assert 'class="tie"' not in svg and drawing.BELT in svg


def test_crowd_and_panels_follow_frame_outfit():
    crowd = compile_svg({"background": "plain", "outfit": "suit", "items": [{"kind": "crowd", "rows": 2, "seed": 3}]}, "Neucha")
    panels = compile_svg({"outfit": "suit", "panels": [{"title": "1", "background": "plain",
                          "items": [{"kind": "person", "x": 900, "y": 900}]}]}, "Neucha")
    assert drawing.BELT not in crowd and 'class="tie"' in crowd and 'class="tie"' in panels


@pytest.mark.parametrize("hat", ["fedora", "ushanka"])
def test_modern_hats_give_valid_svg(hat):
    item = {"kind": "person", "x": 900, "y": 900, "hat": hat, "outfit": "suit"}
    ET.fromstring(compile_svg({"background": "plain", "items": [item]}, "Neucha"))
    assert not errs(item)


def test_unknown_outfit_is_reported():
    assert errs(dict(HERO, outfit="toga"))
    assert check_spec({"background": "plain", "outfit": "toga", "items": []}, half)


def test_sheets_for_one_chapter_and_for_fixes(tmp_path):
    run = _sheet_run(tmp_path, 3)
    tl = json.loads((run / "timeline.json").read_text("utf-8"))
    tl["chapters"].append({"id": 2, "scenes": [{"id": "2-1", "visual": {"type": "drawing", "path": "assets/graphics/d1.png"}}]})
    (run / "timeline.json").write_text(json.dumps(tl), "utf-8")
    assert [p.name for p in make_sheets(run, chapter="2")] == ["ch02_01.jpg"]
    assert [p.name for p in make_sheets(run, scenes=["1-2", "2-1"])] == ["fix_01.jpg"]
    with pytest.raises(ValueError):
        make_sheets(run, chapter="7")


def _painted(**over):
    spec = {"painting": {"prompt": "площадь утром", "cast": ["hero"], "refs": []}, "items": []}
    spec.update(over)
    return spec


def test_painting_spec_errors():
    half = lambda text, size: len(text) * size * 0.5
    assert check_spec(_painted(), half) == []
    assert check_spec(_painted(painting={"prompt": "  "}), half)
    assert check_spec(_painted(panels=[{"title": "1", "items": []}]), half)
    assert check_spec(_painted(background="plain"), half)
    assert check_spec(_painted(items=[{"kind": "hero", "x": 500, "y": 900, "scale": 1}]), half)
    assert check_spec(_painted(painting={"prompt": "сцена", "cast": ["a", "b", "c"], "refs": ["d", "e"]}), half)


def test_painting_picture_replaces_background(tmp_path):
    pic = tmp_path / "scene.jpg"
    Image.new("RGB", (64, 36), "#336699").save(pic)
    svg = compile_svg(_painted(), "Neucha", picture=pic)
    assert "data:image/jpeg;base64," in svg and "backgrounds/plain" not in svg
    ET.fromstring(svg)


def test_painting_without_picture_is_clear_error(tmp_path):
    with pytest.raises(ValueError, match="python3 -m tools.paint"):
        compile_svg(_painted(), "Neucha")
    with pytest.raises(ValueError, match="python3 -m tools.paint"):
        compile_svg(_painted(), "Neucha", picture=tmp_path / "нет.jpg")


def _cast_channel(tmp_path, names):
    from tools.cast import add_cast, cast_image

    root = tmp_path / "channels"
    for cid in names:
        add_cast("business", cid, cid.title(), "hero", "описание", root)
        path = cast_image("business", cid, root)
        Image.new("RGB", (300, 500), "gray").save(path)
    return root


def test_cast_sheet_has_every_member(tmp_path):
    from tools.drawing import make_cast_sheet

    root = _cast_channel(tmp_path, ["zhenya", "kostya"])
    one = make_cast_sheet("business", tmp_path / "o1", ["zhenya"], root)
    both = make_cast_sheet("business", tmp_path / "o2", None, root)
    assert both.name == "cast_business.jpg"
    assert Image.open(both).width == 2 * Image.open(one).width
    with pytest.raises(ValueError):
        make_cast_sheet("business", tmp_path / "o3", ["nobody"], root)


def test_screenshot_command_firefox(tmp_path):
    from tools.drawing import screenshot_command
    page, prof = tmp_path / "p.svg", tmp_path / "profile"
    cmd = screenshot_command(Path("/Applications/Firefox.app/Contents/MacOS/firefox"), page, Path("rel/out.png"), 1920, 1080, prof)
    assert "--headless" in cmd and "--profile" in cmd and "--window-size=1920,1080" in cmd
    out = cmd[cmd.index("--screenshot") + 1]
    assert Path(out).is_absolute() and out.endswith("rel/out.png")
    assert "devPixelsPerPx" in (prof / "user.js").read_text("utf-8")


def test_screenshot_command_chrome(tmp_path):
    from tools.drawing import screenshot_command
    cmd = screenshot_command(Path("/x/Google Chrome"), tmp_path / "p.svg", tmp_path / "o.png", 800, 600, tmp_path / "pr")
    assert "--headless=new" in cmd and f"--screenshot={tmp_path / 'o.png'}" in cmd
    assert not (tmp_path / "pr").exists()
