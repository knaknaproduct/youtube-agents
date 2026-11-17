"""Формат line-story: кадры-мультфильмы линией."""
from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from tests.helpers import needs_ffmpeg
from tools import line
from tools.drawing import chrome_path
from tools.probe import clip_duration
from tools.validate import allowed_visuals

needs_chrome = pytest.mark.skipif(chrome_path() is None, reason="нет Chrome")

VO = "Зарплата пришла. И сразу разошлась: аренда, кредит, продукты."
SPEC = {
    "title": [{"text": "ЗАРПЛАТА|ПРИШЛА"}, {"at": "сразу", "text": "И СРАЗУ|РАЗОШЛАСЬ"}],
    "items": [
        {"id": "me", "kind": "figure", "x": 520, "mood": "smile", "label": "ТЫ", "wear": ["tie"]},
        {"id": "pay", "kind": "note", "lines": ["зарплата", "60 000"], "attach": "me:right", "at": 0.3},
        {"id": "rent", "kind": "sign", "text": "аренда", "x": 1150, "y": 330, "at": "аренда"},
        {"id": "pie", "kind": "pie", "x": 1600, "y": 760, "share": 0, "at": "сразу"},
        {"id": "home", "kind": "prop", "name": "house", "x": 1300, "y": 900},
    ],
    "actions": [
        {"at": 0.2, "target": "me", "arms": [22, 80]},
        {"at": "кредит", "target": "pie", "share": 0.75},
        {"at": "продукты", "target": "me", "mood": "shock", "jump": True},
        {"at": "продукты", "target": "pay", "attach": "", "y": 840},
    ],
}


def test_word_time_follows_its_place_in_the_line():
    assert line.resolve_at(1.5, VO, 6) == 1.5
    assert line.resolve_at(None, VO, 6) == 0
    assert line.resolve_at("Зарплата", VO, 6) == 0
    assert 0 < line.resolve_at("кредит", VO, 6) < line.resolve_at("продукты", VO, 6) < 6
    with pytest.raises(ValueError):
        line.resolve_at("ипотека", VO, 6)


def test_good_spec_passes():
    assert line.check_line_spec(SPEC, VO) == []


@pytest.mark.parametrize("patch, word", [
    ({"items": [{"kind": "rocket"}]}, "неизвестный вид"),
    ({"actions": [{"target": "nobody"}]}, "нет детали"),
    ({"actions": [{"target": "me", "fly": 1}]}, "неизвестные поля"),
    ({"actions": [{"target": "me", "at": "ипотека", "mood": "sad"}]}, "ипотека"),
    ({"title": "ОЧЕНЬ ДЛИННЫЙ ЗАГОЛОВОК КОТОРЫЙ НЕ ВЛЕЗАЕТ НИКАК В ОДНУ СТРОКУ КАДРА"}, "не помещается"),
    ({"items": [{"id": "x", "kind": "prop", "name": "nothing"}]}, "нет предмета"),
])
def test_bad_spec_is_reported(patch, word):
    spec = {**SPEC, **patch}
    if "items" in patch and patch["items"][0].get("kind") != "prop":
        spec["actions"] = []
    if "items" in patch and patch["items"][0].get("kind") == "prop":
        spec["items"] = SPEC["items"] + patch["items"]
    assert any(word in e for e in line.check_line_spec(spec, VO))


def test_arm_starts_at_body_edge_without_gap():
    """Края руки начинаются на контуре тела: стык с плечом без шва в любой позе."""
    _, poly, _, _ = line.body_shape()
    for angle in (22, 80, 138):  # при 13° рука прижата и идёт вдоль бока
        d = line.arm_path(1, angle)
        x, y = (float(v) for v in d.split("M ")[1].split(" L")[0].split(","))
        assert min(_dist((x, y), a, b) for a, b in zip(poly, poly[1:] + poly[:1])) < 3


def _dist(p, a, b):
    (px, py), (ax, ay), (bx, by) = p, a, b
    dx, dy = bx - ax, by - ay
    u = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / ((dx * dx + dy * dy) or 1)))
    return ((px - ax - u * dx) ** 2 + (py - ay - u * dy) ** 2) ** 0.5


def test_frames_are_valid_svg_and_change_only_with_actions():
    times = line.event_times(SPEC, VO, 6.0)
    first, second = line.frame_svg(SPEC, 1.0, times), line.frame_svg(SPEC, 1.0 + 1 / line.FPS, times)
    ET.fromstring(first)
    late = line.frame_svg(SPEC, 5.9, times)
    assert "РАЗОШЛАСЬ" in late and "РАЗОШЛАСЬ" not in first
    state = line.scene_state(SPEC, 5.9, times)
    assert state["pie"]["share"] == pytest.approx(0.75, abs=0.01)
    assert state["me"]["mood"] == "shock" and state["pay"]["attach"] == ""
    assert line.scene_state(SPEC, 1.0, times)["me"]["arms"][1] == pytest.approx(80, abs=1)
    still = [line.frame_svg(SPEC, 1.5 + k / line.FPS, times) for k in range(3)]
    assert len(set(still)) <= 2  # без действий кадр не меняется, кроме моргания
    assert first and second


def test_line_format_allows_line_frames():
    assert allowed_visuals({"line": True, "graphics": True})[0] == "line"
    assert "line" not in allowed_visuals({"graphics": True})


@needs_chrome
@needs_ffmpeg
def test_scene_clip_has_scene_length(tmp_path):
    out = line.render_scene(SPEC, VO, 2.0, tmp_path / "s.mp4")
    assert clip_duration(out) == pytest.approx(2.0, abs=0.05)


def test_set_drawings_gives_line_type_in_line_format(tmp_path, monkeypatch):
    from tools import graphics
    tl = {"channel": "money", "format": "line-story", "chapters": [
        {"id": "1", "title": "Глава", "scenes": [{"id": "1-1", "voiceover": VO, "visual": {"type": "drawing", "query": "q"}}]}]}
    (tmp_path / "timeline.json").write_text(json.dumps(tl, ensure_ascii=False), "utf-8")
    specs = tmp_path / "assets" / "graphics" / "specs"
    specs.mkdir(parents=True)
    (specs / "1-1.json").write_text(json.dumps(SPEC, ensure_ascii=False), "utf-8")
    done, missing = graphics.set_drawings(tmp_path, "1")
    saved = json.loads((tmp_path / "timeline.json").read_text("utf-8"))
    assert done == ["1-1"] and not missing
    assert saved["chapters"][0]["scenes"][0]["visual"]["type"] == "line"


def test_props_are_valid_svg():
    for path in Path("assets/line/props").glob("*.svg"):
        ET.fromstring(path.read_text("utf-8"))
