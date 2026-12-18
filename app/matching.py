"""Match a student's details against schemes (spec section 4). Plain code, no AI.

Every rule gives one of three outcomes, each traceable to CSV columns:
  pass     the user's detail meets the rule, or the rule is "any" (no limit)
  unknown  the user skipped the detail, or the cell is blank (not known)
  fail     anything else
A scheme is "not_match" if any rule fails, "need_details" if nothing fails but
something is unknown, and "likely_match" if every rule passes.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from app.schemes import ANY, CATEGORIES, EDUCATION, GENDERS, Percentile, Scheme

EDUCATION_LABELS = {
    "class_1_8": "Class 1 to 8",
    "class_9_10": "Class 9 and 10",
    "class_11_12": "Class 11 and 12",
    "diploma": "Diploma",
    "ug": "Undergraduate",
    "pg": "Postgraduate",
    "phd": "PhD",
}
CATEGORY_LABELS = {c: ("General" if c == "general" else c.upper()) for c in CATEGORIES}
GENDER_LABELS = {g: g.capitalize() for g in GENDERS}
assert set(EDUCATION_LABELS) == set(EDUCATION)

PASS, FAIL, UNKNOWN = "pass", "fail", "unknown"
RESULT_ORDER = ("likely_match", "need_details", "not_match")
CHECK_OFFICIAL = "Not stated in our data. Check this on the official page."


@dataclass(frozen=True)
class Details:
    """What the student chose to tell us. None means skipped."""
    education: str | None = None
    category: str | None = None
    gender: str | None = None
    income: int | None = None
    age: int | None = None
    marks: float | None = None
    disability: bool | None = None
    minority: bool | None = None


@dataclass(frozen=True)
class Reason:
    rule: str             # education, category, gender, income, age, marks, disability, minority
    columns: tuple        # the CSV columns this reason comes from
    outcome: str          # pass, fail or unknown
    text: str
    is_any: bool = False  # passed only because the rule is "any"

    def as_dict(self) -> dict:
        return {"rule": self.rule, "columns": list(self.columns), "outcome": self.outcome,
                "text": self.text, "is_any": self.is_any}


@dataclass(frozen=True)
class SchemeResult:
    scheme: Scheme
    result: str
    reasons: tuple[Reason, ...]

    @property
    def specific_passed(self) -> int:
        """Rules passed on a real limit, not just because they are "any"."""
        return sum(1 for r in self.reasons if r.outcome == PASS and not r.is_any)


# ------------------------------------------------------------- formatting

def rupees(n: int) -> str:
    s = str(n)
    if len(s) <= 3:
        return "₹" + s
    head, tail = s[:-3], s[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return "₹" + ",".join(groups + [tail])


def _num(x: float) -> str:
    return str(int(x)) if float(x).is_integer() else f"{x:g}"


def _labels(values, labels) -> str:
    return ", ".join(labels[v] for v in values)


# ------------------------------------------------------------------ rules

def _list_rule(rule, column, cell, value, labels, noun, ask) -> Reason:
    cols = (column,)
    if cell == ANY:
        return Reason(rule, cols, PASS, f"Any {noun}: no limit.", is_any=True)
    if cell is None:
        return Reason(rule, cols, UNKNOWN, f"{noun.capitalize()}: {CHECK_OFFICIAL}")
    allowed = _labels(cell, labels)
    if value is None:
        return Reason(rule, cols, UNKNOWN, f"{ask} Only for: {allowed}.")
    if value in cell:
        return Reason(rule, cols, PASS, f"{noun.capitalize()} {labels[value]} is included.")
    return Reason(rule, cols, FAIL, f"Only for: {allowed}. You chose {labels[value]}.")


def _income(lo, hi, income) -> Reason:
    """Both limits are inclusive: income_min <= income <= income_max."""
    cols = ("income_min", "income_max")
    if lo == ANY and hi == ANY:
        return Reason("income", cols, PASS, "No income limit.", is_any=True)
    if income is not None:
        if isinstance(lo, int) and income < lo:
            return Reason("income", cols, FAIL,
                          f"Family income {rupees(income)} is below the minimum of {rupees(lo)}.")
        if isinstance(hi, int) and income > hi:
            return Reason("income", cols, FAIL,
                          f"Family income {rupees(income)} is above the limit of {rupees(hi)}.")
    if lo is None or hi is None:
        what = ("Income limit" if lo is None and hi is None
                else "Lowest income allowed" if lo is None else "Income limit")
        return Reason("income", cols, UNKNOWN, f"{what}: {CHECK_OFFICIAL}")
    if lo == ANY:  # only an upper limit, as most schemes have
        if income is None:
            return Reason("income", cols, UNKNOWN,
                          f"Add your family income. The limit is {rupees(hi)} a year.")
        return Reason("income", cols, PASS,
                      f"Family income {rupees(income)} is within the limit of {rupees(hi)}.")
    limits = f"at least {rupees(lo)}" + (f" and at most {rupees(hi)}" if hi != ANY else "")
    if income is None:
        return Reason("income", cols, UNKNOWN, f"Add your family income. It must be {limits} a year.")
    return Reason("income", cols, PASS, f"Family income {rupees(income)} is {limits}.")


def _ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _marks(cell, marks) -> Reason:
    cols = ("marks_min",)
    if cell == ANY:
        return Reason("marks", cols, PASS, "No minimum marks.", is_any=True)
    if cell is None:
        return Reason("marks", cols, UNKNOWN, f"Minimum marks: {CHECK_OFFICIAL}")
    if isinstance(cell, Percentile):  # cannot be checked from a percentage
        return Reason("marks", cols, UNKNOWN,
                      f"Check that your Class 12 result is above the {_ordinal(cell)} percentile of your board.")
    if marks is None:
        return Reason("marks", cols, UNKNOWN,
                      f"Add your marks in the last exam. The minimum is {_num(cell)}%.")
    if marks >= cell:
        return Reason("marks", cols, PASS,
                      f"Marks {_num(marks)}% meet the minimum of {_num(cell)}%.")
    return Reason("marks", cols, FAIL,
                  f"Marks {_num(marks)}% are below the minimum of {_num(cell)}%.")


def _age(lo, hi, age) -> Reason:
    cols = ("age_min", "age_max")
    if lo == ANY and hi == ANY:
        return Reason("age", cols, PASS, "No age limit.", is_any=True)
    if age is not None:
        if isinstance(lo, int) and age < lo:
            return Reason("age", cols, FAIL, f"Age {age} is below the minimum age of {lo}.")
        if isinstance(hi, int) and age > hi:
            return Reason("age", cols, FAIL, f"Age {age} is above the maximum age of {hi}.")
    if lo is None or hi is None:
        what = ("Age limit" if lo is None and hi is None
                else "Minimum age" if lo is None else "Maximum age")
        return Reason("age", cols, UNKNOWN, f"{what}: {CHECK_OFFICIAL}")
    limits = " and ".join(
        t for t in (f"at least {lo}" if lo != ANY else "", f"at most {hi}" if hi != ANY else "") if t)
    if age is None:
        return Reason("age", cols, UNKNOWN, f"Add your age. It must be {limits}.")
    return Reason("age", cols, PASS, f"Age {age} is {limits}.")


def _group(rule, cell, value, who) -> Reason:
    cols = (rule,)
    if cell == ANY:
        return Reason(rule, cols, PASS, f"Open to students whether or not they {who}.", is_any=True)
    if cell is None:
        return Reason(rule, cols, UNKNOWN, f"{rule.capitalize()} rule: {CHECK_OFFICIAL}")
    if value is None:
        return Reason(rule, cols, UNKNOWN, f"Only for students who {who}. Tell us if you do.")
    if value:
        return Reason(rule, cols, PASS, f"For students who {who}, as you said you do.")
    return Reason(rule, cols, FAIL, f"Only for students who {who}.")


def check(s: Scheme, d: Details) -> SchemeResult:
    reasons = (
        _list_rule("education", "education", s.education, d.education, EDUCATION_LABELS,
                   "education level", "Add what you are studying."),
        _list_rule("category", "categories", s.categories, d.category, CATEGORY_LABELS,
                   "category", "Add your category."),
        _list_rule("gender", "gender", s.gender, d.gender, GENDER_LABELS,
                   "gender", "Add your gender."),
        _income(s.income_min, s.income_max, d.income),
        _age(s.age_min, s.age_max, d.age),
        _marks(s.marks_min, d.marks),
        _group("disability", s.disability, d.disability, "have a disability"),
        _group("minority", s.minority, d.minority, "belong to a minority community"),
    )
    outcomes = {r.outcome for r in reasons}
    result = ("not_match" if FAIL in outcomes
              else "need_details" if UNKNOWN in outcomes
              else "likely_match")
    return SchemeResult(s, result, reasons)


# --------------------------------------------------------------- ordering

def availability(s: Scheme, today: date) -> str:
    if s.status == "closed" or (s.deadline and s.deadline < today):
        return "closed"
    if s.opens and s.opens > today:
        return "upcoming"
    return "open"


def match(schemes: list[Scheme], d: Details, today: date) -> dict[str, list[SchemeResult]]:
    """Group results as likely_match, need_details, not_match, each in display order:
    open before closed, more specific rules passed first, nearest deadline, then name."""
    groups: dict[str, list[SchemeResult]] = {k: [] for k in RESULT_ORDER}
    for s in schemes:
        r = check(s, d)
        groups[r.result].append(r)
    for results in groups.values():
        results.sort(key=lambda r: (
            availability(r.scheme, today) == "closed",
            -r.specific_passed,
            r.scheme.deadline or date.max,
            r.scheme.name,
        ))
    return groups
