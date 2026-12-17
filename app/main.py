"""FastAPI server: scheme endpoints and the static page.

Run with:  uvicorn app.main:app --reload
"""

from __future__ import annotations

import os
from datetime import date, timedelta
from pathlib import Path
from typing import Callable

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.staticfiles import StaticFiles

from app.mapdata import build_map
from app.schemes import ALL, STATES, Scheme, load_schemes

ROOT = Path(__file__).resolve().parent.parent
CSV_FILES = {
    "real": ROOT / "data" / "schemes.csv",
    "sample": ROOT / "tests" / "sample_schemes.csv",
}
DEFAULT_MAP = ROOT / "data" / "india_states.geojson"
OUT_OF_DATE_AFTER = timedelta(days=90)

CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
)


def _rule(value):
    """any -> "any", blank -> null, lists -> arrays, numbers unchanged."""
    return list(value) if isinstance(value, tuple) else value


def _availability(s: Scheme, today: date) -> str:
    if s.status == "closed" or (s.deadline and s.deadline < today):
        return "closed"
    if s.opens and s.opens > today:
        return "upcoming"
    return "open"


def _iso(d: date | None) -> str | None:
    return d.isoformat() if d else None


def scheme_summary(s: Scheme, today: date) -> dict:
    return {
        "id": s.id,
        "group": s.group,
        "name": s.name,
        "department": s.department,
        "level": s.level,
        "states": s.states if s.states == ALL else list(s.states),
        "summary": s.summary,
        "education": _rule(s.education),
        "opens": _iso(s.opens),
        "deadline": _iso(s.deadline),
        "availability": _availability(s, today),
        "last_checked": _iso(s.last_checked),
        "out_of_date": today - s.last_checked > OUT_OF_DATE_AFTER,
    }


def scheme_detail(s: Scheme, today: date) -> dict:
    return scheme_summary(s, today) | {
        "benefit": s.benefit,
        "categories": _rule(s.categories),
        "gender": _rule(s.gender),
        "income_max": s.income_max,
        "age_min": s.age_min,
        "age_max": s.age_max,
        "marks_min": s.marks_min,
        "disability": s.disability,
        "minority": s.minority,
        "other_rules": s.other_rules,
        "documents": list(s.documents),
        "academic_year": s.academic_year,
        "official_url": s.official_url,
        "pdf_file": s.pdf_file,
        "source_pages": list(s.source_pages),
        "checked_by": s.checked_by,
        "status": s.status,
    }


def _sort_key(s: Scheme, today: date):
    closed = _availability(s, today) == "closed"
    return (closed, s.level != "central", s.deadline or date.max, s.name)


def create_app(
    mode: str | None = None,
    csv_path: Path | None = None,
    map_path: Path | None = None,
    today: Callable[[], date] = date.today,
) -> FastAPI:
    load_dotenv(ROOT / ".env")
    mode = mode or os.getenv("APP_MODE", "real")
    if mode not in CSV_FILES:
        raise SystemExit(f"APP_MODE must be 'real' or 'sample', not '{mode}'.")
    csv_path = csv_path or CSV_FILES[mode]
    map_path = map_path or Path(os.getenv("MAP_FILE") or DEFAULT_MAP)

    schemes = load_schemes(csv_path)  # raises SchemeDataError on any bad row
    by_id = {s.id: s for s in schemes}
    map_cache: dict = {}

    app = FastAPI(title="Scheme Finder India", docs_url=None, redoc_url=None)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    def for_state(code: str) -> list[Scheme]:
        return [s for s in schemes if s.covers_state(code)]

    def check_state(code: str) -> str:
        code = code.strip().upper()
        if code not in STATES:
            raise HTTPException(400, f"Unknown state code '{code}'.")
        return code

    @app.get("/api/states")
    def states():
        rows = []
        for code, (name, kind) in sorted(STATES.items(), key=lambda kv: kv[1][0]):
            mine = for_state(code)
            n_state = sum(1 for s in mine if s.level == "state")
            rows.append({
                "code": code, "name": name, "kind": kind,
                "scheme_count": len(mine),
                "central_count": len(mine) - n_state,
                "state_count": n_state,
                "state_schemes_added": n_state > 0,
            })
        return {"mode": mode, "states": rows}

    @app.get("/api/schemes")
    def schemes_for_state(state: str):
        code = check_state(state)
        t = today()
        mine = sorted(for_state(code), key=lambda s: _sort_key(s, t))
        return {
            "mode": mode,
            "state": code,
            "state_name": STATES[code][0],
            "state_schemes_added": any(s.level == "state" for s in mine),
            "schemes": [scheme_summary(s, t) for s in mine],
        }

    @app.get("/api/schemes/{scheme_id}")
    def scheme(scheme_id: str):
        s = by_id.get(scheme_id)
        if s is None:
            raise HTTPException(404, "No published scheme has this id.")
        return scheme_detail(s, today())

    @app.get("/api/map")
    def map_shapes():
        if "data" not in map_cache or not map_cache["data"]["available"]:
            map_cache["data"] = build_map(map_path)  # retry until the file exists
        return map_cache["data"]

    app.mount("/", StaticFiles(directory=ROOT / "static", html=True), name="static")
    return app


app = create_app()
