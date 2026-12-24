"""Test medication matching, therapy dates, exceptions, and unavailable-evidence outcomes."""

from datetime import date

from app.gaps.medication_gaps import (
    HF_MEDICATION_GROUPS,
    identify_medication_gaps,
)
from app.models import FHIRDataset
from app.services.report_service import build_medication_gap_report


TODAY = date(2025, 2, 1)
PATIENT_ID = "patient-1"


def _add(dataset, resource):
    dataset.add_resource(resource, None, "<test>")


def _dataset(with_lvef=True, lvef=35):
    dataset = FHIRDataset()
    _add(dataset, {"resourceType": "Patient", "id": PATIENT_ID})
    if with_lvef:
        _add(
            dataset,
            {
                "resourceType": "Observation",
                "id": "lvef",
                "status": "final",
                "subject": {"reference": "Patient/" + PATIENT_ID},
                "code": {
                    "coding": [
                        {"system": "http://loinc.org", "code": "10230-1"}
                    ]
                },
                "effectiveDateTime": "2025-01-15",
                "valueQuantity": {
                    "value": lvef,
                    "system": "http://unitsofmeasure.org",
                    "code": "%",
                },
            },
        )
    return dataset


def _medication(display, status="active", code="test-product", **overrides):
    return {
        "resourceType": "MedicationRequest",
        "id": display.lower().replace(" ", "-"),
        "status": status,
        "intent": "order",
        "authoredOn": "2025-01-01",
        "subject": {"reference": "Patient/" + PATIENT_ID},
        "medicationCodeableConcept": {
            "coding": [
                {
                    "system": "http://www.nlm.nih.gov/research/umls/rxnorm",
                    "code": code,
                    "display": display,
                }
            ],
            "text": display,
        },
        **overrides,
    }


def _findings(dataset):
    return identify_medication_gaps(
        dataset,
        today=TODAY,
        eligible_patient_ids={PATIENT_ID},
    )


def test_missing_raas_group_is_identified_for_patient_with_lvsd():
    dataset = _dataset()
    _add(dataset, _medication("bisoprolol 5 MG Oral Tablet"))

    findings = _findings(dataset)

    assert len(findings) == 1
    assert findings[0].status == "open"
    assert findings[0].evidence["medication_group"] == "raas-therapy"
    assert findings[0].evidence["requires_clinical_review"] is True


def test_missing_lvef_is_not_calculable_not_an_open_medication_gap():
    findings = _findings(_dataset(with_lvef=False))

    assert len(findings) == 1
    assert findings[0].title == "LVEF not documented"
    assert findings[0].status == "not_calculable"

    report = build_medication_gap_report(
        _dataset(with_lvef=False),
        as_of=TODAY,
        eligible_patient_ids={PATIENT_ID},
    )
    assert report["gap_count"] == 0
    assert report["gaps"] == []
    assert report["not_calculable_count"] == 1


def test_lvef_above_40_does_not_trigger_lvsd_medication_gaps():
    assert _findings(_dataset(lvef=55)) == []


def test_ingredient_matching_accepts_another_strength():
    dataset = _dataset()
    _add(dataset, _medication("carvedilol 6.25 MG Oral Tablet", code="another-product"))
    _add(dataset, _medication("lisinopril 40 MG Oral Tablet", code="another-strength"))

    assert _findings(dataset) == []


def test_metoprolol_tartrate_does_not_satisfy_q008_beta_blocker_group():
    dataset = _dataset()
    _add(dataset, _medication("metoprolol tartrate 50 MG Oral Tablet"))
    _add(dataset, _medication("losartan 50 MG Oral Tablet"))

    findings = _findings(dataset)

    assert len(findings) == 1
    assert findings[0].evidence["medication_group"] == "beta-blocker"


def test_metoprolol_succinate_satisfies_q008_beta_blocker_group():
    dataset = _dataset()
    _add(dataset, _medication("24 HR metoprolol succinate 100 MG Extended Release Oral Tablet"))
    _add(dataset, _medication("valsartan 160 MG Oral Tablet"))

    assert _findings(dataset) == []


def test_completed_order_counts_only_when_supply_covers_report_date():
    expired = _dataset()
    _add(expired, _medication("losartan 50 MG Oral Tablet"))
    _add(
        expired,
        _medication(
            "carvedilol 12.5 MG Oral Tablet",
            status="completed",
            dispenseRequest={
                "validityPeriod": {"start": "2025-01-01", "end": "2025-01-15"}
            },
        ),
    )
    assert len(_findings(expired)) == 1

    covered = _dataset()
    _add(covered, _medication("losartan 50 MG Oral Tablet"))
    _add(
        covered,
        _medication(
            "carvedilol 12.5 MG Oral Tablet",
            status="completed",
            dispenseRequest={
                "validityPeriod": {"start": "2025-01-01", "end": "2025-02-15"}
            },
        ),
    )
    assert _findings(covered) == []


def test_documented_exception_prevents_an_open_gap():
    dataset = _dataset()
    _add(dataset, _medication("lisinopril 20 MG Oral Tablet"))
    _add(
        dataset,
        {
            "resourceType": "Observation",
            "id": "documented-exception",
            "status": "final",
            "subject": {"reference": "Patient/" + PATIENT_ID},
            "code": {"coding": [{"code": "G8451"}]},
            "effectiveDateTime": "2025-01-20",
        },
    )

    assert _findings(dataset) == []


def test_allergy_alone_is_not_a_documented_exception():
    dataset = _dataset()
    _add(dataset, _medication("lisinopril 20 MG Oral Tablet"))
    _add(
        dataset,
        {
            "resourceType": "AllergyIntolerance",
            "id": "allergy",
            "patient": {"reference": "Patient/" + PATIENT_ID},
            "code": {"coding": [{"code": "G8451"}]},
        },
    )

    findings = _findings(dataset)

    assert len(findings) == 1
    assert findings[0].evidence["medication_group"] == "beta-blocker"


def test_future_medication_and_diuretic_group_are_not_used():
    dataset = _dataset()
    _add(dataset, _medication("losartan 50 MG Oral Tablet", authoredOn="2025-03-01"))
    assert len(_findings(dataset)) == 2
    assert "diuretic" not in HF_MEDICATION_GROUPS
