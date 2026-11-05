"""Рисунки стикмена: описание кадра превращается в SVG."""
import xml.etree.ElementTree as ET

import pytest

from tools.drawing import compile_svg, library_digest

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
    p.write_text("a", "utf-8")
    first = library_digest(tmp_path)
    p.write_text("b", "utf-8")
    assert library_digest(tmp_path) != first
