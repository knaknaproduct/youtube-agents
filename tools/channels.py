"""Каналы: у каждого своя папка с брендом и стилем."""
from __future__ import annotations

from pathlib import Path

import yaml

CHANNELS = ("science", "history", "business")


def load_style(channel: str, root: Path = Path("channels")) -> dict:
    if channel not in CHANNELS:
        raise ValueError(f"неизвестный канал: {channel} (есть: {', '.join(CHANNELS)})")
    return yaml.safe_load((Path(root) / channel / "style.yaml").read_text("utf-8"))
