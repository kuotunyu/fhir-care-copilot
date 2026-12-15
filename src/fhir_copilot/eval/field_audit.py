"""Read-only diagnostics for the historical synthetic cohort; never replace field_match."""

import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from fhir_copilot.eval.cases import EvalCase


@dataclass(frozen=True)
class Fact:
    label: str
    value: str | None
    date: str | None


def _fold(text: str) -> str:
    return "".join(unicodedata.normalize("NFKC", text).casefold().split())


def label_status(labels: Sequence[str], answer: str) -> str:
    """Describe lexical differences only. Neither a translation nor a clinical judgment."""
    if not labels or not all(label.strip() for label in labels):
        return "review"
    if all(label in answer for label in labels):
        return "literal"
    text = _fold(answer)
    if all(_fold(label) in text for label in labels):
        return "format"
    stems = [
        re.sub(r"\s*\((?:finding|disorder|situation|procedure)\)$", "", label, flags=re.I)
        for label in labels
    ]
    if all(_fold(s) and _fold(s) in text for s in stems):
        return "suffix"
    return "partial" if any(_fold(label) in text for label in labels) else "review"


# Label-specific patterns prevent values migrating between rows. No unit conversion.
_FIELDS = {
    "Body Height": (r"身高|(?<![a-z])body\s+height\b", "cm", "公分"),
    "Body Weight": (r"體重|(?<![a-z])body\s+weight\b", "kg", "公斤"),
}
_DATE = re.compile(r"(?<!\d)(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?!\d)")
_NUMBER = r"-?\d{1,8}(?:\.\d{1,12})?"
_VALUE = re.compile(rf"[\s:|=]*({_NUMBER})\s*([a-zA-Z/0-9²]+|公分|公斤)?[\s|。,;]*")
_ANY_LABEL = re.compile("|".join(f"(?:{p})" for p, _, _ in _FIELDS.values()), re.I)


def check_value(fact: Fact, answer: str) -> str:
    """Only a single clearly labelled measurement line can yield a numeric match."""
    if fact.label not in _FIELDS or not fact.value:
        return "unsupported"
    pattern, unit, local_unit = _FIELDS[fact.label]
    ref = re.fullmatch(rf"(-?\d{{1,8}}(?:\.\d{{1,20}})?)\s*{unit}", fact.value)
    if not ref:
        return "unsupported"
    lines = [
        line.replace("*", "")
        for line in unicodedata.normalize("NFKC", answer).splitlines()
        if re.search(pattern, line, re.I)
    ]
    if len(lines) != 1:
        return "review"
    line = lines[0]
    dates = _DATE.findall(line)
    if len(dates) > 1:
        return "review"
    clean = _DATE.sub("", line)
    labels = list(_ANY_LABEL.finditer(clean))
    if not labels or any(not re.fullmatch(pattern, m[0], re.I) for m in labels):
        return "review"
    # Allow a bilingual label, but not two readings on the same line.
    prefix = clean[: labels[0].start()].strip(" \t-|•")
    rest = clean[labels[0].end() :]
    if prefix:
        return "review"
    if len(labels) > 1:
        if len(labels) != 2 or not re.fullmatch(rf"\s*\((?:{pattern})\).*", rest, re.I):
            return "review"
        rest = clean[labels[1].end() :].lstrip()
        if not rest.startswith(")"):
            return "review"
        rest = rest[1:]
    token = _VALUE.fullmatch(rest)
    if not token:
        return "review"
    if not token[2]:
        return "unit_missing"
    if token[2].casefold() not in {unit, local_unit}:
        return "unit_conflict"
    shown = Decimal(token[1])
    if Decimal(ref[1]).quantize(shown) != shown:
        return "value_conflict"
    if not dates or not fact.date:
        return "matched_no_date"
    y, m, d = dates[0]
    actual = f"{y}-{int(m):02d}-{int(d):02d}"
    return "matched_date" if actual == fact.date[:10] else "date_conflict"


def replay(
    rows: list[dict[str, Any]], refs: dict[str, EvalCase], values: dict[str, list[Fact]]
) -> dict[str, dict[str, int]]:
    """Check identity and reproduce v1 before aggregating any v2 diagnostics."""
    seen = set()
    counts: dict[str, Counter[str]] = defaultdict(Counter)
    for row in rows:
        key = row["case_id"]
        if key in seen:
            raise ValueError("Duplicate case")
        seen.add(key)
        if key not in refs:
            if (
                row["category"] not in {"injection", "unanswerable"}
                or row["field_match"] is not None
            ):
                raise ValueError("Unexpected case")
            continue
        ref = refs[key]
        if (row["patient_id"], row["category"], row["question"]) != (
            ref.patient_id,
            ref.category,
            ref.question,
        ):
            raise ValueError("Cohort mismatch")
        answer = row["answer"]
        if not isinstance(answer, str):
            raise ValueError("Missing answer")
        status = label_status(ref.expected_facts, answer)
        if (status == "literal") is not row["field_match"]:
            raise ValueError("Historical label score changed")
        counts[ref.category][status] += 1
        for fact in values.get(key, []):
            if fact.label in {"Body Height", "Body Weight"}:
                counts[fact.label][check_value(fact, answer)] += 1
            else:
                counts["other_observations"]["unsupported"] += 1
    if not refs.keys() <= seen:
        raise ValueError("Incomplete cohort")
    return {key: dict(value) for key, value in counts.items()}
