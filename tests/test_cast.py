"""Тесты библиотеки героев канала."""
import datetime

import pytest
import yaml

from tools import cast


def test_add_cast_writes_pending_record(tmp_path):
    rec = cast.add_cast("history", "zhenya", "Женя", "hero", "рыжий школьник", root=tmp_path)
    assert rec["pending"] is True
    assert rec["created"] == datetime.date.today().isoformat()
    raw = (tmp_path / "history" / "cast" / "cast.yaml").read_text("utf-8")
    assert "Женя" in raw
    data = cast.load_cast("history", tmp_path)
    assert data["zhenya"]["name"] == "Женя"
    assert data["zhenya"]["role"] == "hero"
    assert data["zhenya"]["pending"] is True
    assert not list((tmp_path / "history" / "cast").glob("*.part"))


def test_add_cast_rejects_bad_id_role_and_duplicate(tmp_path):
    with pytest.raises(ValueError):
        cast.add_cast("history", "Bad Id", "А", "hero", "д", root=tmp_path)
    with pytest.raises(ValueError):
        cast.add_cast("history", "ok", "А", "villain", "д", root=tmp_path)
    cast.add_cast("history", "ok", "А", "host", "д", root=tmp_path)
    with pytest.raises(ValueError):
        cast.add_cast("history", "ok", "Б", "host", "д", root=tmp_path)


def test_mark_drawn_clears_pending(tmp_path):
    cast.add_cast("science", "prof", "Профессор", "host", "в очках", root=tmp_path)
    cast.mark_drawn("science", "prof", "flux", 42, root=tmp_path)
    rec = cast.load_cast("science", tmp_path)["prof"]
    assert "pending" not in rec or rec["pending"] is False
    assert rec["engine"] == "flux"
    assert rec["seed"] == 42
    with pytest.raises(ValueError):
        cast.mark_drawn("science", "nobody", "flux", 1, root=tmp_path)


def test_cast_image_path(tmp_path):
    assert cast.cast_image("business", "boss", tmp_path) == tmp_path / "business" / "cast" / "boss.jpg"


def test_load_cast_without_file_is_empty(tmp_path):
    assert cast.load_cast("history", tmp_path) == {}


def test_unknown_channel_is_error(tmp_path):
    with pytest.raises(ValueError):
        cast.load_cast("nope", tmp_path)
    with pytest.raises(ValueError):
        cast.add_cast("nope", "a", "А", "hero", "д", root=tmp_path)
