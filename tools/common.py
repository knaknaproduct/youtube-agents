"""Общие функции для инструментов."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Callable, TypeVar

import yaml

T = TypeVar("T")

VALID_STATES = ("done", "failed", "waiting_human")


def load_config(path: str = "config.yaml") -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def effective_config(config: dict, tl: dict) -> dict:
    """Настройки запуска: формат из timeline.json заменяет свои значения."""
    name = tl.get("format")
    if not name:
        return config
    formats = config.get("formats") or {}
    if name not in formats:
        raise ValueError(f"неизвестный формат: {name}")
    return {**config, **formats[name]}


def effective_style(style: dict, config: dict) -> dict:
    return {**style, **(config.get("style") or {})}


def retry(fn: Callable[[], T], attempts: int = 3, delay_sec: float = 1.0,
          no_retry: tuple = ()) -> T:
    """Вызывает fn до `attempts` раз; после последней неудачи бросает её ошибку.
    Ошибки типов из `no_retry` бросаются сразу, без повторов."""
    for i in range(attempts):
        try:
            return fn()
        except no_retry:
            raise
        except Exception:
            if i == attempts - 1:
                raise
            time.sleep(delay_sec)
    raise ValueError("attempts must be >= 1")


def write_status(run_dir: Path, stage: str, state: str, detail: str = "") -> None:
    if state not in VALID_STATES:
        raise ValueError(f"invalid state: {state}")
    path = Path(run_dir) / "status.json"
    data = json.loads(path.read_text("utf-8")) if path.exists() else {}
    data[stage] = {"state": state, "detail": detail}
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")


def load_timeline(run_dir: Path) -> dict:
    return json.loads((Path(run_dir) / "timeline.json").read_text("utf-8"))


def save_timeline(run_dir: Path, tl: dict) -> None:
    (Path(run_dir) / "timeline.json").write_text(
        json.dumps(tl, ensure_ascii=False, indent=2), "utf-8"
    )


def iter_scenes(tl: dict) -> list[dict]:
    """Сцены всех глав по порядку: те же объекты, правки попадают в timeline."""
    return [sc for ch in tl.get("chapters") or [] for sc in ch.get("scenes") or []]


def find_scene(tl: dict, scene_id: str) -> dict:
    scenes = iter_scenes(tl)
    for sc in scenes:
        if sc.get("id") == scene_id:
            return sc
    ids = ", ".join(str(sc.get("id")) for sc in scenes)
    raise RuntimeError(f"В timeline.json нет сцены {scene_id} (есть: {ids})")
