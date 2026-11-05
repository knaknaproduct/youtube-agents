"""Чтение ключей из .env без внешних зависимостей (нужно и tools.doctor до установки пакетов)."""
from __future__ import annotations

from pathlib import Path


def read_dotenv_key(name: str, path: str | Path = ".env") -> str:
    path = Path(path)
    if not path.is_file():
        return ""
    for line in path.read_text("utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        if key.strip() == name:
            return value.strip().strip("'\"")
    return ""
