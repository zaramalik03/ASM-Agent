from datetime import date

from app.gaps.measure_q008 import calculate_q008
from app.gaps.measure_q236 import calculate_q236
from app.gaps.measure_q377 import calculate_q377
from app.gaps.measure_q492 import calculate_q492
from app.models import FHIRDataset


PATIENT_ID = "patient-1"
OUTPATIENT_CPT = "TEST-OUTPATIENT"
INSTRUMENT_ID = "https://example.test/questionnaire/kccq-12"


def _add(dataset, resource):
    dataset.add_resource(resource, None, "<test>")


def _base_dataset():
    dataset = FHIRDataset()
    _add(
        dataset,
        {
            "resourceType": "Patient",
            "id": PATIENT_ID,
            "birthDate": "1970-06-15",
        },
    )
    return dataset


def _add_condition(dataset, code, system):
    _add(
        dataset,
        {
            "resourceType": "Condition",
            "id": "condition-" + code,
            "subject": {"reference": "Patient/" + PATIENT_ID},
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
            "code": {"coding": [{"system": system, "code": code}]},
            "onsetDateTime": "2025-01-01",
        },
    )


def _add_encounter(dataset, encounter_id, on_date, code=OUTPATIENT_CPT):
    _add(
        dataset,
        {
            "resourceType": "Encounter",
            "id": encounter_id,
            "subject": {"reference": "Patient/" + PATIENT_ID},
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
            "period": {"start": on_date},
        },
    )


def test_q008_recognizes_configured_rxnorm_beta_blocker_for_eligible_hf_patient():
    dataset = _base_dataset()
    _add_condition(dataset, "88805009", "http://snomed.info/sct")
    _add(
        dataset,
        {
            "resourceType": "Observation",
            "id": "lvsd-qdc",
            "subject": {"reference": "Patient/" + PATIENT_ID},
            "status": "final",
            "code": {"coding": [{"code": "G8923"}]},
            "effectiveDateTime": "2025-11-01",
        },
    )
    _add_encounter(dataset, "outpatient-1", "2026-03-10")
    _add_encounter(dataset, "outpatient-2", "2026-04-15")
    _add(
        dataset,
        {
            "resourceType": "MedicationRequest",
            "id": "beta-blocker",
            "subject": {"reference": "Patient/" + PATIENT_ID},
            "status": "active",
            "intent": "order",
            "authoredOn": "2026-03-10",
            "medicationCodeableConcept": {
                "coding": [
                    {
                        "system": "http://www.nlm.nih.gov/research/umls/rxnorm",
                        "code": "12345",
                        "display": "example medication",
                    }
                ]
            },
        },
    )

    result = calculate_q008(
        dataset,
        date(2026, 1, 1),
        date(2026, 12, 31),
        outpatient_cpt_codes={OUTPATIENT_CPT},
        inpatient_discharge_cpt_codes=set(),
        heart_failure_icd_codes=set(),
        beta_blocker_rxnorm_codes={"12345"},
    )

    assert result["denominator"] == 1
    assert result["numerator"] == 1
    assert result["patient_results"][0]["outcome"] == "performance_met"


def _add_bp_panel(dataset, observation_id, on_date, systolic, diastolic):
    _add(
        dataset,
        {
            "resourceType": "Observation",
            "id": observation_id,
            "subject": {"reference": "Patient/" + PATIENT_ID},
            "status": "final",
            "effectiveDateTime": on_date,
            "code": {
                "coding": [
                    {"system": "http://loinc.org", "code": "85354-9"}
                ]
            },
            "component": [
                {
                    "code": {
                        "coding": [
                            {"system": "http://loinc.org", "code": "8480-6"}
                        ]
                    },
                    "valueQuantity": {
                        "value": systolic,
                        "system": "http://unitsofmeasure.org",
                        "code": "mm[Hg]",
                    },
                },
                {
                    "code": {
                        "coding": [
                            {"system": "http://loinc.org", "code": "8462-4"}
                        ]
                    },
                    "valueQuantity": {
                        "value": diastolic,
                        "system": "http://unitsofmeasure.org",
                        "code": "mm[Hg]",
                    },
                },
            ],
        },
    )


def test_q236_uses_lowest_same_day_values_from_latest_bp_date():
    dataset = _base_dataset()
    _add_condition(dataset, "59621000", "http://snomed.info/sct")
    _add_encounter(dataset, "visit", "2026-02-01")
    _add_bp_panel(dataset, "older-bp", "2026-01-15", 120, 80)
    _add_bp_panel(dataset, "higher-bp", "2026-02-01", 145, 91)
    _add_bp_panel(dataset, "lower-bp", "2026-02-01", 135, 85)

    result = calculate_q236(
        dataset,
        date(2026, 1, 1),
        date(2026, 12, 31),
        qualifying_cpt_codes={OUTPATIENT_CPT},
        hypertension_icd_codes=set(),
    )

    assert result["denominator"] == 1
    assert result["numerator"] == 1
    assert result["patient_results"][0]["systolic"] == 135
    assert result["patient_results"][0]["diastolic"] == 85


def test_q377_requires_same_supported_instrument_for_follow_up():
    dataset = _base_dataset()
    _add_condition(dataset, "88805009", "http://snomed.info/sct")
    _add_encounter(dataset, "visit-1", "2026-02-10")
    _add_encounter(dataset, "visit-2", "2026-04-15")
    for response_id, authored, instrument in (
        ("initial", "2026-02-01", INSTRUMENT_ID),
        ("follow-up", "2026-04-01", INSTRUMENT_ID),
    ):
        _add(
            dataset,
            {
                "resourceType": "QuestionnaireResponse",
                "id": response_id,
                "subject": {"reference": "Patient/" + PATIENT_ID},
                "status": "completed",
                "authored": authored,
                "questionnaire": instrument,
            },
        )

    result = calculate_q377(
        dataset,
        date(2026, 1, 1),
        date(2026, 12, 31),
        outpatient_cpt_codes={OUTPATIENT_CPT},
        heart_failure_icd_codes=set(),
        functional_status_instrument_ids={INSTRUMENT_ID},
        exclusion_codes=set(),
    )

    assert result["denominator"] == 1
    assert result["numerator"] == 1
    assert result["patient_results"][0]["functional_status_assessment_pair_found"]


def test_q377_does_not_pair_different_functional_status_instruments():
    dataset = _base_dataset()
    _add_condition(dataset, "88805009", "http://snomed.info/sct")
    _add_encounter(dataset, "visit-1", "2026-02-10")
    _add_encounter(dataset, "visit-2", "2026-04-15")
    for response_id, authored, instrument in (
        ("initial", "2026-02-01", INSTRUMENT_ID),
        ("follow-up", "2026-04-01", "https://example.test/questionnaire/other"),
    ):
        _add(
            dataset,
            {
                "resourceType": "QuestionnaireResponse",
                "id": response_id,
                "subject": {"reference": "Patient/" + PATIENT_ID},
                "status": "completed",
                "authored": authored,
                "questionnaire": instrument,
            },
        )

    result = calculate_q377(
        dataset,
        date(2026, 1, 1),
        date(2026, 12, 31),
        outpatient_cpt_codes={OUTPATIENT_CPT},
        heart_failure_icd_codes=set(),
        functional_status_instrument_ids={
            INSTRUMENT_ID,
            "https://example.test/questionnaire/other",
        },
        exclusion_codes=set(),
    )

    assert result["denominator"] == 1
    assert result["numerator"] == 0


def test_q492_stays_not_calculable_even_if_claim_resources_exist():
    dataset = _base_dataset()
    _add(
        dataset,
        {
            "resourceType": "Claim",
            "id": "synthetic-claim",
            "status": "active",
            "type": {"coding": [{"code": "institutional"}]},
        },
    )

    result = calculate_q492(dataset, date(2026, 1, 1), date(2026, 12, 31))

    assert result["status"] == "not_calculable"
    assert result["performance_rate"] is None
    assert result["claims_resources_observed"]["Claim"] == 1
