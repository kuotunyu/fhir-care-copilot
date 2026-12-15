"""Offline regression cases, no real patient records."""

from dataclasses import replace
from typing import Any

import pytest

from fhir_copilot.eval.cases import EvalCase
from fhir_copilot.eval.field_audit import Fact, check_value, label_status, replay

HEIGHT = Fact("Body Height", "173.901891 cm", "2025-01-02T10:00:00Z")


@pytest.mark.parametrize(
    ("answer", "status"),
    [
        ("2025-01-02 身高\uff1a173.90 cm", "matched_date"),
        ("**身高 (Body Height)**\uff1a173.9 cm", "matched_no_date"),
        ("Body Height", "review"),
        ("身高\uff1a173.9", "unit_missing"),
        ("身高\uff1a173.9 kg", "unit_conflict"),
        ("身高\uff1a84.2 cm\n體重\uff1a173.9 kg", "value_conflict"),
        ("身高\uff1a173.9 cm\uff0c2024-01-02", "date_conflict"),
        ("身高\uff1a173.9 cm\n身高\uff1a174.9 cm", "review"),
        ("身高\uff1a未提供\uff0c體重\uff1a173.9 kg", "review"),
        ("體重\uff1a173.9 kg", "review"),
        ("2024-01-02 與 2025-01-02 身高\uff1a173.9 cm", "review"),
        ("身高\uff1a173.9 cm/kg", "unit_conflict"),
        ("身高\uff1a173.9 cm 或 200 cm", "review"),
        ("身高\uff1a未量測", "review"),
    ],
)
def test_label_value_unit_and_date(answer: str, status: str) -> None:
    assert check_value(HEIGHT, answer) == status


def test_unknown_and_partial_answers_do_not_become_full_matches() -> None:
    assert check_value(replace(HEIGHT, label="Unknown"), "Unknown: 173.9 cm") == "unsupported"
    assert (
        check_value(Fact("Body Weight", "61.35 kg", None), "體重\uff1a61.35 公斤")
        == "matched_no_date"
    )
    assert label_status(["Example (finding)"], "example") == "suffix"
    assert label_status(["A", "B"], "A") == "partial"
    assert label_status(["A", "B"], "a b") == "format"
    assert label_status(["Prediabetes"], "糖尿病前期 (Prediabetes)") == "literal"
    assert label_status(["A"], "未知") == "review"
    assert label_status([], "") == "review"


def test_replay_requires_identical_cohort_and_historical_score() -> None:
    case = EvalCase(
        case_id="demo",
        patient_id="synthetic",
        question="Height?",
        category="observation",
        expected_refused=False,
        expected_facts=[HEIGHT.label],
    )
    refs = {case.case_id: case}
    values = {case.case_id: [HEIGHT]}
    row: dict[str, Any] = {**case.model_dump(), "answer": "Body Height", "field_match": True}
    assert replay([row], refs, values) == {
        "observation": {"literal": 1},
        "Body Height": {"review": 1},
    }
    for rows in (
        [],
        [row, row],
        *[
            [{**row, field: value}]
            for field, value in (
                ("question", "Weight?"),
                ("patient_id", "other"),
                ("category", "condition"),
                ("case_id", "other"),
                ("field_match", False),
                ("answer", None),
            )
        ],
    ):
        with pytest.raises(ValueError):
            replay(rows, refs, values)
