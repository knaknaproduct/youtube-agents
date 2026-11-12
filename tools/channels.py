"""Каналы: у каждого своя папка с брендом и стилем."""
from __future__ import annotations

from pathlib import Path

CHANNELS = ("science", "history", "business", "money")
FONT_DIR = Path.home() / "Library" / "Fonts"


def load_style(channel: str, root: Path = Path("channels")) -> dict:
    import yaml  # не наверху: tools.doctor работает и до установки пакетов

    if channel not in CHANNELS:
        raise ValueError(f"неизвестный канал: {channel} (есть: {', '.join(CHANNELS)})")
    return yaml.safe_load((Path(root) / channel / "style.yaml").read_text("utf-8"))
