"""Map conversion tests. They use small invented squares, never a map of India."""

import json
import re

from app.mapdata import build_map
from app.schemes import STATES


def square(lon, lat, size=1.0):
    return [[[lon, lat], [lon + size, lat], [lon + size, lat + size], [lon, lat + size], [lon, lat]]]


def feature(props, coords, kind="Polygon"):
    return {"type": "Feature", "properties": props, "geometry": {"type": kind, "coordinates": coords}}


def write(tmp_path, features):
    p = tmp_path / "map.geojson"
    p.write_text(json.dumps({"type": "FeatureCollection", "features": features}), encoding="utf-8")
    return p


def grid(names, key="ST_NM"):
    return [feature({key: n}, square(70 + (i % 6) * 2, 10 + (i // 6) * 2)) for i, n in enumerate(names)]


def test_missing_file(tmp_path):
    data = build_map(tmp_path / "india_states.geojson")
    assert data["available"] is False
    assert "missing" in data["message"]


def test_invalid_json(tmp_path):
    p = tmp_path / "m.geojson"
    p.write_text("{not json", encoding="utf-8")
    assert "not valid GeoJSON" in build_map(p)["message"]


def test_all_36_names_match(tmp_path):
    data = build_map(write(tmp_path, grid([name for name, _ in STATES.values()])))
    assert data["available"] is True
    assert {s["code"] for s in data["shapes"]} == set(STATES)
    assert data["missing"] == [] and data["unmatched"] == []


def test_aliases_and_other_name_keys(tmp_path):
    names = ["Orissa", "Andaman & Nicobar Island", "NCT of Delhi", "Pondicherry", "Uttaranchal",
             "Jammu & Kashmir"]
    data = build_map(write(tmp_path, grid(names, key="NAME_1")))
    assert {s["code"] for s in data["shapes"]} == {"OD", "AN", "DL", "PY", "UK", "JK"}


def test_old_split_territory_is_joined(tmp_path):
    data = build_map(write(tmp_path, grid(["Dadra and Nagar Haveli", "Daman and Diu"])))
    shapes = data["shapes"]
    assert [s["code"] for s in shapes] == ["DH"]
    assert shapes[0]["d"].count("M") == 2


def test_unmatched_and_missing_are_reported(tmp_path):
    data = build_map(write(tmp_path, grid(["Maharashtra", "Atlantis"])))
    assert data["unmatched"] == ["Atlantis"]
    assert "LA" in data["missing"] and "JK" in data["missing"]
    assert len(data["missing"]) == 35


def test_multipolygon(tmp_path):
    f = feature({"ST_NM": "Lakshadweep"}, [square(72, 10, .2), square(73, 11, .2)], "MultiPolygon")
    data = build_map(write(tmp_path, [f]))
    assert data["shapes"][0]["d"].count("M") == 2


def test_path_contains_only_numbers_and_commands(tmp_path):
    data = build_map(write(tmp_path, grid(["Goa", "Kerala"])))
    for s in data["shapes"]:
        assert re.fullmatch(r"(M[\d. L]+Z)+", s["d"])


def test_projected_coordinates_rejected(tmp_path):
    f = feature({"ST_NM": "Goa"}, square(500000, 1700000, 1000))
    assert "not longitude and latitude" in build_map(write(tmp_path, [f]))["message"]


def test_no_recognised_names(tmp_path):
    assert "No state or territory names" in build_map(write(tmp_path, grid(["Nowhere"])))["message"]
