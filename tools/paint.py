"""Рисованные кадры: сцену рисует нейросеть, текст поверх кладёт tools.drawing."""
from __future__ import annotations

from pathlib import Path


def paint_path(run_dir: Path, scene_id: str) -> Path:
    """Где лежит нарисованная картинка сцены."""
    return Path(run_dir) / "assets" / "images" / "paint" / f"{scene_id}.jpg"
