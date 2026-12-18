"""Build the landing page's globe data from the Natural Earth countries shapefile.

    python -m tools.build_world

Reads the Natural Earth 1:10m "Admin 0 - Countries" shapefile, India's point of
view edition (public domain, added by hand to static/ne_10m_admin_0_countries_ind/),
and writes static/world.json: every country's outline, simplified so the page
loads quickly. India keeps more detail than the rest because it is the part the
student clicks.

Only the Python standard library is used: the .shp and .dbf formats are simple
enough to read with struct. Run it again only if the shapefile is replaced.
"""

from __future__ import annotations

import argparse
import json
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "static" / "ne_10m_admin_0_countries_ind" / "ne_10m_admin_0_countries_ind"
OUT = ROOT / "static" / "world.json"

FOCUS = "IND"
TOLERANCE = 0.12        # degrees; outlines of other countries
FOCUS_TOLERANCE = 0.02  # degrees; India
MIN_AREA = 0.06         # square degrees; smaller islands are left out
FOCUS_MIN_AREA = 0.0005


def read_dbf(path: Path) -> list[dict[str, str]]:
    data = path.read_bytes()
    count, header_len, record_len = struct.unpack("<IHH", data[4:12])
    fields = []
    offset = 32
    while data[offset] != 0x0D:
        name = data[offset:offset + 11].split(b"\0")[0].decode("ascii")
        fields.append((name, data[offset + 16]))
        offset += 32
    rows = []
    for i in range(count):
        pos = header_len + i * record_len + 1  # skip the deletion flag
        row = {}
        for name, length in fields:
            row[name] = data[pos:pos + length].decode("utf-8", "replace").strip()
            pos += length
        rows.append(row)
    return rows


def read_shp(path: Path) -> list[list[list[tuple[float, float]]]]:
    """Return each record's rings as lists of (lon, lat)."""
    data = path.read_bytes()
    shapes = []
    pos = 100  # the file header
    while pos < len(data):
        _, words = struct.unpack(">ii", data[pos:pos + 8])
        content = data[pos + 8:pos + 8 + words * 2]
        pos += 8 + words * 2
        (shape_type,) = struct.unpack("<i", content[:4])
        if shape_type == 0:  # a null shape
            shapes.append([])
            continue
        if shape_type not in (5, 15, 25):  # polygon, polygonZ, polygonM
            raise ValueError(f"Expected polygons, found shape type {shape_type}")
        num_parts, num_points = struct.unpack("<ii", content[36:44])
        parts = list(struct.unpack(f"<{num_parts}i", content[44:44 + 4 * num_parts]))
        start = 44 + 4 * num_parts
        flat = struct.unpack(f"<{2 * num_points}d", content[start:start + 16 * num_points])
        points = list(zip(flat[0::2], flat[1::2]))
        bounds = parts + [num_points]
        shapes.append([points[bounds[i]:bounds[i + 1]] for i in range(num_parts)])
    return shapes


def area(ring: list[tuple[float, float]]) -> float:
    return abs(sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]))) / 2


def simplify(ring: list[tuple[float, float]], tolerance: float) -> list[tuple[float, float]]:
    """Douglas-Peucker, without recursion so long coastlines cannot overflow the stack."""
    if len(ring) < 4:
        return ring
    keep = [False] * len(ring)
    keep[0] = keep[-1] = True
    stack = [(0, len(ring) - 1)]
    while stack:
        first, last = stack.pop()
        (x0, y0), (x1, y1) = ring[first], ring[last]
        dx, dy = x1 - x0, y1 - y0
        length = (dx * dx + dy * dy) ** 0.5
        worst, worst_i = 0.0, None
        for i in range(first + 1, last):
            px, py = ring[i]
            if length:
                d = abs(dy * px - dx * py + x1 * y0 - y1 * x0) / length
            else:
                d = ((px - x0) ** 2 + (py - y0) ** 2) ** 0.5
            if d > worst:
                worst, worst_i = d, i
        if worst_i is not None and worst > tolerance:
            keep[worst_i] = True
            stack += [(first, worst_i), (worst_i, last)]
    return [p for p, k in zip(ring, keep) if k]


def build(source: Path) -> dict:
    rows = read_dbf(source.with_suffix(".dbf"))
    shapes = read_shp(source.with_suffix(".shp"))
    if len(rows) != len(shapes):
        raise ValueError(f"{len(rows)} table rows but {len(shapes)} shapes")
    countries = []
    for row, rings in zip(rows, shapes):
        code = row["ADM0_A3"]
        focus = code == FOCUS
        tolerance = FOCUS_TOLERANCE if focus else TOLERANCE
        digits = 3 if focus else 2
        kept = []
        for ring in rings:
            if area(ring) < (FOCUS_MIN_AREA if focus else MIN_AREA):
                continue
            small = simplify(ring, tolerance)
            if len(small) < 4:
                continue
            kept.append([v for x, y in small for v in (round(x, digits), round(y, digits))])
        if kept:
            countries.append({"id": code, "name": row["NAME"], "rings": kept})
    if not any(c["id"] == FOCUS for c in countries):
        raise ValueError("India (IND) is not in the shapefile")
    return {
        "source": "Natural Earth 1:10m Admin 0 Countries, India's point of view, "
                  "version " + (source.parent / (source.name + ".VERSION.txt")).read_text().strip()
                  + ". Public domain. Simplified for this page.",
        "countries": countries,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", type=Path, default=SOURCE, help="shapefile path without the extension")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    world = build(args.source)
    args.out.write_text(json.dumps(world, separators=(",", ":")), encoding="utf-8")
    points = sum(len(r) // 2 for c in world["countries"] for r in c["rings"])
    print(f"Wrote {args.out.relative_to(ROOT)}: {len(world['countries'])} countries, "
          f"{points} points, {args.out.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
