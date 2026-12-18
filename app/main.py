"""FastAPI server: scheme endpoints and the static page.

Run with:  uvicorn app.main:app --reload
"""

from __future__ import annotations

import base64
import hashlib
import os
import re
from datetime import date, timedelta
from pathlib import Path
from typing import Callable, Literal, Optional

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from app.matching import RESULT_ORDER, Details, availability, match
from app.rag import Chat, ChatError
from app.schemes import ALL, CATEGORIES, EDUCATION, GENDERS, STATES, Percentile, Scheme, load_schemes

ROOT = Path(__file__).resolve().parent.parent
CSV_FILES = {
    "real": ROOT / "data" / "schemes.csv",
    "sample": ROOT / "tests" / "sample_schemes.csv",
}
STATIC = ROOT / "static"
MAP_SVG = STATIC / "india_map.svg"
MAP_SLOT = "<!-- MAP -->"
OUT_OF_DATE_AFTER = timedelta(days=90)


def csp(style_hashes: list[str] = ()) -> str:
    styles = " ".join(["'self'", *style_hashes])
    return (
        f"default-src 'self'; script-src 'self'; style-src {styles}; img-src 'self' data:; "
        "object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
    )


def render_page(svg_path: Path = MAP_SVG) -> tuple[str, str]:
    """Return the page with the map SVG inline, and its Content-Security-Policy.

    The SVG is inserted exactly as it is in the file. Its own <style> block is
    allowed by hash, so no other inline style can run.
    """
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    hashes = []
    svg = ""
    if svg_path.exists():
        svg = svg_path.read_text(encoding="utf-8")
        svg = svg[svg.index("<svg"):]  # drop any XML declaration before the root
        for block in re.findall(r"<style[^>]*>(.*?)</style>", svg, re.S):
            digest = hashlib.sha256(block.encode("utf-8")).digest()
            hashes.append(f"'sha256-{base64.b64encode(digest).decode()}'")
    return page.replace(MAP_SLOT, svg), csp(hashes)


def _rule(value):
    """any -> "any", blank -> null, lists -> arrays, numbers unchanged."""
    return list(value) if isinstance(value, tuple) else value


class DetailsIn(BaseModel):
    """Every field is optional. Unknown fields (a name, a phone number) are rejected."""
    model_config = ConfigDict(extra="forbid")
    education: Optional[Literal[EDUCATION]] = None  # type: ignore[valid-type]
    category: Optional[Literal[CATEGORIES]] = None  # type: ignore[valid-type]
    gender: Optional[Literal[GENDERS]] = None  # type: ignore[valid-type]
    income: Optional[int] = Field(None, ge=0, le=1_000_000_000)
    age: Optional[int] = Field(None, ge=0, le=100)
    marks: Optional[float] = Field(None, ge=0, le=100)
    disability: Optional[bool] = None
    minority: Optional[bool] = None


class MatchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    state: str
    details: DetailsIn = DetailsIn()


class ChatIn(BaseModel):
    """Only the state, an optional scheme and the question. The details form is
    never accepted here, so it cannot reach the AI."""
    model_config = ConfigDict(extra="forbid")
    state: str
    scheme_id: Optional[str] = Field(None, max_length=100)
    question: str = Field(min_length=1, max_length=500)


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
        "availability": availability(s, today),
        "last_checked": _iso(s.last_checked),
        "out_of_date": s.last_checked is not None and today - s.last_checked > OUT_OF_DATE_AFTER,
        "status": s.status,
    }


def scheme_detail(s: Scheme, today: date) -> dict:
    return scheme_summary(s, today) | {
        "benefit": s.benefit,
        "categories": _rule(s.categories),
        "gender": _rule(s.gender),
        "income_min": s.income_min,
        "income_max": s.income_max,
        "age_min": s.age_min,
        "age_max": s.age_max,
        "marks_min": {"percentile": int(s.marks_min)} if isinstance(s.marks_min, Percentile) else s.marks_min,
        "disability": s.disability,
        "minority": s.minority,
        "other_rules": s.other_rules,
        "documents": list(s.documents),
        "academic_year": s.academic_year,
        "official_url": s.official_url,
        "pdf_file": s.pdf_file,  # source_pages stays in the CSV but is not shown
        "checked_by": s.checked_by,
    }


def _sort_key(s: Scheme, today: date):
    closed = availability(s, today) == "closed"
    return (closed, s.level != "central", s.deadline or date.max, s.name)


def create_app(
    mode: str | None = None,
    csv_path: Path | None = None,
    today: Callable[[], date] = date.today,
    chat: Chat | None = None,
    show_drafts: bool | None = None,
) -> FastAPI:
    load_dotenv(ROOT / ".env")
    mode = mode or os.getenv("APP_MODE", "real")
    if mode not in CSV_FILES:
        raise SystemExit(f"APP_MODE must be 'real' or 'sample', not '{mode}'.")
    csv_path = csv_path or CSV_FILES[mode]

    if show_drafts is None:  # review setting: SHOW_DRAFTS=1 lists drafts with a "Draft" badge
        show_drafts = os.getenv("SHOW_DRAFTS", "0").strip() == "1"
    schemes = load_schemes(csv_path, include_drafts=show_drafts)  # raises SchemeDataError on any bad row
    by_id = {s.id: s for s in schemes}
    chat = chat or Chat()  # the AI client and the index are opened on the first question

    app = FastAPI(title="Scheme Finder India", docs_url=None, redoc_url=None)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("Content-Security-Policy", csp())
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
        return {"mode": mode, "chat_mode": chat.mode, "states": rows}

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

    @app.post("/api/match")
    def match_details(body: MatchIn):
        # The details are used for this answer only: never stored or logged.
        code = check_state(body.state)
        t = today()
        groups = match(for_state(code), Details(**body.details.model_dump()), t)
        return {
            "mode": mode,
            "state": code,
            "state_name": STATES[code][0],
            "state_schemes_added": any(s.level == "state" for s in for_state(code)),
            "groups": {
                name: [
                    scheme_summary(r.scheme, t) | {
                        "result": r.result,
                        "reasons": [x.as_dict() for x in r.reasons],
                        "other_rules": r.scheme.other_rules,
                    }
                    for r in groups[name]
                ]
                for name in RESULT_ORDER
            },
        }

    @app.post("/api/chat")
    def ask(body: ChatIn):
        # The question is used for this answer only: never stored or logged.
        code = check_state(body.state)
        question = body.question.strip()
        if not question:
            raise HTTPException(400, "Type a question first.")
        verified = [s for s in for_state(code) if s.status == "verified"]
        if body.scheme_id and body.scheme_id not in {s.id for s in verified}:
            raise HTTPException(404, "That scheme can't be asked about for this state.")
        try:
            result = chat.ask(question, verified, body.scheme_id)
        except ChatError as e:
            raise HTTPException(e.status, e.message) from None
        return {"state": code} | result

    @app.get("/api/schemes/{scheme_id}")
    def scheme(scheme_id: str):
        s = by_id.get(scheme_id)
        if s is None:
            raise HTTPException(404, "No published scheme has this id.")
        return scheme_detail(s, today())

    @app.get("/", response_class=HTMLResponse)
    @app.get("/index.html", response_class=HTMLResponse)
    def page():
        html, policy = render_page()
        return HTMLResponse(html, headers={"Content-Security-Policy": policy})

    app.mount("/", StaticFiles(directory=STATIC), name="static")
    return app


app = create_app()
