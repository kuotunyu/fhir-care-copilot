"""Mixed precision must preserve evidence order in both read-only tools."""

import json
from pathlib import Path

from fhir_copilot.fhir_utils import datetime_sort_key
from fhir_copilot.store import LocalBundleFHIRStore
from fhir_copilot.tools import (
    GetCarePlanTimelineInput,
    GetRecentObservationsInput,
    get_care_plan_timeline,
    get_recent_observations,
)


def test_partial_dates_precede_more_precise_values_in_the_same_utc_bucket() -> None:
    ordered = [
        None,
        "2026",
        "2026-01",
        "2026-01-01",
        "2026-01-01T00:00:00Z",
        "2026-01-02T01:00:00+08:00",
        "2026-01-02",
    ]
    assert sorted(reversed(ordered), key=datetime_sort_key) == ordered
    assert datetime_sort_key("2026-02-30") == datetime_sort_key(None)
    assert datetime_sort_key("2026-13") == datetime_sort_key(None)
    assert datetime_sort_key("2026-01-01T01:00:00") > datetime_sort_key("2026-01-01")


def test_mixed_bundle_preserves_dates_evidence_and_limit(tmp_path: Path) -> None:
    dates = ["2026-01-02", None, "2026-01-02T01:00:00+08:00", "2026-01-02T00:00:00Z"]
    rows: list[dict[str, object]] = [{"resourceType": "Patient", "id": "synthetic"}]
    for i, value in enumerate(dates):
        plan = {"start": value} if value else {}
        obs = {"effectiveDateTime": value} if value else {}
        rows.append({"resourceType": "CarePlan", "id": f"c{i}", "period": plan})
        rows.append({"resourceType": "Observation", "id": f"o{i}", **obs})
    bundle = {
        "resourceType": "Bundle",
        "type": "transaction",
        "entry": [{"resource": r} for r in rows],
    }
    (tmp_path / "case.json").write_text(json.dumps(bundle), encoding="utf-8")
    store = LocalBundleFHIRStore(tmp_path)
    plans = get_care_plan_timeline(store, GetCarePlanTimelineInput(patient_id="synthetic"))
    assert plans.ok
    assert plans.ordering_note and "UTC" in plans.ordering_note
    assert [p.period_start for p in plans.care_plans] == [None, dates[2], dates[0], dates[3]]
    assert [e.resource_id for e in plans.evidence] == ["c1", "c2", "c0", "c3"]
    recent = get_recent_observations(
        store, GetRecentObservationsInput(patient_id="synthetic", limit=2)
    )
    assert recent.ok
    assert recent.ordering_note and "UTC" in recent.ordering_note
    assert [o.effective_date for o in recent.observations] == [dates[3], dates[0]]
    assert [e.resource_id for e in recent.evidence] == ["o3", "o0"]


def test_unzoned_observations_keep_wall_order_before_limit(tmp_path: Path) -> None:
    dates = ["2015-06-01T09:00:00", "2026-06-01T09:00:00", "2026-06-01T08:00:00"]
    rows: list[dict[str, object]] = [{"resourceType": "Patient", "id": "synthetic"}]
    for i, value in enumerate(dates):
        rows.append({"resourceType": "Observation", "id": f"o{i}", "effectiveDateTime": value})
    bundle = {
        "resourceType": "Bundle",
        "type": "transaction",
        "entry": [{"resource": r} for r in rows],
    }
    (tmp_path / "case.json").write_text(json.dumps(bundle), encoding="utf-8")
    store = LocalBundleFHIRStore(tmp_path)
    recent = get_recent_observations(
        store, GetRecentObservationsInput(patient_id="synthetic", limit=1)
    )
    assert recent.observations[0].effective_date == dates[1]
    assert recent.evidence[0].resource_id == "o1"
    assert recent.ordering_note and "UTC" in recent.ordering_note


def test_invalid_date_shapes_do_not_become_real_dates() -> None:
    for invalid in ("2026-W01-1", "20260101T080000Z", "2026-01-01X13:00:00Z"):
        assert datetime_sort_key(invalid) == datetime_sort_key(None)
    assert datetime_sort_key(42) == datetime_sort_key(None)
    assert datetime_sort_key("2026-04-30T23:30:00-04:00") > datetime_sort_key(
        "2026-05-01T00:00:00Z"
    )
