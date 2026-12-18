"""Load and strictly validate the scheme CSV (spec section 3).

Rule columns have three kinds of value, and they must never be confused:
  "any"   -> the official PDF sets no limit   (parsed to ANY)
  blank   -> we could not find out            (parsed to None)
  a value -> the limit itself                 (parsed to a tuple, int or float)

Run as a script to check a file and print every problem:
    python -m app.schemes data/schemes.csv
"""

from __future__ import annotations

import csv
import re
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path

ANY = "any"  # the PDF sets no limit
ALL = "ALL"  # the scheme covers every state and territory

COLUMNS = [
    "id", "group", "name", "department", "level", "states", "summary", "benefit",
    "education", "categories", "gender", "income_min", "income_max", "age_min", "age_max",
    "marks_min", "disability", "minority", "other_rules", "documents", "opens",
    "deadline", "academic_year", "official_url", "pdf_file", "source_pages",
    "last_checked", "checked_by", "status",
]

EDUCATION = ("class_1_8", "class_9_10", "class_11_12", "diploma", "ug", "pg", "phd")
CATEGORIES = ("general", "sc", "st", "obc", "ebc", "ews", "dnt")
GENDERS = ("female", "male", "transgender")
LEVELS = ("central", "state")
STATUSES = ("draft", "verified", "closed")
VISIBLE_STATUSES = ("verified", "closed")  # drafts never reach users

# All 36 states and union territories: code -> (name, kind).
STATES = {
    "AP": ("Andhra Pradesh", "state"),
    "AR": ("Arunachal Pradesh", "state"),
    "AS": ("Assam", "state"),
    "BR": ("Bihar", "state"),
    "CG": ("Chhattisgarh", "state"),
    "GA": ("Goa", "state"),
    "GJ": ("Gujarat", "state"),
    "HR": ("Haryana", "state"),
    "HP": ("Himachal Pradesh", "state"),
    "JH": ("Jharkhand", "state"),
    "KA": ("Karnataka", "state"),
    "KL": ("Kerala", "state"),
    "MP": ("Madhya Pradesh", "state"),
    "MH": ("Maharashtra", "state"),
    "MN": ("Manipur", "state"),
    "ML": ("Meghalaya", "state"),
    "MZ": ("Mizoram", "state"),
    "NL": ("Nagaland", "state"),
    "OD": ("Odisha", "state"),
    "PB": ("Punjab", "state"),
    "RJ": ("Rajasthan", "state"),
    "SK": ("Sikkim", "state"),
    "TN": ("Tamil Nadu", "state"),
    "TG": ("Telangana", "state"),
    "TR": ("Tripura", "state"),
    "UP": ("Uttar Pradesh", "state"),
    "UK": ("Uttarakhand", "state"),
    "WB": ("West Bengal", "state"),
    "AN": ("Andaman and Nicobar Islands", "ut"),
    "CH": ("Chandigarh", "ut"),
    "DNHDD": ("Dadra and Nagar Haveli and Daman and Diu", "ut"),
    "DL": ("Delhi", "ut"),
    "JK": ("Jammu and Kashmir", "ut"),
    "LA": ("Ladakh", "ut"),
    "LD": ("Lakshadweep", "ut"),
    "PY": ("Puducherry", "ut"),
}

# Columns that must be filled in once a row is verified or closed. A blank
# department is allowed (some sources do not name one); the app shows "Not stated".
REQUIRED_WHEN_PUBLISHED = (
    "name", "level", "states", "summary", "benefit",
    "official_url", "last_checked", "checked_by",
)

Rule = object  # None (unknown) | ANY | concrete value


@dataclass(frozen=True)
class Scheme:
    line: int
    id: str
    group: str
    name: str
    department: str
    level: str | None
    states: str | tuple[str, ...] | None  # ALL, codes, or None (draft only)
    summary: str
    benefit: str
    education: Rule
    categories: Rule
    gender: Rule
    income_min: Rule
    income_max: Rule
    age_min: Rule
    age_max: Rule
    marks_min: Rule
    disability: Rule
    minority: Rule
    other_rules: str
    documents: tuple[str, ...]
    opens: date | None
    deadline: date | None
    academic_year: str
    official_url: str
    pdf_file: str
    source_pages: tuple[int, ...]
    last_checked: date | None
    checked_by: str
    status: str

    def covers_state(self, code: str) -> bool:
        return self.states == ALL or (isinstance(self.states, tuple) and code in self.states)


@dataclass(frozen=True)
class Issue:
    line: int
    scheme_id: str
    column: str
    message: str

    def __str__(self) -> str:
        where = f"Line {self.line}" if self.line else "File"
        if self.scheme_id:
            where += f" (id '{self.scheme_id}')"
        if self.column:
            where += f", column '{self.column}'"
        return f"{where}: {self.message}"


class SchemeDataError(Exception):
    def __init__(self, path: Path, issues: list[Issue]):
        self.path = path
        self.issues = issues
        lines = [f"{len(issues)} problem(s) in {path}:"] + [f"  - {i}" for i in issues]
        super().__init__("\n".join(lines))


# ---------------------------------------------------------------- parsers
# Each parser takes the stripped cell text and returns the parsed value, or
# raises ValueError with a message written for a person fixing the CSV.

_ID_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def _quote(raw: str) -> str:
    return f"'{raw}'"


def _check_any_case(raw: str) -> None:
    if raw.lower() == ANY and raw != ANY:
        raise ValueError(f"{_quote(raw)} must be written in lowercase: 'any'.")


def _parse_id(raw: str) -> str:
    if not _ID_RE.fullmatch(raw):
        raise ValueError(
            f"{_quote(raw)} is not a valid ID. Use lowercase letters, digits and "
            "single hyphens, e.g. central-csss."
        )
    return raw


def _parse_text(raw: str) -> str:
    return raw


def _parse_level(raw: str) -> str | None:
    if raw == "":
        return None
    if raw not in LEVELS:
        raise ValueError(f"{_quote(raw)} is not allowed. Use 'central' or 'state'.")
    return raw


def _parse_status(raw: str) -> str:
    if raw not in STATUSES:
        raise ValueError(
            f"{_quote(raw)} is not allowed. Use 'draft', 'verified' or 'closed' (lowercase)."
        )
    return raw


def _parse_states(raw: str):
    if raw == "":
        return None
    if raw == ALL:
        return ALL
    if raw.upper() == ALL:
        raise ValueError(f"{_quote(raw)} must be written in capitals: 'ALL'.")
    codes = _split_list(raw)
    for code in codes:
        if code == ALL:
            raise ValueError("'ALL' cannot be combined with state codes. Use 'ALL' alone.")
        if code not in STATES:
            hint = " State codes are in capitals." if code.upper() in STATES else ""
            raise ValueError(
                f"{_quote(code)} is not a known state or territory code.{hint} "
                f"Known codes: {', '.join(sorted(STATES))}."
            )
    return codes


def _split_list(raw: str) -> tuple[str, ...]:
    parts = tuple(p.strip() for p in raw.split("|"))
    if any(p == "" for p in parts):
        raise ValueError("has an empty item. Check for a doubled, leading or trailing '|'.")
    seen = set()
    for p in parts:
        if p in seen:
            raise ValueError(f"lists {_quote(p)} more than once.")
        seen.add(p)
    return parts


def _choice_list(allowed: tuple[str, ...]):
    def parse(raw: str):
        if raw == "":
            return None
        _check_any_case(raw)
        if raw == ANY:
            return ANY
        values = _split_list(raw)
        for v in values:
            if v.lower() == ANY:
                raise ValueError(
                    "'any' cannot be combined with other values. Use 'any' alone, "
                    "or list only the allowed values."
                )
            if v not in allowed:
                hint = " Values are lowercase." if v.lower() in allowed else ""
                raise ValueError(
                    f"{_quote(v)} is not allowed.{hint} Allowed: {', '.join(allowed)}, "
                    "separated by '|'; or 'any' for no limit; or blank if unknown."
                )
        return values
    return parse


def _parse_int(raw: str, what: str, upper: int | None = None):
    if raw == "":
        return None
    _check_any_case(raw)
    if raw == ANY:
        return ANY
    if not re.fullmatch(r"\d+", raw):
        if "," in raw:
            hint = f" Remove the commas: write {raw.replace(',', '')}."
        elif re.fullmatch(r"\d+\.\d+", raw):
            hint = " Use a whole number."
        else:
            hint = " Use digits only."
        raise ValueError(
            f"{_quote(raw)} is not a valid {what}.{hint} Or write 'any' for no limit, "
            "or leave blank if unknown."
        )
    value = int(raw)
    if upper is not None and value > upper:
        raise ValueError(f"{_quote(raw)} is too large for {what} (at most {upper}).")
    return value


def _parse_income(raw: str):
    return _parse_int(raw, "yearly income limit in rupees")


def _parse_income_min(raw: str):
    return _parse_int(raw, "lowest yearly income in rupees")


def _parse_age(raw: str):
    return _parse_int(raw, "age in whole years", upper=100)


class Percentile(int):
    """A marks rule set as a percentile of the board (CSSS: "80th percentile").
    The app cannot check it from a percentage, so matching asks the student to."""


def _parse_marks(raw: str):
    if raw == "":
        return None
    _check_any_case(raw)
    if raw == ANY:
        return ANY
    m = re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)? percentile", raw)
    if m:
        return Percentile(int(m.group(1)))
    if not re.fullmatch(r"\d{1,3}(?:\.\d{1,2})?", raw):
        hint = " Leave out the % sign." if "%" in raw else ""
        raise ValueError(
            f"{_quote(raw)} is not a valid percentage.{hint} Write a number such as 60 "
            "or 55.5; a percentile such as '80th percentile'; or 'any' for no limit; "
            "or leave blank if unknown."
        )
    value = float(raw)
    if value > 100:
        raise ValueError(f"{_quote(raw)} is more than 100 percent.")
    return value


def _parse_group_flag(raw: str):
    if raw == "":
        return None
    _check_any_case(raw)
    if raw in (ANY, "required"):
        return raw
    raise ValueError(
        f"{_quote(raw)} is not allowed. Use 'required' if the scheme is only for this "
        "group, 'any' if the PDF sets no such rule, or leave blank if unknown."
    )


def _parse_documents(raw: str) -> tuple[str, ...]:
    return () if raw == "" else _split_list(raw)


def _parse_date(raw: str) -> date | None:
    if raw == "":
        return None
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        raise ValueError(f"{_quote(raw)} is not a date in YYYY-MM-DD form, e.g. 2027-01-31.")
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise ValueError(f"{_quote(raw)} is not a real calendar date.") from None


def _parse_academic_year(raw: str) -> str:
    if raw == "":
        return ""
    m = re.fullmatch(r"(\d{4})-(\d{2})", raw)
    if not m or (int(m.group(1)) + 1) % 100 != int(m.group(2)):
        raise ValueError(f"{_quote(raw)} is not an academic year like 2026-27.")
    return raw


def _parse_url(raw: str) -> str:
    if raw == "":
        return ""
    if not re.fullmatch(r"https?://[^\s/]+\.[^\s]+", raw):
        raise ValueError(f"{_quote(raw)} is not a web address starting with https://.")
    return raw


def _parse_pdf_file(raw: str) -> str:
    if raw == "":
        return ""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*\.pdf", raw):
        raise ValueError(
            f"{_quote(raw)} is not a plain PDF file name. Give just the name of a file "
            "in data/pdfs/, e.g. central-csss.pdf, with no folders."
        )
    return raw


def _parse_pages(raw: str) -> tuple[int, ...]:
    if raw == "":
        return ()
    pages = _split_list(raw)
    for p in pages:
        if not re.fullmatch(r"[1-9]\d*", p):
            raise ValueError(
                f"{_quote(p)} is not a page number. List pages separated by '|', e.g. 3|4|7."
            )
    return tuple(int(p) for p in pages)


def _parse_initials(raw: str) -> str:
    if raw == "":
        return ""
    if not re.fullmatch(r"[A-Z]{2,4}", raw):
        raise ValueError(f"{_quote(raw)} should be the checker's initials: 2 to 4 capital letters.")
    return raw


PARSERS = {
    "id": _parse_id,
    "group": lambda raw: "" if raw == "" else _parse_id(raw),
    "name": _parse_text,
    "department": _parse_text,
    "level": _parse_level,
    "states": _parse_states,
    "summary": _parse_text,
    "benefit": _parse_text,
    "education": _choice_list(EDUCATION),
    "categories": _choice_list(CATEGORIES),
    "gender": _choice_list(GENDERS),
    "income_min": _parse_income_min,
    "income_max": _parse_income,
    "age_min": _parse_age,
    "age_max": _parse_age,
    "marks_min": _parse_marks,
    "disability": _parse_group_flag,
    "minority": _parse_group_flag,
    "other_rules": _parse_text,
    "documents": _parse_documents,
    "opens": _parse_date,
    "deadline": _parse_date,
    "academic_year": _parse_academic_year,
    "official_url": _parse_url,
    "pdf_file": _parse_pdf_file,
    "source_pages": _parse_pages,
    "last_checked": _parse_date,
    "checked_by": _parse_initials,
    "status": _parse_status,
}
assert list(PARSERS) == COLUMNS


# ------------------------------------------------------------- validation

def _check_row(values: dict, line: int, sid: str, today: date) -> list[Issue]:
    """Checks that involve more than one column of an already parsed row."""
    issues = []

    def add(column: str, message: str) -> None:
        issues.append(Issue(line, sid, column, message))

    status = values["status"]
    if status in VISIBLE_STATUSES:
        for col in REQUIRED_WHEN_PUBLISHED:
            if values[col] in (None, ""):
                add(col, f"must be filled in before a row can be '{status}'.")

    if values["level"] == "state" and values["states"] is not None:
        if values["states"] == ALL or len(values["states"]) != 1:
            add("states", "a state scheme must list exactly one state code, not 'ALL'.")

    lo, hi = values["income_min"], values["income_max"]
    if isinstance(lo, int) and isinstance(hi, int) and lo > hi:
        add("income_max", f"income_max ({hi}) is lower than income_min ({lo}).")

    lo, hi = values["age_min"], values["age_max"]
    if isinstance(lo, int) and isinstance(hi, int) and lo > hi:
        add("age_max", f"age_max ({hi}) is lower than age_min ({lo}).")

    if values["opens"] and values["deadline"] and values["opens"] > values["deadline"]:
        add("deadline", f"deadline ({values['deadline']}) is before opens ({values['opens']}).")

    if values["last_checked"] and values["last_checked"] > today:
        add("last_checked", f"{values['last_checked']} is in the future.")

    if values["source_pages"] and not values["pdf_file"]:
        add("source_pages", "page numbers are given but pdf_file is blank.")

    return issues


def _check_header(fieldnames: list[str] | None) -> list[Issue]:
    if not fieldnames:
        return [Issue(1, "", "", "the file is empty; the first line must be the header.")]
    issues = []
    names = [f.strip() if f else f for f in fieldnames]
    dupes = sorted({n for n in names if names.count(n) > 1})
    missing = [c for c in COLUMNS if c not in names]
    unknown = [n for n in names if n not in COLUMNS]
    if dupes:
        issues.append(Issue(1, "", "", f"header repeats column(s): {', '.join(dupes)}."))
    if missing:
        issues.append(Issue(1, "", "", f"header is missing column(s): {', '.join(missing)}."))
    if unknown:
        issues.append(Issue(1, "", "", f"header has unknown column(s): {', '.join(map(str, unknown))}."))
    return issues


def validate_file(path: str | Path, today: date | None = None) -> tuple[list[Scheme], list[Issue]]:
    """Parse every row (drafts included) and return (schemes, issues)."""
    path = Path(path)
    today = today or date.today()
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return [], [Issue(0, "", "", f"file not found: {path}")]
    except UnicodeDecodeError:
        return [], [Issue(0, "", "", "the file is not UTF-8 text. In Excel use "
                                     "'Save As' > 'CSV UTF-8 (Comma delimited)'.")]
    return validate_text(text, today)


def validate_text(text: str, today: date | None = None) -> tuple[list[Scheme], list[Issue]]:
    """Like validate_file, for CSV text that is not saved yet."""
    today = today or date.today()
    text = text.removeprefix("\ufeff")

    reader = csv.DictReader(text.splitlines(keepends=True))
    issues = _check_header(reader.fieldnames)
    if issues:
        return [], issues
    reader.fieldnames = [f.strip() for f in reader.fieldnames]

    schemes: list[Scheme] = []
    seen_ids: dict[str, int] = {}
    for row in reader:
        line = reader.line_num
        if None in row:
            issues.append(Issue(line, "", "", "this row has more cells than the header. "
                                              "A value containing a comma must be in double quotes."))
            continue
        if any(v is None for v in row.values()):
            issues.append(Issue(line, "", "", "this row has fewer cells than the header."))
            continue

        raw = {k: v.strip() for k, v in row.items()}
        sid = raw["id"]
        if sid == "":
            issues.append(Issue(line, "", "id", "is blank. Every row needs a unique id."))
            continue
        if sid in seen_ids:
            issues.append(Issue(line, sid, "id", f"is already used on line {seen_ids[sid]}."))
            continue
        seen_ids[sid] = line

        values, row_issues = {}, []
        for col in COLUMNS:
            try:
                values[col] = PARSERS[col](raw[col])
            except ValueError as e:
                row_issues.append(Issue(line, sid, col, str(e)))
        if row_issues:
            issues.extend(row_issues)
            continue

        row_issues = _check_row(values, line, sid, today)
        if row_issues:
            issues.extend(row_issues)
            continue

        values["group"] = values["group"] or values["id"]
        schemes.append(Scheme(line=line, **values))

    return schemes, issues


def load_schemes(path: str | Path, today: date | None = None, include_drafts: bool = False) -> list[Scheme]:
    """Return the schemes users may see: verified and closed, plus drafts only
    when include_drafts is set (the SHOW_DRAFTS review setting).

    Raises SchemeDataError listing every problem if any row is invalid,
    drafts included, so a broken file is never half-loaded.
    """
    schemes, issues = validate_file(path, today)
    if issues:
        raise SchemeDataError(Path(path), issues)
    return [s for s in schemes if include_drafts or s.status in VISIBLE_STATUSES]


def main(argv: list[str]) -> int:
    path = Path(argv[1]) if len(argv) > 1 else Path("data/schemes.csv")
    schemes, issues = validate_file(path)
    if issues:
        print(SchemeDataError(path, issues))
        return 1
    counts = {s: sum(1 for x in schemes if x.status == s) for s in STATUSES}
    print(f"OK: {path} has {len(schemes)} valid row(s): "
          + ", ".join(f"{n} {s}" for s, n in counts.items())
          + ". Drafts are not shown in the app.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
