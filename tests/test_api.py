from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.schemes import STATES, SchemeDataError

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
    app = create_app(mode="sample", csv_path=SAMPLE,
                     map_path=tmp_path / "no-map.geojson", today=lambda: TODAY)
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
    assert m["documents"] == ["Income certificate", "Last marksheet", "Admission proof"]
    assert m["source_pages"] == [2, 3]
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
    c = TestClient(create_app(mode="sample", csv_path=p, map_path=tmp_path / "x",
                              today=lambda: TODAY))
    assert c.get("/api/schemes/sample-central-merit").json()["out_of_date"] is stale


def test_upcoming(tmp_path):
    text = SAMPLE.read_text(encoding="utf-8").replace("2026-10-01,2027-01-31", "2027-01-05,2027-01-31")
    p = tmp_path / "s.csv"
    p.write_text(text, encoding="utf-8")
    c = TestClient(create_app(mode="sample", csv_path=p, map_path=tmp_path / "x",
                              today=lambda: TODAY))
    assert c.get("/api/schemes/sample-central-merit").json()["availability"] == "upcoming"


def test_real_mode_with_empty_dataset(tmp_path):
    c = TestClient(create_app(mode="real", map_path=tmp_path / "x", today=lambda: TODAY))
    data = c.get("/api/states").json()
    assert data["mode"] == "real"
    assert all(s["scheme_count"] == 0 for s in data["states"])
    assert c.get("/api/schemes?state=MH").json()["schemes"] == []


def test_bad_csv_stops_startup(tmp_path):
    p = tmp_path / "s.csv"
    p.write_text(SAMPLE.read_text(encoding="utf-8").replace(",450000,", ',"4,50,000",'),
                 encoding="utf-8")
    with pytest.raises(SchemeDataError):
        create_app(mode="sample", csv_path=p, map_path=tmp_path / "x")


def test_bad_mode():
    with pytest.raises(SystemExit):
        create_app(mode="demo")


def test_missing_map_is_reported(client):
    data = client.get("/api/map").json()
    assert data["available"] is False
    assert "missing" in data["message"]


def test_page_and_security_headers(client):
    res = client.get("/")
    assert res.status_code == 200
    assert "Scheme Finder India" in res.text
    assert "not a government website" in res.text
    assert "default-src 'self'" in res.headers["content-security-policy"]
    assert res.headers["x-content-type-options"] == "nosniff"
