from pathlib import Path

import pytest

from tools.geo import largest_ring, load_countries, ring_box

GEO = Path("fixtures/geo_sample.geojson")


def test_load_countries_reads_polygon_and_multipolygon():
    countries = load_countries(GEO)
    assert set(countries) == {"Italy", "France"}
    assert len(countries["Italy"]) == 1 and len(countries["France"]) == 2


def test_largest_ring_skips_overseas_territory():
    assert ring_box(largest_ring(load_countries(GEO)["France"])) == (-5, 42, 8, 51)


def test_missing_geo_file_tells_what_to_run(tmp_path):
    with pytest.raises(RuntimeError, match="tools.geo --download"):
        load_countries(tmp_path / "нет.geojson")
