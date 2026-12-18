"""Matching rules (spec section 4): every rule at its limit, one step either side,
skipped, "any" and blank."""

import logging
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.matching import Details, check, match, rupees
from app.schemes import ANY, COLUMNS, Scheme

ROOT = Path(__file__).resolve().parent.parent
TODAY = date(2026, 12, 17)

# A scheme where every rule is "any". Tests set one rule at a time.
OPEN = Scheme(
    line=2, id="sample-x", group="sample-x", name="SAMPLE X", department="SAMPLE Dept",
    level="central", states="ALL", summary="s", benefit="b",
    education=ANY, categories=ANY, gender=ANY, income_min=ANY, income_max=ANY, age_min=ANY, age_max=ANY,
    marks_min=ANY, disability=ANY, minority=ANY, other_rules="", documents=(),
    opens=None, deadline=date(2027, 1, 31), academic_year="2026-27",
    official_url="https://example.org/x", pdf_file="", source_pages=(),
    last_checked=date(2026, 12, 1), checked_by="PA", status="verified",
)


def outcome(rule, scheme_changes, **details):
    r = check(replace(OPEN, **scheme_changes), Details(**details))
    reason = next(x for x in r.reasons if x.rule == rule)
    return reason.outcome, reason, r.result


# ------------------------------------------------------------ numeric rules

@pytest.mark.parametrize("income, expected", [
    (250000, "pass"),      # at the limit
    (249999, "pass"),      # one below
    (250001, "fail"),      # one above
    (0, "pass"),
    (None, "unknown"),     # skipped
])
def test_income(income, expected):
    assert outcome("income", {"income_max": 250000}, income=income)[0] == expected


def test_income_any_passes_even_if_skipped():
    o, reason, _ = outcome("income", {"income_max": ANY})
    assert o == "pass" and reason.is_any


def test_income_blank_is_unknown_even_with_income():
    o, reason, _ = outcome("income", {"income_max": None}, income=100)
    assert o == "unknown" and "official page" in reason.text


# income_min (lower limit), e.g. a scheme for incomes from 2.5 lakh to 10 lakh
@pytest.mark.parametrize("income, expected", [
    (249999, "fail"),      # one below the lower limit
    (250000, "pass"),      # exactly at the lower limit: inclusive
    (1000000, "pass"),     # exactly at the upper limit
    (1000001, "fail"),     # one above the upper limit
    (None, "unknown"),     # skipped
])
def test_income_between_two_limits(income, expected):
    assert outcome("income", {"income_min": 250000, "income_max": 1000000}, income=income)[0] == expected


def test_income_below_minimum_says_so():
    o, reason, result = outcome("income", {"income_min": 250000, "income_max": 1000000}, income=249999)
    assert result == "not_match" and "below the minimum of ₹2,50,000" in reason.text
    assert reason.columns == ("income_min", "income_max")


def test_income_min_only():
    assert outcome("income", {"income_min": 250000}, income=300000)[0] == "pass"
    assert outcome("income", {"income_min": 250000}, income=200000)[0] == "fail"


def test_income_min_blank_is_unknown_not_any():
    o, reason, result = outcome("income", {"income_min": None, "income_max": 1000000}, income=300000)
    assert o == "unknown" and result == "need_details" and "Lowest income" in reason.text
    # but income above the known upper limit still fails
    assert outcome("income", {"income_min": None, "income_max": 1000000}, income=1000001)[0] == "fail"


def test_income_min_any_keeps_the_old_wording():
    o, reason, _ = outcome("income", {"income_min": ANY, "income_max": 250000}, income=100000)
    assert o == "pass" and reason.text == "Family income ₹1,00,000 is within the limit of ₹2,50,000."


@pytest.mark.parametrize("age, expected", [
    (13, "pass"), (12, "fail"), (14, "pass"),   # minimum 13
    (17, "pass"), (18, "fail"), (16, "pass"),   # maximum 17
    (None, "unknown"),
])
def test_age_both_limits_inclusive(age, expected):
    assert outcome("age", {"age_min": 13, "age_max": 17}, age=age)[0] == expected


@pytest.mark.parametrize("age, expected", [(18, "pass"), (17, "fail"), (99, "pass"), (None, "unknown")])
def test_age_minimum_only(age, expected):
    assert outcome("age", {"age_min": 18, "age_max": ANY}, age=age)[0] == expected


@pytest.mark.parametrize("age, expected", [(30, "pass"), (31, "fail"), (0, "pass")])
def test_age_maximum_only(age, expected):
    assert outcome("age", {"age_min": ANY, "age_max": 30}, age=age)[0] == expected


def test_age_any_passes_when_skipped():
    o, reason, _ = outcome("age", {})
    assert o == "pass" and reason.is_any


@pytest.mark.parametrize("changes, age, expected", [
    ({"age_min": None, "age_max": 17}, 15, "unknown"),  # blank minimum, max met
    ({"age_min": None, "age_max": 17}, 18, "fail"),     # blank minimum, but max broken
    ({"age_min": 13, "age_max": None}, 12, "fail"),     # blank maximum, but min broken
    ({"age_min": 13, "age_max": None}, 40, "unknown"),  # blank maximum, min met
    ({"age_min": None, "age_max": None}, 20, "unknown"),
    ({"age_min": None, "age_max": ANY}, 20, "unknown"),  # blank never means no limit
])
def test_age_blank_bound_is_unknown_not_no_limit(changes, age, expected):
    assert outcome("age", changes, age=age)[0] == expected


@pytest.mark.parametrize("marks, expected", [
    (60, "pass"), (59, "fail"), (61, "pass"), (59.99, "fail"), (100, "pass"), (None, "unknown"),
])
def test_marks(marks, expected):
    assert outcome("marks", {"marks_min": 60.0}, marks=marks)[0] == expected


def test_marks_any_and_blank():
    assert outcome("marks", {"marks_min": ANY})[0] == "pass"
    assert outcome("marks", {"marks_min": None}, marks=90)[0] == "unknown"


# --------------------------------------------------------------- list rules

@pytest.mark.parametrize("rule, column, field, allowed, inside, outside", [
    ("education", "education", "education", ("ug", "pg"), "ug", "diploma"),
    ("category", "categories", "category", ("sc", "st"), "st", "obc"),
    ("gender", "gender", "gender", ("female",), "female", "male"),
])
def test_list_rules(rule, column, field, allowed, inside, outside):
    assert outcome(rule, {column: allowed}, **{field: inside})[0] == "pass"
    assert outcome(rule, {column: allowed}, **{field: outside})[0] == "fail"
    assert outcome(rule, {column: allowed})[0] == "unknown"                       # skipped
    assert outcome(rule, {column: ANY}, **{field: outside})[0] == "pass"          # any
    assert outcome(rule, {column: ANY})[0] == "pass"                              # any, skipped
    assert outcome(rule, {column: None}, **{field: inside})[0] == "unknown"       # blank


def test_list_reason_names_the_allowed_values():
    _, reason, _ = outcome("education", {"education": ("class_9_10",)}, education="ug")
    assert reason.text == "Only for: Class 9 and 10. You chose Undergraduate."


# ------------------------------------------------------------- group rules

@pytest.mark.parametrize("rule", ["disability", "minority"])
def test_group_rules(rule):
    assert outcome(rule, {rule: "required"}, **{rule: True})[0] == "pass"
    assert outcome(rule, {rule: "required"}, **{rule: False})[0] == "fail"
    assert outcome(rule, {rule: "required"})[0] == "unknown"
    assert outcome(rule, {rule: ANY}, **{rule: False})[0] == "pass"
    assert outcome(rule, {rule: ANY}, **{rule: True})[0] == "pass"
    assert outcome(rule, {rule: None}, **{rule: True})[0] == "unknown"


# ------------------------------------------------------------------ results

def test_all_any_is_likely_match_with_no_details():
    r = check(OPEN, Details())
    assert r.result == "likely_match" and r.specific_passed == 0


def test_one_fail_beats_unknowns():
    r = check(replace(OPEN, income_max=100000, marks_min=None, categories=("sc",)), Details(income=200000))
    assert r.result == "not_match"
    assert [x.rule for x in r.reasons if x.outcome == "fail"] == ["income"]


def test_unknown_without_fail_needs_details():
    r = check(replace(OPEN, income_max=100000), Details())
    assert r.result == "need_details"
    assert "Add your family income" in r.reasons[3].text


def test_every_rule_gives_exactly_one_traceable_reason():
    r = check(OPEN, Details())
    assert [x.rule for x in r.reasons] == [
        "education", "category", "gender", "income", "age", "marks", "disability", "minority"]
    for x in r.reasons:
        assert x.columns and all(c in COLUMNS for c in x.columns)


def test_wording_never_says_eligible():
    s = replace(OPEN, education=("ug",), categories=("sc",), income_max=1, age_min=1, age_max=2,
                marks_min=50.0, disability="required", minority="required")
    for d in (Details(), Details(education="pg", category="st", income=5, age=9, marks=1,
                                 disability=False, minority=False),
              Details(education="ug", category="sc", income=1, age=1, marks=50,
                      disability=True, minority=True)):
        for x in check(s, d).reasons:
            assert "eligible" not in x.text.lower()


def test_same_details_same_result():
    schemes = [replace(OPEN, id=f"sample-{i}", income_max=i * 100000) for i in range(1, 6)]
    d = Details(income=250000)
    a = match(schemes, d, TODAY)
    b = match(schemes, d, TODAY)
    assert {k: [(r.scheme.id, r.result, r.reasons) for r in v] for k, v in a.items()} == \
           {k: [(r.scheme.id, r.result, r.reasons) for r in v] for k, v in b.items()}


def test_rupees_indian_grouping():
    assert rupees(0) == "₹0"
    assert rupees(999) == "₹999"
    assert rupees(250000) == "₹2,50,000"
    assert rupees(12345678) == "₹1,23,45,678"


# ----------------------------------------------------------------- ordering

def test_order_within_group():
    s = [
        replace(OPEN, id="sample-closed", name="A", status="closed", income_max=900000),
        replace(OPEN, id="sample-plain", name="B"),                                    # 0 specific
        replace(OPEN, id="sample-specific", name="C", income_max=900000, marks_min=10.0),  # 2 specific
        replace(OPEN, id="sample-one-late", name="D", income_max=900000, deadline=date(2027, 3, 1)),
        replace(OPEN, id="sample-one-soon", name="E", income_max=900000, deadline=date(2027, 1, 5)),
        replace(OPEN, id="sample-one-nodate", name="F", income_max=900000, deadline=None),
        replace(OPEN, id="sample-past", name="G", deadline=date(2026, 12, 1)),        # deadline passed
    ]
    groups = match(s, Details(income=100, marks=50), TODAY)
    assert [r.scheme.id for r in groups["likely_match"]] == [
        "sample-specific", "sample-one-soon", "sample-one-late", "sample-one-nodate",
        "sample-plain", "sample-closed", "sample-past"]


def test_groups_are_separate():
    s = [replace(OPEN, id="sample-a", income_max=10), replace(OPEN, id="sample-b", income_max=None),
         replace(OPEN, id="sample-c")]
    g = match(s, Details(income=50), TODAY)
    assert [r.scheme.id for r in g["likely_match"]] == ["sample-c"]
    assert [r.scheme.id for r in g["need_details"]] == ["sample-b"]
    assert [r.scheme.id for r in g["not_match"]] == ["sample-a"]


# ----------------------------------------------------------------- endpoint

@pytest.fixture
def client():
    return TestClient(create_app(mode="sample", csv_path=ROOT / "tests" / "sample_schemes.csv",
                                 today=lambda: TODAY))


def ids(data, group):
    return [s["id"] for s in data["groups"][group]]


def test_match_endpoint_sample_profile(client):
    # Worked out by hand from tests/sample_schemes.csv.
    data = client.post("/api/match", json={"state": "MH", "details": {
        "education": "ug", "category": "obc", "gender": "female", "income": 150000}}).json()
    assert ids(data, "likely_match") == ["sample-central-postmatric-obc", "sample-central-girls-tech"]
    assert ids(data, "need_details") == ["sample-central-disability", "sample-central-merit"]
    assert sorted(ids(data, "not_match")) == [
        "sample-central-minority", "sample-central-postmatric-sc", "sample-mh-scholar"]
    girls = data["groups"]["likely_match"][1]
    assert girls["other_rules"] == "Only for the first year of a technical course"
    assert all({"rule", "columns", "outcome", "text"} <= set(r) for r in girls["reasons"])


def test_changing_one_detail_changes_result_and_reason(client):
    def obc(income):
        data = client.post("/api/match", json={"state": "MH", "details": {
            "education": "ug", "category": "obc", "income": income}}).json()
        for group, items in data["groups"].items():
            for s in items:
                if s["id"] == "sample-central-postmatric-obc":
                    return group, next(r for r in s["reasons"] if r["rule"] == "income")["text"]
    assert obc(150000) == ("likely_match", "Family income ₹1,50,000 is within the limit of ₹1,50,000.")
    assert obc(150001) == ("not_match", "Family income ₹1,50,001 is above the limit of ₹1,50,000.")


def test_no_details_at_all(client):
    data = client.post("/api/match", json={"state": "JH"}).json()
    assert ids(data, "not_match") == []
    assert len(ids(data, "need_details")) == 6


def test_closed_scheme_stays_marked_closed(client):
    data = client.post("/api/match", json={"state": "KA", "details": {
        "education": "class_9_10", "income": 100000, "age": 15, "marks": 70}}).json()
    ka = next(s for s in data["groups"]["likely_match"] if s["id"] == "sample-ka-school")
    assert ka["availability"] == "closed"
    assert data["groups"]["likely_match"][-1]["id"] == "sample-ka-school"


@pytest.mark.parametrize("details", [
    {"name": "Asha"}, {"phone": "9999999999"}, {"aadhaar": "1234"},
    {"education": "UG"}, {"category": "OBC-NCL"}, {"income": -1}, {"income": "2,00,000"},
    {"age": 101}, {"marks": 100.5}, {"disability": "maybe"},
])
def test_bad_or_extra_details_rejected(client, details):
    assert client.post("/api/match", json={"state": "MH", "details": details}).status_code == 422


def test_unknown_state(client):
    assert client.post("/api/match", json={"state": "XX"}).status_code == 400


def test_details_are_not_logged(client, caplog):
    caplog.set_level(logging.DEBUG)
    client.post("/api/match", json={"state": "MH", "details": {
        "income": 314159, "age": 19, "marks": 87.25, "category": "st"}})
    assert "314159" not in caplog.text and "87.25" not in caplog.text


def test_percentile_rule_always_needs_details():
    from app.matching import Details, check
    from app.schemes import Percentile
    s = replace(OPEN, marks_min=Percentile(80))
    for marks in (None, 95.0, 40.0):
        r = check(s, Details(marks=marks))
        reason = next(x for x in r.reasons if x.rule == "marks")
        assert r.result == "need_details" and reason.outcome == "unknown"
        assert reason.text == "Check that your Class 12 result is above the 80th percentile of your board."


@pytest.mark.parametrize("raw, ok", [("80th percentile", True), ("80 percentile", True),
                                     ("80th Percentile", False), ("percentile", False), ("800th percentile", False)])
def test_percentile_marks_cell(raw, ok):
    from app.schemes import Percentile, _parse_marks
    if ok:
        assert _parse_marks(raw) == Percentile(80) and isinstance(_parse_marks(raw), Percentile)
    else:
        with pytest.raises(ValueError):
            _parse_marks(raw)
