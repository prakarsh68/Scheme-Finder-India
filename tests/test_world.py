"""The landing page's globe data (static/world.json) and the tool that builds it."""

import json
from pathlib import Path

import pytest

from tools import build_world

ROOT = Path(__file__).resolve().parent.parent
WORLD = ROOT / "static" / "world.json"


def load():
    return json.loads(WORLD.read_text(encoding="utf-8"))


def test_world_file_has_india_and_names_its_source():
    world = load()
    assert "Natural Earth" in world["source"] and "public domain" in world["source"].lower()
    ids = [c["id"] for c in world["countries"]]
    assert ids.count("IND") == 1
    assert len(ids) > 150


def test_coordinates_are_longitude_latitude_pairs():
    for country in load()["countries"]:
        for ring in country["rings"]:
            assert len(ring) % 2 == 0 and len(ring) >= 8
            assert all(-180 <= x <= 180 for x in ring[0::2])
            assert all(-90 <= y <= 90 for y in ring[1::2])


def test_india_sits_where_india_is():
    india = next(c for c in load()["countries"] if c["id"] == "IND")
    main = max(india["rings"], key=len)
    lons, lats = main[0::2], main[1::2]
    assert 68 < min(lons) and max(lons) < 98
    assert 6 < min(lats) and max(lats) < 38


def test_world_file_stays_small_enough_to_load_quickly():
    assert WORLD.stat().st_size < 600_000


def test_simplify_keeps_the_ends_and_drops_points_on_a_straight_line():
    line = [(0.0, 0.0), (1.0, 0.001), (2.0, 0.0), (3.0, 5.0), (4.0, 0.0)]
    assert build_world.simplify(line, 0.1) == [(0.0, 0.0), (2.0, 0.0), (3.0, 5.0), (4.0, 0.0)]


@pytest.mark.skipif(not build_world.SOURCE.with_suffix(".shp").exists(), reason="shapefile not present")
def test_build_matches_the_committed_file():
    assert build_world.build(build_world.SOURCE) == load()


def test_page_loads_the_globe_and_credits_it():
    page = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    assert 'id="globe"' in page and "Natural Earth" in page
    script = (ROOT / "static" / "globe.js").read_text(encoding="utf-8")
    assert "innerHTML" not in script
