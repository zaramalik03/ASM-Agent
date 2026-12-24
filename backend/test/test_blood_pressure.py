import unittest
from datetime import date
from app.gaps.bp_extractions import (
    DIASTOLIC_BP_CODE,
    LOINC_SYSTEM,
    MMHG_CODE,
    SYSTOLIC_BP_CODE,
    UCUM_SYSTEM,
    extract_bp_readings,
    is_bp_observation,
    latest_bp_by_patient,
)
from app.gaps.blood_pressure import evaluate_bp_gaps
from app.models import FHIRDataset


PATIENT_ID = "patient-1"
REPORT_DATE = date(2025, 2, 1)


def _quantity(value, *, unit_code=MMHG_CODE, system=UCUM_SYSTEM):
    return {
        "value": value,
        "unit": "mmHg",
        "system": system,
        "code": unit_code,
    }


def _coding(code):
    return {"coding": [{"system": LOINC_SYSTEM, "code": code}]}


def _component(code, value, *, unit_code=MMHG_CODE, system=UCUM_SYSTEM):
    return {
        "code": _coding(code),
        "valueQuantity": _quantity(
            value,
            unit_code=unit_code,
            system=system,
        ),
    }


def _panel_observation(
    observation_id,
    observed_on,
    systolic=120,
    diastolic=80,
    *,
    subject=None,
    systolic_unit_code=MMHG_CODE,
    systolic_system=UCUM_SYSTEM,
    diastolic_unit_code=MMHG_CODE,
    diastolic_system=UCUM_SYSTEM,
):
    observation = {
        "resourceType": "Observation",
        "id": observation_id,
        "status": "final",
        "effectiveDateTime": "{}T12:00:00Z".format(observed_on),
        "code": _coding("85354-9"),
        "component": [
            _component(
                SYSTOLIC_BP_CODE,
                systolic,
                unit_code=systolic_unit_code,
                system=systolic_system,
            ),
            _component(
                DIASTOLIC_BP_CODE,
                diastolic,
                unit_code=diastolic_unit_code,
                system=diastolic_system,
            ),
        ],
    }
    if subject is not None:
        observation["subject"] = subject
    else:
        observation["subject"] = {"reference": "Patient/{}".format(PATIENT_ID)}
    return observation


def _component_observation(observation_id, observed_on, code, value):
    return {
        "resourceType": "Observation",
        "id": observation_id,
        "status": "final",
        "effectiveDateTime": "{}T12:00:00Z".format(observed_on),
        "code": _coding(code),
        "valueQuantity": _quantity(value),
        "subject": {"reference": "Patient/{}".format(PATIENT_ID)},
    }


def _dataset(observations=()):
    dataset = FHIRDataset()
    dataset.add_resource(
        {
            "resourceType": "Patient",
            "id": PATIENT_ID,
            "birthDate": "1960-01-01",
        },
        None,
        "<test>",
    )
    for observation in observations:
        dataset.add_resource(observation, None, "<test>")
    return dataset


class BloodPressureTests(unittest.TestCase):
    def evaluate_observations(self, observations):
        return evaluate_bp_gaps(
            _dataset(observations),
            today=REPORT_DATE,
        )

    def test_detects_blood_pressure_panel_observation(self):
        observation = _panel_observation("panel", "2025-01-01")

        self.assertTrue(is_bp_observation(observation))

    def test_detects_systolic_only_observation(self):
        observation = _component_observation(
            "systolic",
            "2025-01-01",
            SYSTOLIC_BP_CODE,
            120,
        )

        self.assertTrue(is_bp_observation(observation))

    def test_detects_diastolic_only_observation(self):
        observation = _component_observation(
            "diastolic",
            "2025-01-01",
            DIASTOLIC_BP_CODE,
            80,
        )

        self.assertTrue(is_bp_observation(observation))

    def test_extracts_panel_systolic_and_diastolic_components(self):
        readings = extract_bp_readings(
            _dataset([_panel_observation("panel", "2025-01-01", 128, 82)]),
            as_of=REPORT_DATE,
        )

        self.assertEqual(len(readings), 1)
        self.assertEqual(readings[0].systolic, 128)
        self.assertEqual(readings[0].diastolic, 82)

    def test_combines_systolic_and_diastolic_observations_on_same_date(self):
        dataset = _dataset(
            [
                _component_observation(
                    "systolic",
                    "2025-01-01",
                    SYSTOLIC_BP_CODE,
                    128,
                ),
                _component_observation(
                    "diastolic",
                    "2025-01-01",
                    DIASTOLIC_BP_CODE,
                    82,
                ),
            ]
        )

        readings = extract_bp_readings(dataset, as_of=REPORT_DATE)

        self.assertEqual(len(readings), 1)
        self.assertEqual(readings[0].systolic, 128)
        self.assertEqual(readings[0].diastolic, 82)
        self.assertEqual(
            set(readings[0].observation_ids),
            {"systolic", "diastolic"},
        )

    def test_uses_latest_valid_observation_from_different_dates(self):
        dataset = _dataset(
            [
                _panel_observation("older", "2024-01-01", 125, 78),
                _panel_observation("newer", "2025-01-01", 132, 84),
            ]
        )

        latest = latest_bp_by_patient(
            extract_bp_readings(dataset, as_of=REPORT_DATE)
        )

        self.assertEqual(latest[PATIENT_ID].observed_on, date(2025, 1, 1))
        self.assertEqual(latest[PATIENT_ID].systolic, 132)
        self.assertEqual(latest[PATIENT_ID].diastolic, 84)

    def test_observation_with_non_mm_hg_unit_is_ignored(self):
        dataset = _dataset(
            [
                _panel_observation(
                    "invalid-unit",
                    "2025-01-31",
                    systolic_unit_code="kPa",
                    systolic_system=UCUM_SYSTEM,
                    diastolic_unit_code="kPa",
                    diastolic_system=UCUM_SYSTEM,
                )
            ]
        )

        readings = extract_bp_readings(dataset, as_of=REPORT_DATE)
        findings = evaluate_bp_gaps(dataset, today=REPORT_DATE)

        self.assertEqual(readings, [])
        self.assertEqual(len(findings), 1)
        self.assertIsNone(findings[0].evidence["last_bp_date"])

    def test_future_dated_observation_is_ignored(self):
        dataset = _dataset(
            [
                _panel_observation("future", "2025-02-02", 130, 80),
            ]
        )

        readings = extract_bp_readings(dataset, as_of=REPORT_DATE)
        findings = evaluate_bp_gaps(dataset, today=REPORT_DATE)

        self.assertEqual(readings, [])
        self.assertEqual(len(findings), 1)
        self.assertEqual(
            findings[0].title,
            "Blood pressure monitoring reminder: no valid reading documented",
        )

    def test_observation_without_patient_reference_is_ignored(self):
        observation = _panel_observation(
            "orphan",
            "2025-01-31",
            subject=None,
        )
        observation.pop("subject")
        dataset = _dataset([observation])

        readings = extract_bp_readings(dataset, as_of=REPORT_DATE)
        findings = evaluate_bp_gaps(dataset, today=REPORT_DATE)

        self.assertEqual(readings, [])
        self.assertEqual(len(findings), 1)
        self.assertIsNone(findings[0].evidence["last_bp_date"])

    def test_missing_bp_observations_are_reported_as_a_gap(self):
        findings = self.evaluate_observations([])

        self.assertEqual(len(findings), 1)
        self.assertEqual(
            findings[0].title,
            "Blood pressure monitoring reminder: no valid reading documented",
        )
        self.assertEqual(
            findings[0].evidence["source_observation_ids"],
            [],
        )

    def test_reading_exactly_365_days_old_is_not_overdue(self):
        # 2025-02-01 minus 365 days is 2024-02-02 (leap-year aware).
        findings = self.evaluate_observations(
            [_panel_observation("at-cutoff", "2024-02-02")]
        )

        self.assertEqual(findings, [])

    def test_reading_one_day_older_than_365_days_is_overdue(self):
        findings = self.evaluate_observations(
            [_panel_observation("before-cutoff", "2024-02-01")]
        )

        self.assertEqual(len(findings), 1)
        self.assertEqual(
            findings[0].evidence["last_bp_date"],
            "2024-02-01",
        )
        self.assertEqual(
            findings[0].evidence["source_observation_ids"],
            ["before-cutoff"],
        )

    def test_overdue_output_is_a_reminder_and_does_not_reference_q236(self):
        findings = self.evaluate_observations([])
        serialized = str([finding.to_dict() for finding in findings])

        self.assertIn("monitoring reminder", serialized.lower())
        self.assertNotIn("Q236", serialized)


if __name__ == "__main__":
    unittest.main()
