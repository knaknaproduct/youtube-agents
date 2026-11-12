"""Герои канала: канон персонажей в channels/<канал>/cast/ (cast.yaml и <id>.jpg)."""
from __future__ import annotations

import datetime
import re
from pathlib import Path

from tools.channels import CHANNELS

CAST_DIR = "cast"
ROLES = ("hero", "host")
_ID = re.compile(r"[a-z0-9_]+")


def _dir(channel: str, root: Path) -> Path:
    if channel not in CHANNELS:
        raise ValueError(f"неизвестный канал: {channel} (есть: {', '.join(CHANNELS)})")
    return Path(root) / channel / CAST_DIR


def load_cast(channel: str, root: Path = Path("channels")) -> dict:
    import yaml  # не наверху: tools.doctor работает и до установки пакетов

    path = _dir(channel, root) / "cast.yaml"
    if not path.exists():
        return {}
    return yaml.safe_load(path.read_text("utf-8")) or {}


def cast_image(channel: str, cid: str, root: Path = Path("channels")) -> Path:
    return _dir(channel, root) / f"{cid}.jpg"


def _save(channel: str, data: dict, root: Path) -> None:
    import yaml

    folder = _dir(channel, root)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "cast.yaml"
    part = folder / "cast.yaml.part"
    part.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=True), "utf-8")
    part.replace(path)


def add_cast(channel: str, cid: str, name: str, role: str, description: str,
             root: Path = Path("channels")) -> dict:
    if not _ID.fullmatch(cid):
        raise ValueError(f"id героя только из a-z, 0-9 и _: {cid!r}")
    if role not in ROLES:
        raise ValueError(f"роль героя одна из {', '.join(ROLES)}: {role!r}")
    data = load_cast(channel, root)
    if cid in data:
        raise ValueError(f"герой {cid} уже есть в канале {channel}")
    rec = {"name": name, "role": role, "description": description,
           "created": datetime.date.today().isoformat(), "pending": True}
    data[cid] = rec
    _save(channel, data, root)
    return rec


def mark_drawn(channel: str, cid: str, engine: str, seed: int,
               root: Path = Path("channels")) -> None:
    data = load_cast(channel, root)
    if cid not in data:
        raise ValueError(f"героя {cid} нет в канале {channel}")
    rec = data[cid]
    rec.pop("pending", None)
    rec["engine"] = engine
    rec["seed"] = seed
    _save(channel, data, root)


def mark_pending(channel: str, cid: str, root: Path = Path("channels")) -> None:
    """Героя надо нарисовать заново; старая картинка лежит, пока не придёт новая."""
    data = load_cast(channel, root)
    if cid not in data:
        raise ValueError(f"героя {cid} нет в канале {channel}")
    data[cid]["pending"] = True
    _save(channel, data, root)
