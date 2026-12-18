from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.schemes import COLUMNS, STATES, SchemeDataError

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "tests" / "sample_schemes.csv"
TODAY = date(2026, 12, 17)

# Expected results written out by hand from tests/sample_schemes.csv.
CENTRAL_ALL = {
    "sample-central-merit", "sample-central-postmatric-sc", "sample-central-postmatric-obc",
    "sample-central-girls-tech", "sample-central-disability", "sample-central-minority",
}
EXTRA = {
    "AS": {"sample-central-northeast"},
    "MN": {"sample-central-northeast"},
    "ML": {"sample-central-northeast"},
    "MH": {"sample-mh-scholar"},
    "KA": {"sample-ka-school"},
    "WB": {"sample-wb-closed"},
    "GJ": {"sample-gj-blank-rules"},
}
WITH_STATE_SCHEMES = {"MH", "KA", "WB", "GJ"}  # JH has only a draft


@pytest.fixture
def client(tmp_path):
    app = create_app(mode="sample", csv_path=SAMPLE, today=lambda: TODAY)
    return TestClient(app)


def test_states_lists_all_36(client):
    data = client.get("/api/states").json()
    assert data["mode"] == "sample"
    assert len(data["states"]) == 36
    assert {s["code"] for s in data["states"]} == set(STATES)


@pytest.mark.parametrize("code", sorted(STATES))
def test_states_counts(client, code):
    row = {s["code"]: s for s in client.get("/api/states").json()["states"]}[code]
    expected = CENTRAL_ALL | EXTRA.get(code, set())
    assert row["scheme_count"] == len(expected)
    assert row["state_schemes_added"] == (code in WITH_STATE_SCHEMES)


@pytest.mark.parametrize("code", sorted(STATES))
def test_each_state_gets_the_right_schemes(client, code):
    data = client.get(f"/api/schemes?state={code}").json()
    assert {s["id"] for s in data["schemes"]} == CENTRAL_ALL | EXTRA.get(code, set())
    assert data["state_name"] == STATES[code][0]
    assert data["state_schemes_added"] == (code in WITH_STATE_SCHEMES)


def test_lowercase_state_code_accepted(client):
    assert client.get("/api/schemes?state=mh").json()["state"] == "MH"


def test_unknown_state(client):
    res = client.get("/api/schemes?state=XX")
    assert res.status_code == 400
    assert "Unknown state code" in res.json()["detail"]


def test_missing_state_param(client):
    assert client.get("/api/schemes").status_code == 422


def test_draft_never_served(client):
    assert client.get("/api/schemes/sample-jh-draft").status_code == 404
    for code in STATES:
        ids = {s["id"] for s in client.get(f"/api/schemes?state={code}").json()["schemes"]}
        assert "sample-jh-draft" not in ids


def test_unknown_scheme(client):
    assert client.get("/api/schemes/nope").status_code == 404


def test_detail_keeps_any_and_blank_apart(client):
    s = client.get("/api/schemes/sample-gj-blank-rules").json()
    assert s["categories"] is None and s["income_max"] is None
    assert s["age_min"] is None and s["age_max"] is None
    assert s["gender"] == "any" and s["marks_min"] == "any"
    m = client.get("/api/schemes/sample-central-merit").json()
    assert m["education"] == ["ug", "pg"] and m["income_max"] == 450000
    assert m["income_min"] == "any"
    assert m["documents"] == ["Income certificate", "Last marksheet", "Admission proof"]
    assert "source_pages" not in m  # page numbers are never shown
    assert m["other_rules"].startswith("Must be in the top 20 percentile")


def test_closed_by_status_and_by_past_deadline(client):
    by_id = {s["id"]: s for s in client.get("/api/schemes?state=KA").json()["schemes"]}
    assert by_id["sample-ka-school"]["availability"] == "closed"  # deadline 2026-11-30 passed
    assert by_id["sample-central-merit"]["availability"] == "open"
    wb = {s["id"]: s for s in client.get("/api/schemes?state=WB").json()["schemes"]}
    assert wb["sample-wb-closed"]["availability"] == "closed"  # status closed


def test_open_schemes_listed_before_closed(client):
    schemes = client.get("/api/schemes?state=KA").json()["schemes"]
    closed = [s["availability"] == "closed" for s in schemes]
    assert closed == sorted(closed)


def test_out_of_date_after_90_days(client):
    by_id = {s["id"]: s for s in client.get("/api/schemes?state=AS").json()["schemes"]}
    assert by_id["sample-central-northeast"]["out_of_date"] is True   # checked 2026-08-01
    assert by_id["sample-central-merit"]["out_of_date"] is False      # checked 2026-12-01


@pytest.mark.parametrize("checked, stale", [("2026-09-18", False), ("2026-09-17", True)])
def test_out_of_date_boundary(tmp_path, checked, stale):
    # 2026-09-18 is exactly 90 days before TODAY; one day earlier is out of date.
    text = SAMPLE.read_text(encoding="utf-8").replace("2026-12-01,PA", f"{checked},PA")
    p = tmp_path / "s.csv"
    p.write_text(text, encoding="utf-8")
    c = TestClient(create_app(mode="sample", csv_path=p,
                              today=lambda: TODAY))
    assert c.get("/api/schemes/sample-central-merit").json()["out_of_date"] is stale


def test_upcoming(tmp_path):
    text = SAMPLE.read_text(encoding="utf-8").replace("2026-10-01,2027-01-31", "2027-01-05,2027-01-31")
    p = tmp_path / "s.csv"
    p.write_text(text, encoding="utf-8")
    c = TestClient(create_app(mode="sample", csv_path=p,
                              today=lambda: TODAY))
    assert c.get("/api/schemes/sample-central-merit").json()["availability"] == "upcoming"


def test_real_mode_with_empty_dataset(tmp_path):
    empty = tmp_path / "empty.csv"
    empty.write_text(",".join(COLUMNS) + "\n", encoding="utf-8")
    c = TestClient(create_app(mode="real", csv_path=empty, today=lambda: TODAY))
    data = c.get("/api/states").json()
    assert data["mode"] == "real"
    assert all(s["scheme_count"] == 0 for s in data["states"])
    assert c.get("/api/schemes?state=MH").json()["schemes"] == []


def test_bad_csv_stops_startup(tmp_path):
    p = tmp_path / "s.csv"
    p.write_text(SAMPLE.read_text(encoding="utf-8").replace(",450000,", ',"4,50,000",'),
                 encoding="utf-8")
    with pytest.raises(SchemeDataError):
        create_app(mode="sample", csv_path=p)


def test_bad_mode():
    with pytest.raises(SystemExit):
        create_app(mode="demo")


def test_page_and_security_headers(client):
    res = client.get("/")
    assert res.status_code == 200
    assert "Scheme Finder India" in res.text
    assert "not a government website" in res.text
    assert "default-src 'self'" in res.headers["content-security-policy"]
    assert res.headers["x-content-type-options"] == "nosniff"


# Two profiles for a lower income limit, like the Karnataka Fee Reimbursement band
# (">= Rs. 2.5 lakhs to <=Rs. 10 lakhs"). The real KA row is a draft, so an invented,
# verified SAMPLE row with the same band is used here; every other rule is "any".
KA_BAND = {c: "" for c in COLUMNS} | {
    "id": "sample-ka-income-band", "name": "SAMPLE KA Income Band", "department": "SAMPLE Dept",
    "level": "state", "states": "KA", "summary": "s", "benefit": "b",
    "education": "any", "categories": "any", "gender": "any",
    "income_min": "250000", "income_max": "1000000", "age_min": "any", "age_max": "any",
    "marks_min": "any", "disability": "any", "minority": "any",
    "official_url": "https://example.org/ka", "last_checked": "2026-12-01", "checked_by": "PA",
    "status": "verified",
}


@pytest.mark.parametrize("income, expected", [
    (249999, "not_match"),     # profile: just below Rs. 2.5 lakh
    (250000, "likely_match"),  # profile: exactly Rs. 2.5 lakh (the lower limit is inclusive)
])
def test_income_min_profiles(tmp_path, income, expected):
    p = tmp_path / "ka.csv"
    p.write_text(",".join(COLUMNS) + "\n" + ",".join(KA_BAND[c] for c in COLUMNS) + "\n", encoding="utf-8")
    c = TestClient(create_app(mode="sample", csv_path=p, today=lambda: TODAY))
    groups = c.post("/api/match", json={"state": "KA", "details": {"income": income}}).json()["groups"]
    found = {g: [s["id"] for s in items] for g, items in groups.items()}
    assert found[expected] == ["sample-ka-income-band"]


# ---------------------------------------------------------------- SHOW_DRAFTS review setting

def test_drafts_hidden_by_default(client):
    ids = {s["id"] for s in client.get("/api/schemes?state=JH").json()["schemes"]}
    assert "sample-jh-draft" not in ids
    assert client.get("/api/schemes/sample-jh-draft").status_code == 404


@pytest.mark.parametrize("env, shown", [("1", True), ("0", False), ("", False), ("yes", False)])
def test_show_drafts_setting_from_env(monkeypatch, env, shown):
    monkeypatch.setenv("SHOW_DRAFTS", env)
    c = TestClient(create_app(mode="sample", csv_path=SAMPLE, today=lambda: TODAY))
    ids = {s["id"] for s in c.get("/api/schemes?state=JH").json()["schemes"]}
    assert ("sample-jh-draft" in ids) == shown


def test_shown_drafts_carry_their_status():
    c = TestClient(create_app(mode="sample", csv_path=SAMPLE, today=lambda: TODAY, show_drafts=True))
    by_id = {s["id"]: s for s in c.get("/api/schemes?state=JH").json()["schemes"]}
    assert by_id["sample-jh-draft"]["status"] == "draft"
    assert all(s["status"] == "verified" for i, s in by_id.items() if i != "sample-jh-draft")
    d = c.get("/api/schemes/sample-jh-draft").json()
    assert d["status"] == "draft"
    assert d["out_of_date"] is False  # a draft has no check date


def test_shown_drafts_are_never_sent_to_the_chat():
    c = TestClient(create_app(mode="sample", csv_path=SAMPLE, today=lambda: TODAY, show_drafts=True))
    r = c.post("/api/chat", json={"state": "JH", "question": "Who can apply?", "scheme_id": "sample-jh-draft"})
    assert r.status_code == 404
