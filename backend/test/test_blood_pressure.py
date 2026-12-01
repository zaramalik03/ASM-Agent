import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from app.fhir.parser import load_fhir_directory
from app.gaps.blood_pressure import evaluate_bp_gaps


def make_bundle(observation_dates):
    entries = [{
        "fullUrl": "urn:uuid:patient-1",
        "resource": {
            "resourceType": "Patient",
            "id": "patient-1",
            "name": [{"given": ["Alex"], "family": "Example"}],
        },
    }]
    for index, observed_on in enumerate(observation_dates):
        entries.append({
            "fullUrl": f"urn:uuid:observation-{index}",
            "resource": {
                "resourceType": "Observation",
                "id": f"observation-{index}",
                "status": "final",
                "effectiveDateTime": f"{observed_on}T12:00:00Z",
                "subject": {"reference": "urn:uuid:patient-1"},
                "code": {"coding": [{"code": "85354-9"}]},
            },
        })
    return {
        "resourceType": "Bundle",
        "entry": entries,
    }


class BloodPressureTests(unittest.TestCase):
    def evaluate_dates(self, observed_dates):
        with tempfile.TemporaryDirectory() as temp_dir:
            bundle_path = Path(temp_dir) / "bundle.json"
            bundle_path.write_text(json.dumps(make_bundle(observed_dates)))
            dataset = load_fhir_directory(temp_dir)

        return evaluate_bp_gaps(dataset, today=date(2025, 2, 1))

    def test_recent_reading_is_not_overdue(self):
        self.assertEqual(self.evaluate_dates(["2024-02-02"]), [])

    def test_reading_before_cutoff_is_overdue(self):
        findings = self.evaluate_dates(["2024-02-01"])

        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].patient_id, "patient-1")
        self.assertEqual(findings[0].evidence["last_bp_date"], "2024-02-01")

    def test_no_reading_is_reported_as_a_gap(self):
        findings = self.evaluate_dates([])

        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].title, "No recorded blood-pressure reading")

    def test_uses_latest_reading_for_patient(self):
        self.assertEqual(
            self.evaluate_dates(["2020-01-01", "2024-02-02"]),
            [],
        )


if __name__ == "__main__":
    unittest.main()
