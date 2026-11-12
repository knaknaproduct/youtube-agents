from pathlib import Path

import pytest

from tools.channels import CHANNELS, load_style


def test_load_style_has_required_keys():
    style = load_style("science")
    assert style["font"] == "Exo 2 ExtraBold" and style["font_file"] == "Exo2ExtraBold-Static.ttf"
    assert {"accent", "background", "text", "muted"} <= set(style)


def test_load_style_unknown_channel():
    with pytest.raises(ValueError, match="cooking"):
        load_style("cooking")


@pytest.mark.parametrize("channel", CHANNELS)
def test_channels_have_brand_and_style(channel):
    assert Path("channels", channel, "brand.md").read_text("utf-8").strip()
    assert load_style(channel)["accent"]


def test_channels_look_different():
    assert len({load_style(c)["accent"] for c in CHANNELS}) == len(CHANNELS)
