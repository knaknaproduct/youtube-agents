"""Контуры стран Natural Earth (общественное достояние) для карт."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from tools.common import retry
from tools.stock_search import default_fetch

GEO_FILE = Path("assets/geo/ne_50m_admin_0_countries.geojson")
GEO_URL = ("https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/"
           "ne_50m_admin_0_countries.geojson")


def load_countries(path: Path = GEO_FILE) -> dict[str, list]:
    """Имя страны -> внешние контуры её частей (списки точек [долгота, широта])."""
    path = Path(path)
    if not path.exists():
        raise RuntimeError(f"нет файла карты {path}: выполните python3 -m tools.geo --download")
    data = json.loads(path.read_text("utf-8"))
    countries: dict[str, list] = {}
    for feature in data["features"]:
        geometry = feature["geometry"]
        parts = [geometry["coordinates"]] if geometry["type"] == "Polygon" else geometry["coordinates"]
        countries[feature["properties"]["NAME"]] = [part[0] for part in parts]
    return countries


def ring_box(ring: list) -> tuple[float, float, float, float]:
    xs, ys = [p[0] for p in ring], [p[1] for p in ring]
    return min(xs), min(ys), max(xs), max(ys)


def largest_ring(rings: list) -> list:
    """Основная часть страны: заморские территории не должны отдалять карту."""
    def area(ring: list) -> float:
        x0, y0, x1, y1 = ring_box(ring)
        return (x1 - x0) * (y1 - y0)
    return max(rings, key=area)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Данные для карт")
    ap.add_argument("--download", action="store_true", help="скачать контуры стран")
    args = ap.parse_args(argv)
    if not args.download:
        ap.error("укажите --download")
    try:
        data = retry(lambda: default_fetch(GEO_URL), attempts=3, delay_sec=1.0)
    except OSError as e:
        print(f"Не удалось скачать данные карты: {e}", file=sys.stderr)
        return 2
    GEO_FILE.parent.mkdir(parents=True, exist_ok=True)
    GEO_FILE.write_bytes(data)
    print(GEO_FILE)
    return 0


if __name__ == "__main__":
    sys.exit(main())
