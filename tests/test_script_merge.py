import json

import pytest

from tools.common import load_timeline, save_timeline
from tools.graphics import set_visual
from tools.script_merge import main, merge_chapters


def _chapter(n, text="Реплика", query="galaxy"):
    return {"id": n, "title": f"Глава {n}", "scenes": [
        {"id": f"{n}-1", "voiceover": text, "on_screen": "Факт", "visual": {"type": "stock", "query": query}}]}


def _write(run, *chapters):
    folder = run / "script"
    folder.mkdir(exist_ok=True)
    for ch in chapters:
        (folder / f"{ch['id']:02d}.json").write_text(json.dumps(ch, ensure_ascii=False), "utf-8")


def test_merge_orders_chapters_and_sets_fields(tmp_path):
    _write(tmp_path, _chapter(2), _chapter(1))
    merge_chapters(tmp_path, "science", 1200)
    tl = load_timeline(tmp_path)
    assert [c["id"] for c in tl["chapters"]] == [1, 2]
    assert tl["channel"] == "science" and tl["target_sec"] == 1200 and tl["music"] == []


def test_merge_writes_readable_script(tmp_path):
    _write(tmp_path, _chapter(1, "Звёзды рождаются в облаках"))
    merge_chapters(tmp_path, "science", 1200)
    text = (tmp_path / "script.md").read_text("utf-8")
    assert "## Глава 1: Глава 1" in text and "Звёзды рождаются в облаках" in text


def test_merge_keeps_chosen_visual_and_music_when_query_is_same(tmp_path):
    _write(tmp_path, _chapter(1))
    merge_chapters(tmp_path, "science", 1200)
    tl = load_timeline(tmp_path)
    tl["music"] = [{"file": "a.mp3", "from_chapter": 1}]
    tl["chapters"][0]["scenes"][0]["visual"].update(path="assets/clips/a.mp4", license="x")
    tl["chapters"][0]["scenes"][0]["audio"] = {"sec": 2, "text_hash": "h"}
    tl["chapters"][0]["start"] = 0
    save_timeline(tmp_path, tl)
    _write(tmp_path, _chapter(1, "Новый текст"))
    merge_chapters(tmp_path, "science", 1200)
    tl = load_timeline(tmp_path)
    scene = tl["chapters"][0]["scenes"][0]
    assert scene["visual"]["path"] == "assets/clips/a.mp4" and scene["audio"]["text_hash"] == "h"
    assert scene["voiceover"] == "Новый текст" and tl["music"][0]["file"] == "a.mp3"
    assert "start" not in tl["chapters"][0]


def test_merge_drops_visual_when_query_changes(tmp_path):
    _write(tmp_path, _chapter(1))
    merge_chapters(tmp_path, "science", 1200)
    tl = load_timeline(tmp_path)
    tl["chapters"][0]["scenes"][0]["visual"]["path"] = "assets/clips/a.mp4"
    save_timeline(tmp_path, tl)
    _write(tmp_path, _chapter(1, query="black hole"))
    merge_chapters(tmp_path, "science", 1200)
    assert "path" not in load_timeline(tmp_path)["chapters"][0]["scenes"][0]["visual"]


def test_merge_names_broken_file(tmp_path):
    (tmp_path / "script").mkdir()
    (tmp_path / "script" / "03.json").write_text("{", "utf-8")
    with pytest.raises(RuntimeError, match="03.json"):
        merge_chapters(tmp_path, "science", 1200)


def test_merge_without_chapters_fails(tmp_path):
    with pytest.raises(RuntimeError, match="нет глав"):
        merge_chapters(tmp_path, "science", 1200)


def test_no_format_field_without_format(tmp_path):
    _write(tmp_path, _chapter(1))
    assert "format" not in merge_chapters(tmp_path, "history", 1200)


def test_format_is_written(tmp_path):
    _write(tmp_path, _chapter(1))
    assert merge_chapters(tmp_path, "history", 1200, "stickman-joke")["format"] == "stickman-joke"


def test_second_merge_keeps_format_and_drawing(tmp_path):
    _write(tmp_path, _chapter(1, query="герой"))
    merge_chapters(tmp_path, "history", 1200, "stickman-joke")
    tl = load_timeline(tmp_path)
    tl["chapters"][0]["scenes"][0]["visual"] = {"type": "drawing", "query": "герой", "spec": {"background": "wall"}}
    save_timeline(tmp_path, tl)
    again = merge_chapters(tmp_path, "history", 1200)
    assert again["format"] == "stickman-joke"
    assert again["chapters"][0]["scenes"][0]["visual"]["spec"] == {"background": "wall"}


def test_merge_keeps_drawing_assigned_through_set_visual(tmp_path):
    _write(tmp_path, _chapter(1, query="герой"))
    merge_chapters(tmp_path, "history", 1200, "stickman-joke")
    set_visual(tmp_path, "1-1", "drawing", {"background": "wall"})
    again = merge_chapters(tmp_path, "history", 1200)
    assert again["chapters"][0]["scenes"][0]["visual"]["spec"] == {"background": "wall"}


def test_cli_rejects_unknown_format(tmp_path, capsys):
    _write(tmp_path, _chapter(1))
    assert main(["--run", str(tmp_path), "--channel", "history", "--format", "stickman-jok"]) == 2
    assert "stickman-jok" in capsys.readouterr().err
    assert not (tmp_path / "timeline.json").exists()
