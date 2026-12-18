import csv
import io
from datetime import date
from pathlib import Path

import pytest

from app.schemes import (
    ALL, ANY, COLUMNS, STATES, SchemeDataError, load_schemes, validate_file,
)

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "tests" / "sample_schemes.csv"
DATASET = ROOT / "data" / "schemes.csv"
TODAY = date(2026, 12, 17)

# A complete, valid verified row. Tests change one cell at a time.
BASE = {
    "id": "sample-test", "group": "", "name": "SAMPLE Test", "department": "SAMPLE Dept",
    "level": "central", "states": "ALL", "summary": "s", "benefit": "b",
    "education": "ug", "categories": "any", "gender": "any", "income_min": "any", "income_max": "250000",
    "age_min": "any", "age_max": "any", "marks_min": "60", "disability": "any",
    "minority": "any", "other_rules": "", "documents": "Income certificate",
    "opens": "2026-10-01", "deadline": "2027-01-31", "academic_year": "2026-27",
    "official_url": "https://example.org/x", "pdf_file": "sample-test.pdf",
    "source_pages": "2|3", "last_checked": "2026-12-01", "checked_by": "PA",
    "status": "verified",
}


def write_csv(tmp_path, rows, header=COLUMNS):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    for r in rows:
        w.writerow([r.get(c, "") for c in header])
    p = tmp_path / "schemes.csv"
    p.write_text(buf.getvalue(), encoding="utf-8")
    return p


def row(**changes):
    return {**BASE, **changes}


def issues_for(tmp_path, *rows):
    _, issues = validate_file(write_csv(tmp_path, rows), today=TODAY)
    return issues


# ------------------------------------------------------------- real files

def test_dataset_is_valid_and_drafts_do_not_load():
    lines = DATASET.read_text(encoding="utf-8-sig").splitlines()
    assert lines[0] == ",".join(COLUMNS)
    schemes, issues = validate_file(DATASET)
    assert issues == []
    loaded = load_schemes(DATASET)
    assert all(s.status in ("verified", "closed") for s in loaded)
    assert {s.id for s in loaded} == {s.id for s in schemes if s.status != "draft"}


def test_sample_file_is_valid_and_has_12_sample_rows():
    schemes, issues = validate_file(SAMPLE, today=TODAY)
    assert issues == []
    assert len(schemes) == 12
    assert all(s.name.startswith("SAMPLE") for s in schemes)
    statuses = {s.status for s in schemes}
    levels = {s.level for s in schemes}
    assert statuses == {"draft", "verified", "closed"}
    assert levels == {"central", "state"}


def test_drafts_never_load():
    loaded = load_schemes(SAMPLE, today=TODAY)
    assert len(loaded) == 11
    assert "sample-jh-draft" not in {s.id for s in loaded}
    assert all(s.status != "draft" for s in loaded)


def test_closed_rows_load_as_closed():
    loaded = {s.id: s for s in load_schemes(SAMPLE, today=TODAY)}
    assert loaded["sample-wb-closed"].status == "closed"


def test_blank_rules_load_as_unknown_not_any():
    s = {s.id: s for s in load_schemes(SAMPLE, today=TODAY)}["sample-gj-blank-rules"]
    assert s.categories is None
    assert s.income_max is None
    assert s.age_min is None and s.age_max is None
    assert s.gender == ANY


def test_grouped_rows_share_a_group():
    s = {s.id: s for s in load_schemes(SAMPLE, today=TODAY)}
    assert s["sample-central-postmatric-sc"].group == "sample-central-postmatric"
    assert s["sample-central-postmatric-obc"].group == "sample-central-postmatric"
    assert s["sample-central-merit"].group == "sample-central-merit"  # defaults to id


def test_covers_state():
    s = {s.id: s for s in load_schemes(SAMPLE, today=TODAY)}
    assert s["sample-central-merit"].covers_state("TN")
    assert s["sample-central-northeast"].covers_state("AS")
    assert not s["sample-central-northeast"].covers_state("MH")
    assert s["sample-mh-scholar"].covers_state("MH")
    assert not s["sample-mh-scholar"].covers_state("KA")


def test_there_are_36_states_and_territories():
    assert len(STATES) == 36
    assert sum(1 for _, kind in STATES.values() if kind == "ut") == 8
    for code in ("MH", "KA", "GJ", "JH", "WB"):
        assert code in STATES


# --------------------------------------------------------- any vs blank

@pytest.mark.parametrize("col, raw, expected", [
    ("income_max", "any", ANY), ("income_max", "", None), ("income_max", "250000", 250000),
    ("income_min", "any", ANY), ("income_min", "", None), ("income_min", "250000", 250000),
    ("age_min", "any", ANY), ("age_min", "", None), ("age_min", "0", 0),
    ("marks_min", "any", ANY), ("marks_min", "", None), ("marks_min", "55.5", 55.5),
    ("education", "any", ANY), ("education", "", None), ("education", "ug|pg", ("ug", "pg")),
    ("categories", "sc | st", ("sc", "st")),
    ("gender", "any", ANY), ("gender", "", None), ("gender", "female", ("female",)),
    ("disability", "any", ANY), ("disability", "", None), ("disability", "required", "required"),
    ("minority", "required", "required"),
    ("states", "ALL", ALL), ("states", "AS|MN", ("AS", "MN")),
])
def test_rule_values_parse(tmp_path, col, raw, expected):
    schemes, issues = validate_file(write_csv(tmp_path, [row(**{col: raw})]), today=TODAY)
    assert issues == []
    assert getattr(schemes[0], col) == expected


# ------------------------------------------------------- wrong values

@pytest.mark.parametrize("col, raw, words", [
    ("income_max", "2,00,000", "Remove the commas"),
    ("income_max", "Rs 200000", "digits only"),
    ("income_max", "2.5", "whole number"),
    ("income_max", "ANY", "lowercase"),
    ("income_max", "no limit", "digits only"),
    ("age_min", "17.5", "whole number"),
    ("age_max", "150", "too large"),
    ("marks_min", "101", "more than 100"),
    ("marks_min", "60%", "% sign"),
    ("education", "UG", "lowercase"),
    ("education", "graduate", "not allowed"),
    ("education", "ug||pg", "empty item"),
    ("education", "ug|ug", "more than once"),
    ("categories", "sc|any", "cannot be combined"),
    ("categories", "OBC-NCL", "not allowed"),
    ("gender", "woman", "not allowed"),
    ("disability", "yes", "'required'"),
    ("minority", "Required", "not allowed"),
    ("level", "Central", "'central' or 'state'"),
    ("states", "All", "capitals"),
    ("states", "XX", "not a known"),
    ("states", "mh", "capitals"),
    ("states", "ALL|MH", "cannot be combined"),
    ("status", "Verified", "lowercase"),
    ("status", "published", "not allowed"),
    ("opens", "31-01-2027", "YYYY-MM-DD"),
    ("deadline", "2027-02-30", "real calendar date"),
    ("academic_year", "2026-28", "academic year"),
    ("academic_year", "2026-2027", "academic year"),
    ("official_url", "scholarships.gov.in", "https://"),
    ("pdf_file", "../secret.pdf", "plain PDF file name"),
    ("pdf_file", "guide.docx", "plain PDF file name"),
    ("source_pages", "3-5", "not a page number"),
    ("source_pages", "0", "not a page number"),
    ("checked_by", "pa", "initials"),
    ("id", "Central CSSS", "not a valid ID"),
    ("group", "Bad Group", "not a valid ID"),
])
def test_wrong_value_is_rejected_with_row_and_column(tmp_path, col, raw, words):
    issues = issues_for(tmp_path, row(**{col: raw}))
    assert len(issues) == 1, issues
    msg = str(issues[0])
    assert issues[0].column == col
    assert msg.startswith("Line 2 (id ")
    assert f"column '{col}'" in msg
    assert words in msg


@pytest.mark.parametrize("col", [
    "name", "level", "states", "summary", "benefit",
    "official_url", "last_checked", "checked_by",
])
@pytest.mark.parametrize("status", ["verified", "closed"])
def test_published_rows_need_core_columns(tmp_path, col, status):
    issues = issues_for(tmp_path, row(**{col: "", "status": status}))
    assert [(i.column, "must be filled in" in i.message) for i in issues] == [(col, True)]


@pytest.mark.parametrize("status", ["verified", "closed"])
def test_published_rows_may_leave_department_blank(tmp_path, status):
    assert issues_for(tmp_path, row(department="", status=status)) == []


def test_draft_rows_may_be_mostly_blank(tmp_path):
    draft = {c: "" for c in COLUMNS} | {"id": "sample-draft", "status": "draft"}
    schemes, issues = validate_file(write_csv(tmp_path, [draft]), today=TODAY)
    assert issues == []
    assert load_schemes(write_csv(tmp_path, [draft]), today=TODAY) == []


def test_draft_rows_still_have_their_format_checked(tmp_path):
    issues = issues_for(tmp_path, row(status="draft", income_max="2,00,000"))
    assert [i.column for i in issues] == ["income_max"]


@pytest.mark.parametrize("changes, col, words", [
    ({"age_min": "20", "age_max": "18"}, "age_max", "lower than age_min"),
    ({"opens": "2027-02-01", "deadline": "2027-01-31"}, "deadline", "before opens"),
    ({"last_checked": "2027-01-01"}, "last_checked", "future"),
    ({"pdf_file": "", "source_pages": "3"}, "source_pages", "pdf_file is blank"),
    ({"level": "state", "states": "ALL"}, "states", "exactly one state"),
    ({"level": "state", "states": "MH|KA"}, "states", "exactly one state"),
])
def test_cross_column_checks(tmp_path, changes, col, words):
    issues = issues_for(tmp_path, row(**changes))
    assert len(issues) == 1
    assert issues[0].column == col and words in issues[0].message


def test_age_limits_equal_is_fine(tmp_path):
    assert issues_for(tmp_path, row(age_min="18", age_max="18")) == []


def test_duplicate_id(tmp_path):
    issues = issues_for(tmp_path, row(), row())
    assert len(issues) == 1
    assert "already used on line 2" in str(issues[0])
    assert str(issues[0]).startswith("Line 3")


def test_blank_id(tmp_path):
    issues = issues_for(tmp_path, row(id=""))
    assert issues[0].column == "id" and "blank" in issues[0].message


def test_all_problems_are_reported_together(tmp_path):
    issues = issues_for(
        tmp_path,
        row(id="sample-a", income_max="2,00,000", gender="woman"),
        row(id="sample-b"),
        row(id="sample-c", status="Verified"),
    )
    assert [(i.line, i.column) for i in issues] == [
        (2, "gender"), (2, "income_max"), (4, "status"),
    ]


def test_load_raises_with_readable_message(tmp_path):
    p = write_csv(tmp_path, [row(income_max="2,00,000")])
    with pytest.raises(SchemeDataError) as exc:
        load_schemes(p, today=TODAY)
    text = str(exc.value)
    assert "1 problem(s)" in text
    assert "Line 2 (id 'sample-test'), column 'income_max'" in text
    assert "write 200000" in text


def test_one_bad_row_blocks_the_whole_file(tmp_path):
    p = write_csv(tmp_path, [row(id="sample-good"), row(id="sample-bad", level="x")])
    with pytest.raises(SchemeDataError):
        load_schemes(p, today=TODAY)


# ------------------------------------------------------- file structure

def test_missing_column(tmp_path):
    header = [c for c in COLUMNS if c != "income_max"]
    _, issues = validate_file(write_csv(tmp_path, [row()], header=header), today=TODAY)
    assert "missing column(s): income_max" in str(issues[0])


def test_unknown_column(tmp_path):
    header = COLUMNS + ["notes"]
    _, issues = validate_file(write_csv(tmp_path, [row()], header=header), today=TODAY)
    assert "unknown column(s): notes" in str(issues[0])


def test_columns_in_any_order(tmp_path):
    header = list(reversed(COLUMNS))
    schemes, issues = validate_file(write_csv(tmp_path, [row()], header=header), today=TODAY)
    assert issues == [] and schemes[0].income_max == 250000


def test_unquoted_comma_gives_extra_cells(tmp_path):
    p = tmp_path / "s.csv"
    good = ",".join(BASE[c] for c in COLUMNS)
    p.write_text(",".join(COLUMNS) + "\n" + good + ",extra\n", encoding="utf-8")
    _, issues = validate_file(p, today=TODAY)
    assert "more cells than the header" in str(issues[0])


def test_short_row(tmp_path):
    p = tmp_path / "s.csv"
    p.write_text(",".join(COLUMNS) + "\nsample-x,,name\n", encoding="utf-8")
    _, issues = validate_file(p, today=TODAY)
    assert "fewer cells than the header" in str(issues[0])


def test_quoted_comma_is_fine(tmp_path):
    schemes, issues = validate_file(
        write_csv(tmp_path, [row(summary="Fees, books and travel")]), today=TODAY)
    assert issues == [] and schemes[0].summary == "Fees, books and travel"


def test_excel_utf8_bom_is_accepted(tmp_path):
    p = write_csv(tmp_path, [row()])
    p.write_bytes(b"\xef\xbb\xbf" + p.read_bytes())
    assert validate_file(p, today=TODAY)[1] == []


def test_non_utf8_file(tmp_path):
    p = tmp_path / "s.csv"
    p.write_bytes(",".join(COLUMNS).encode() + b"\n\xa3\xff\n")
    _, issues = validate_file(p, today=TODAY)
    assert "not UTF-8" in str(issues[0])


def test_missing_file(tmp_path):
    _, issues = validate_file(tmp_path / "nope.csv", today=TODAY)
    assert "file not found" in str(issues[0])


def test_income_min_above_income_max_is_refused(tmp_path):
    issues = issues_for(tmp_path, row(income_min="500000", income_max="250000"))
    assert [i.column for i in issues] == ["income_max"]
    assert "lower than income_min" in issues[0].message


def test_income_min_rejects_commas(tmp_path):
    issues = issues_for(tmp_path, row(income_min="2,50,000"))
    assert [i.column for i in issues] == ["income_min"]
