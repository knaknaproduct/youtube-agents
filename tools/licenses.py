"""Music license records parsed from assets/music/LICENSES.md (pure module)."""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path, PurePosixPath

from tools.common import iter_scenes

COLUMNS = ["file", "source", "url", "license", "attribution_required", "downloaded", "screenshot"]
_SEP_CELL = re.compile(r"^:?-+:?$")
_TRUE = {"yes", "да", "true", "1"}
_FALSE = {"no", "нет", "false", "0"}


def _nfc(name: str) -> str:
    """macOS может хранить имена файлов в NFD (й = и + ˘): сравниваем в NFC."""
    return unicodedata.normalize("NFC", name)


def _parse_bool(value: str, where: str) -> bool:
    v = value.strip().lower()
    if v in _TRUE:
        return True
    if v in _FALSE:
        return False
    raise ValueError(f"{where}: attribution_required должно быть yes/да или no/нет, найдено {value!r}")


def parse_licenses(md_path: Path) -> dict[str, dict]:
    records: dict[str, dict] = {}
    for lineno, line in enumerate(Path(md_path).read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line.startswith("|"):
            continue
        body = line[1:]
        if body.endswith("|") and not body.endswith("\\|"):
            body = body[:-1]
        cells = [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", body)]
        if all(_SEP_CELL.match(c) for c in cells if c) and any(cells):
            continue
        if any("EXAMPLE" in c for c in cells):
            continue
        if cells[0].lower() == "file":
            continue
        where = f"{md_path}:{lineno}"
        if len(cells) != len(COLUMNS):
            raise ValueError(
                f"{where}: ожидалось {len(COLUMNS)} колонок, найдено {len(cells)} "
                "(символ '|' внутри ячейки пишите как \\|)"
            )
        rec = dict(zip(COLUMNS, cells))
        for req in ("file", "url", "license"):
            if not rec[req]:
                raise ValueError(f"{where}: пустое поле '{req}'")
        rec["attribution_required"] = _parse_bool(rec["attribution_required"], where)
        rec["file"] = _nfc(rec["file"])
        records[rec["file"]] = rec
    return records


def _tracks(tl: dict) -> list[str]:
    """Имена файлов треков ролика без повторов, в порядке появления."""
    names = [_nfc(PurePosixPath(m["file"].replace("\\", "/")).name)
             for m in tl.get("music") or [] if m.get("file")]
    return list(dict.fromkeys(names))


def check_music(tl: dict, records: dict) -> list[str]:
    return [f"Музыка '{name}': нет записи в assets/music/LICENSES.md — добавьте лицензию и скриншот"
            for name in _tracks(tl) if name not in records]


def _no_credit_needed(license_name: str) -> bool:
    """Общественное достояние и CC0 не требуют указывать автора: иначе описание вылезает за 5000 символов."""
    name = license_name.lower()
    return "public domain" in name or "cc0" in name


def attribution_lines(tl: dict, records: dict, refs: dict | None = None) -> list[str]:
    """Строки для описания. Авторы стока не нужны: лицензия Pixabay этого не требует,
    а сотня строк не поместится в описание YouTube."""
    lines = []
    for name in _tracks(tl):
        rec = records.get(name)
        if rec and rec.get("attribution_required"):
            lines.append(f"Music: {name} ({rec['source']}, {rec['url']})")
    for sc in iter_scenes(tl):
        v = sc.get("visual") or {}
        if v.get("type") == "archive" and v.get("attribution") and not _no_credit_needed(v.get("license", "")):
            lines.append(f"{v['attribution']}, {v['source']}, {v['license']} ({v['url']})")
    for ref in (refs or {}).values():
        if not _no_credit_needed(ref.get("license", "")):
            who = ref.get("attribution") or ref["source"]
            lines.append(f"{who}, {ref['source']}, {ref['license']} ({ref['url']})")
    return list(dict.fromkeys(lines))
