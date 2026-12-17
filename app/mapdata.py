"""Turn data/india_states.geojson into SVG paths for the clickable map.

This only re-projects the coordinates in the file; it never adds, moves or
simplifies a border. Each shape is matched to a state code by its name.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

from app.schemes import STATES

WIDTH = 1000  # SVG viewBox width; height follows the file's proportions

# Property names that commonly hold the state or territory name.
NAME_KEYS = (
    "ST_NM", "st_nm", "STATE", "State", "state", "STATE_NAME", "State_Name",
    "st_name", "NAME_1", "name", "NAME", "Name",
)


def _norm(name: str) -> str:
    return re.sub(r"[^a-z]", "", name.lower().replace("&", "and"))


# Older or differently spelt names found in common files.
ALIASES = {
    "orissa": "OD",
    "uttaranchal": "UK",
    "pondicherry": "PY",
    "nctofdelhi": "DL",
    "delhinct": "DL",
    "telengana": "TG",
    "andamanandnicobar": "AN",
    "andamanandnicobarisland": "AN",
    "dadraandnagarhaveli": "DH",
    "damananddiu": "DH",
    "dadranagarhaveli": "DH",
    "dadraandnagarhavelianddamananddiu": "DH",
    "thedadraandnagarhavelianddamananddiu": "DH",
    "jammuandkashmirut": "JK",
}
NAME_TO_CODE = {_norm(name): code for code, (name, _) in STATES.items()} | ALIASES


def _feature_code(props: dict) -> tuple[str | None, str]:
    """Return (code or None, the name found) for a feature's properties."""
    first_name = ""
    for key in NAME_KEYS:
        value = props.get(key)
        if isinstance(value, str) and value.strip():
            first_name = first_name or value.strip()
            code = NAME_TO_CODE.get(_norm(value))
            if code:
                return code, value.strip()
    return None, first_name or "(no name)"


def _polygons(geometry: dict | None):
    """Yield each polygon (a list of rings) in a geometry."""
    if not geometry:
        return
    kind = geometry.get("type")
    if kind == "Polygon":
        yield geometry["coordinates"]
    elif kind == "MultiPolygon":
        yield from geometry["coordinates"]
    elif kind == "GeometryCollection":
        for g in geometry.get("geometries", []):
            yield from _polygons(g)


def _unavailable(message: str) -> dict:
    return {"available": False, "message": message}


def build_map(path: Path) -> dict:
    if not path.exists():
        return _unavailable(
            f"The map file {path.name} is missing from the data folder, so only "
            "the state list is shown. Add the checked Survey of India map file to "
            "show the map."
        )
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        features = data["features"] if data.get("type") == "FeatureCollection" else [data]
    except (ValueError, KeyError, AttributeError):
        return _unavailable(f"The map file {path.name} is not valid GeoJSON.")

    shapes: dict[str, list] = {}
    unmatched: list[str] = []
    for f in features:
        code, name = _feature_code(f.get("properties") or {})
        polys = list(_polygons(f.get("geometry")))
        if not polys:
            continue
        if code is None:
            unmatched.append(name)
        else:
            shapes.setdefault(code, []).extend(polys)

    points = [pt for polys in shapes.values() for poly in polys for ring in poly for pt in ring]
    if not points:
        return _unavailable(f"No state or territory names were recognised in {path.name}.")
    lons = [p[0] for p in points]
    lats = [p[1] for p in points]
    min_lon, max_lon, min_lat, max_lat = min(lons), max(lons), min(lats), max(lats)
    if not (60 <= min_lon and max_lon <= 100 and 0 <= min_lat and max_lat <= 40):
        return _unavailable(
            f"The coordinates in {path.name} are not longitude and latitude (WGS84). "
            "Convert the file to WGS84 GeoJSON."
        )

    # Equirectangular projection, scaled at the middle latitude.
    kx = math.cos(math.radians((min_lat + max_lat) / 2))
    scale = WIDTH / ((max_lon - min_lon) * kx)
    height = round((max_lat - min_lat) * scale, 1)

    def ring_path(ring) -> str:
        out, last = [], None
        for lon, lat, *_ in ring:
            pt = (round((lon - min_lon) * kx * scale, 1), round((max_lat - lat) * scale, 1))
            if pt != last:
                out.append(f"{pt[0]:g} {pt[1]:g}")
                last = pt
        return "M" + "L".join(out) + "Z" if len(out) >= 3 else ""

    result = []
    for code in sorted(shapes, key=lambda c: STATES[c][0]):
        d = "".join(ring_path(ring) for poly in shapes[code] for ring in poly)
        result.append({"code": code, "name": STATES[code][0], "d": d})

    return {
        "available": True,
        "viewBox": f"0 0 {WIDTH} {height:g}",
        "shapes": result,
        "unmatched": sorted(set(unmatched)),
        "missing": sorted(c for c in STATES if c not in shapes),
    }
