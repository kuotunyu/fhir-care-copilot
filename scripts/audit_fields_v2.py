"""Replay historical Synthea reports offline. Print counts and source hashes only."""

import argparse
import hashlib
import json
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from fhir_copilot.eval.cases import generate_cases
from fhir_copilot.eval.field_audit import Fact, replay
from fhir_copilot.store import LocalBundleFHIRStore
from fhir_copilot.tools import GetRecentObservationsInput, get_recent_observations

ROOT = Path(__file__).resolve().parents[1]
ZIP_SHA256 = "a6fc595d9c0f4c646746af42f861b5a12d03c856af158dd837c764dfb81b66f8"
REPORTS = ("eval_gemini_full", "eval_openai_full", "eval_openai_nano_full")
CATEGORIES = ("observation", "condition", "medication", "careplan")


def audit(directory: Path) -> dict[str, Any]:
    store = LocalBundleFHIRStore(directory)
    refs = {
        c.case_id: c
        for c in generate_cases(store, out_of_scope_count=0)
        if c.category in CATEGORIES
    }
    if any(sum(c.category == cat for c in refs.values()) != 45 for cat in CATEGORIES):
        raise ValueError("Unexpected reference cohort")
    values = {}
    for key, case in refs.items():
        if case.category == "observation":
            obs = get_recent_observations(
                store, GetRecentObservationsInput(patient_id=case.patient_id, limit=5)
            ).observations
            values[key] = [Fact(o.display, o.value_display, o.effective_date) for o in obs]
    summaries = {}
    for name in REPORTS:
        raw = (ROOT / "reports" / f"{name}.json").read_bytes()
        rows = json.loads(raw)["results"]
        if len(rows) != 220:
            raise ValueError("Unexpected report length")
        summaries[name] = {
            "sha256": hashlib.sha256(raw).hexdigest(),
            "counts": replay(rows, refs, values),
        }
    return {"version": 2, "synthea_sha256": ZIP_SHA256, "reports": summaries}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="Original Synthea FHIR R4 Sep 2019 ZIP")
    args = parser.parse_args()
    with args.archive.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != ZIP_SHA256:
            raise ValueError("Unexpected Synthea archive")
        with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(stream) as archive:
            directory = Path(tmp)
            names = sorted(
                (
                    n
                    for n in archive.namelist()
                    if n.endswith(".json")
                    and not Path(n).name.startswith(("hospital", "practitioner"))
                ),
                key=lambda n: Path(n).name,
            )
            for name in names[:100]:
                with (directory / Path(name).name).open("xb") as dest:
                    dest.write(archive.read(name))
            print(json.dumps(audit(directory), sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
