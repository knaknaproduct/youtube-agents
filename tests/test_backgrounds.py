"""Фоны от нейросети: заказ, размер и запись в библиотеку."""
import io

import pytest
import yaml
from PIL import Image

from tools.backgrounds import generate_background


def _picture(size=(1344, 768)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, "green").save(out, "JPEG")
    return out.getvalue()


class Fetch:
    def __init__(self):
        self.prompts = []

    def __call__(self, prompt):
        self.prompts.append(prompt)
        return _picture()


def test_background_is_saved_full_frame(tmp_path):
    path = generate_background("market", "улица", root=tmp_path, fetch=Fetch())
    assert path == tmp_path / "backgrounds" / "market.jpg"
    assert Image.open(path).size == (1920, 1080)


def test_prompt_gets_common_style_and_ban_on_people_and_text(tmp_path):
    fetch = Fetch()
    generate_background("market", "medieval street", root=tmp_path, fetch=fetch)
    assert "medieval street" in fetch.prompts[0]
    assert "ink outlines" in fetch.prompts[0] and "no people" in fetch.prompts[0] and "no text" in fetch.prompts[0]


def test_record_is_written_to_the_list(tmp_path):
    generate_background("market", "улица", root=tmp_path, fetch=Fetch())
    generate_background("hall", "зал", root=tmp_path, fetch=Fetch())
    data = yaml.safe_load((tmp_path / "backgrounds.yaml").read_text("utf-8"))
    assert data["market"]["prompt"] == "улица" and data["hall"]["prompt"] == "зал"
    assert data["market"]["model"] and data["market"]["date"]


def test_existing_background_is_kept_without_force(tmp_path):
    fetch = Fetch()
    generate_background("market", "улица", root=tmp_path, fetch=fetch)
    generate_background("market", "другая улица", root=tmp_path, fetch=fetch)
    assert len(fetch.prompts) == 1


def test_force_replaces_background(tmp_path):
    fetch = Fetch()
    generate_background("market", "улица", root=tmp_path, fetch=fetch)
    generate_background("market", "другая улица", force=True, root=tmp_path, fetch=fetch)
    assert len(fetch.prompts) == 2


def test_failed_request_leaves_no_file(tmp_path):
    def broken(prompt):
        raise RuntimeError("норма кончилась")

    with pytest.raises(RuntimeError):
        generate_background("market", "улица", root=tmp_path, fetch=broken)
    assert not (tmp_path / "backgrounds" / "market.jpg").exists()


def test_broken_picture_leaves_no_file(tmp_path):
    with pytest.raises(RuntimeError):
        generate_background("market", "улица", root=tmp_path, fetch=lambda p: b"not a picture")
    assert not (tmp_path / "backgrounds" / "market.jpg").exists()


@pytest.mark.parametrize("name", ["../evil", "a/b", "", "Улица"])
def test_unsafe_name_is_rejected(tmp_path, name):
    with pytest.raises(ValueError):
        generate_background(name, "улица", root=tmp_path, fetch=Fetch())
