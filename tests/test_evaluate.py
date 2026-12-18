"""Phase 6: the scoring rules of tools/evaluate.py (no AI, invented data)."""

import csv

import pytest
from pathlib import Path

from app.rag import NOT_FOUND
from tools import evaluate as ev

ROOT = Path(__file__).resolve().parent.parent
GROUPS = {"x-general": "x", "x-sc": "x"}


def test_profile_blank_means_skipped():
    p = {"education": "ug", "category": "", "gender": " ", "income": "0", "marks": "", "age": "19",
         "disability": "yes"}
    assert ev.profile_details(p) == {"education": "ug", "income": 0, "age": 19, "disability": True}
    assert ev.profile_details({"disability": "no"}) == {"disability": False}
    assert ev.profile_details({"disability": ""}) == {}


def test_group_result_is_the_best_of_its_rows():
    results = {"x-general": "not_match", "x-sc": "need_details", "y": "likely_match"}
    assert ev.group_result("x", results, GROUPS) == "need_details"
    assert ev.group_result("y", results, GROUPS) == "likely_match"
    assert ev.group_result("z", results, GROUPS) == "not shown"


def test_citing_a_row_counts_for_its_group():
    assert ev.belongs("x", ["x-sc"], GROUPS)
    assert ev.belongs("y", ["y"], GROUPS)
    assert not ev.belongs("x", ["y"], GROUPS)


def test_expected_text_match_ignores_case_spacing_and_number_separators():
    assert ev.contains("Income up to Rs. 4.5  Lakh a year", "4.5 lakh")
    assert ev.contains("A maximum of 2000 scholarships", "2,000")
    assert ev.contains("A maximum of 2,000 scholarships", "2000")
    assert ev.contains("not more than ₹350000 a year", "3,50,000")
    assert ev.contains("Rs. 12 000 per annum", "12,000")
    assert not ev.contains("Rs. 20,000", "2,000")  # a different amount does not match
    assert not ev.contains("Pays 112,000", "12,000") and not ev.contains("4.55 lakh", "4.5 lakh")
    assert ev.contains("15% for SCs and 27 % for OBCs", "27%")
    assert not ev.contains(None, "x")


def test_question_scoring():
    q = ev.QuestionScore("q", "x", "12,000", answer="Pays ₹12,000.", text_ok=True, scheme_ok=True)
    assert q.ok
    assert not ev.QuestionScore("q", "x", "12,000", text_ok=True, scheme_ok=False).ok
    assert ev.QuestionScore("q", "", "", answer=NOT_FOUND).ok
    assert not ev.QuestionScore("q", "", "", answer="Something else").ok
    assert not ev.QuestionScore("q", "", "", answer=NOT_FOUND, error="429").ok


def test_report_has_every_measure():
    profiles = [ev.ProfileScore("p1", "n"), ev.ProfileScore("p2", "n", ["x: expected a, got b"])]
    questions = [ev.QuestionScore("a?", "x", "1", answer="1", retrieved_ok=True, text_ok=True, scheme_ok=True),
                 ev.QuestionScore("b?", "", "", answer=NOT_FOUND)]
    text = ev.build_report(ev.date(2026, 12, 18), "m", "ai", profiles, questions, [], 3)
    assert "Evaluation report, 2026-12-18" in text
    assert "| Matching result is correct | 1/2 (50%) |" in text
    assert "1/1 (100%)" in text and "1 of 1" in text
    assert "x: expected a, got b" in text


def test_question_file_has_40_questions_and_10_without_answers():
    rows = list(csv.DictReader((ROOT / "tests" / "questions.csv").open(encoding="utf-8-sig")))
    assert list(rows[0]) == ["question", "scheme_id", "expected_text", "source_section"]
    assert len(rows) == 40
    assert [bool(r["scheme_id"]) for r in rows] == [True] * 30 + [False] * 10


def test_profile_file_has_30_profiles():
    rows = list(csv.DictReader((ROOT / "tests" / "profiles.csv").open(encoding="utf-8-sig")))
    assert len(rows) == 30 and len({r["id"] for r in rows}) == 30


LAKH_FORMS = ["4.5 lakh", "Rs. 4.5 lakh", "₹4,50,000", "450000", "Rs 4,50,000/-", "4.5 lakhs", "INR 450000"]


@pytest.mark.parametrize("text", LAKH_FORMS)
@pytest.mark.parametrize("expected", LAKH_FORMS)
def test_lakh_and_plain_amounts_match_each_other(text, expected):
    assert ev.contains(f"The limit is {text} per annum.", expected)


@pytest.mark.parametrize("text, expected", [
    ("not more than Rs. 8 lakh per annum", "8,00,000"),
    ("₹8,00,000 a year", "8 lakh"),
    ("Rs. 1 crore", "1,00,00,000"),
    ("₹2.5 crore", "25000000"),
    ("Rs. 3.50 lakh", "3,50,000"),
])
def test_lakh_and_crore_conversions(text, expected):
    assert ev.contains(text, expected)


@pytest.mark.parametrize("text, expected", [
    ("Rs. 45,000 a year", "4.5 lakh"),
    ("Rs. 4,500 a year", "4.5 lakh"),
    ("Rs. 4.5 lakh", "45,000"),
    ("Rs. 4.5 lakh", "4,500"),
    ("Rs. 4.5 lakh", "4.5 crore"),
    ("Rs. 48 lakh", "8 lakh"),
    ("Rs. 8 lakh", "80,000"),
])
def test_different_amounts_do_not_match(text, expected):
    assert not ev.contains(text, expected)
