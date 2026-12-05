from datetime import date

from app.gaps.measure_q005 import calculate_q005
from app.models import FHIRDataset


def _add_resource(dataset, resource):
    dataset.add_resource(resource, None, "<test>")


def _outpatient_dataset(lvef_value=40, medication=True):
    dataset = FHIRDataset()
    patient_id = "patient-1"
    _add_resource(
        dataset,
        {
            "resourceType": "Patient",
            "id": patient_id,
            "birthDate": "2008-03-10",
        },
    )
    _add_resource(
        dataset,
        {
            "resourceType": "Condition",
            "id": "condition-1",
            "subject": {"reference": "Patient/" + patient_id},
            "clinicalStatus": {
                "coding": [
                    {
                        "system": "http://terminology.hl7.org/CodeSystem/condition-clinical",
                        "code": "active",
                    }
                ]
            },
            "verificationStatus": {
                "coding": [
                    {
                        "system": "http://terminology.hl7.org/CodeSystem/condition-ver-status",
                        "code": "confirmed",
                    }
                ]
            },
            "code": {
                "coding": [
                    {"system": "http://snomed.info/sct", "code": "88805009"}
                ]
            },
            "onsetDateTime": "2025-01-01",
        },
    )
    _add_resource(
        dataset,
        {
            "resourceType": "Observation",
            "id": "ef-1",
            "subject": {"reference": "Patient/" + patient_id},
            "status": "final",
            "code": {
                "coding": [{"system": "http://loinc.org", "code": "10230-1"}]
            },
            "effectiveDateTime": "2025-11-01",
            "valueQuantity": {
                "value": lvef_value,
                "unit": "%",
                "system": "http://unitsofmeasure.org",
                "code": "%",
            },
        },
    )
    for encounter_id, encounter_date, code in (
        ("encounter-1", "2026-03-10", "TEST-OUTPATIENT-A"),
        ("encounter-2", "2026-04-15", "TEST-OUTPATIENT-B"),
    ):
        _add_resource(
            dataset,
            {
                "resourceType": "Encounter",
                "id": encounter_id,
                "subject": {"reference": "Patient/" + patient_id},
                "status": "finished",
                "type": [
                    {
                        "coding": [
                            {
                                "system": "http://www.ama-assn.org/go/cpt",
                                "code": code,
                            }
                        ]
                    }
                ],
                "period": {"start": encounter_date},
            },
        )
    if medication:
        _add_resource(
            dataset,
            {
                "resourceType": "MedicationRequest",
                "id": "medication-1",
                "subject": {"reference": "Patient/" + patient_id},
                "status": "completed",
                "intent": "order",
                "authoredOn": "2026-03-10",
                "medicationCodeableConcept": {
                    "coding": [
                        {
                            "system": "http://www.nlm.nih.gov/research/umls/rxnorm",
                            "code": "314077",
                            "display": "lisinopril 20 MG Oral Tablet",
                        }
                    ]
                },
            },
        )
    return dataset


def _calculate(dataset):
    return calculate_q005(
        dataset,
        date(2026, 1, 1),
        date(2026, 12, 31),
        outpatient_cpt_codes={"TEST-OUTPATIENT-A", "TEST-OUTPATIENT-B"},
        inpatient_discharge_cpt_codes=set(),
        heart_failure_icd_codes=set(),
    )


def test_q005_counts_an_outpatient_patient_once_and_recognizes_medication():
    result = _calculate(_outpatient_dataset())

    assert result["initial_population"] == 1
    assert result["denominator"] == 1
    assert result["numerator"] == 1
    assert result["performance_rate"] == 100.0
    assert result["patient_results"][0]["criteria"] == "outpatient"


def test_q005_requires_lvef_at_or_below_40_percent():
    result = _calculate(_outpatient_dataset(lvef_value=41, medication=False))

    assert result["denominator"] == 0
    assert result["performance_rate"] is None
    assert result["status"] == "not_calculable"


def test_q005_marks_zero_denominator_when_fixture_lacks_cpt_encounters():
    dataset = _outpatient_dataset()
    for encounter in dataset.resources_by_type["Encounter"]:
        encounter["type"] = [
            {
                "coding": [
                    {"system": "http://snomed.info/sct", "code": "162673000"}
                ]
            }
        ]

    result = _calculate(dataset)

    assert result["denominator"] == 0
    assert result["status"] == "not_calculable"
    assert any("No encounters with recognized CPT coding" in issue for issue in result["issues"])


def test_q005_handles_a_documented_denominator_exception_without_dividing_by_zero():
    dataset = _outpatient_dataset(medication=False)
    _add_resource(
        dataset,
        {
            "resourceType": "Observation",
            "id": "exception-1",
            "subject": {"reference": "Patient/patient-1"},
            "status": "final",
            "code": {"coding": [{"code": "G2093"}]},
            "effectiveDateTime": "2026-03-10",
        },
    )

    result = _calculate(dataset)

    assert result["denominator_exceptions"] == 1
    assert result["performance_rate"] is None
    assert result["status"] == "not_calculable"


def test_q005_supports_an_inpatient_discharge_case():
    dataset = _outpatient_dataset()
    dataset.resources_by_type["Encounter"] = [dataset.resources_by_type["Encounter"][0]]
    dataset.resources_by_type["Encounter"][0]["type"] = [
        {"coding": [{"system": "http://www.ama-assn.org/go/cpt", "code": "TEST-DISCHARGE"}]}
    ]
    result = calculate_q005(
        dataset,
        date(2026, 1, 1),
        date(2026, 12, 31),
        outpatient_cpt_codes=set(),
        inpatient_discharge_cpt_codes={"TEST-DISCHARGE"},
        heart_failure_icd_codes=set(),
    )

    assert result["strata"]["inpatient_discharge_cases"] == 1
    assert result["numerator"] == 1
    assert result["patient_results"][0]["criteria"] == "inpatient_discharge"


def test_q005_applies_the_documented_transplant_or_lvad_exclusion():
    dataset = _outpatient_dataset()
    _add_resource(
        dataset,
        {
            "resourceType": "Observation",
            "id": "exclusion-1",
            "subject": {"reference": "Patient/patient-1"},
            "status": "final",
            "code": {"coding": [{"code": "M1151"}]},
            "effectiveDateTime": "2025-01-01",
        },
    )

    result = _calculate(dataset)

    assert result["denominator"] == 1
    assert result["denominator_exclusions"] == 1
    assert result["performance_rate"] is None


def test_q005_rejects_reversed_performance_period():
    try:
        calculate_q005(
            FHIRDataset(),
            date(2026, 12, 31),
            date(2026, 1, 1),
            outpatient_cpt_codes=set(),
            inpatient_discharge_cpt_codes=set(),
            heart_failure_icd_codes=set(),
        )
    except ValueError as error:
        assert str(error) == "performance_start must be on or before performance_end"
    else:
        raise AssertionError("Expected invalid performance period to raise ValueError")
