from datetime import date

from app.gaps.medication_gaps import identify_medication_gaps
from app.models import FHIRDataset


def medication_request(patient_id, medication_code):
    return {
        "resourceType": "MedicationRequest",
        "id": "request-{0}-{1}".format(patient_id, medication_code),
        "status": "active",
        "intent": "order",
        "authoredOn": "2025-01-01T10:00:00Z",
        "subject": {"reference": "Patient/{0}".format(patient_id)},
        "medicationCodeableConcept": {
            "coding": [{
                "system": "http://www.nlm.nih.gov/research/umls/rxnorm",
                "code": medication_code,
            }]
        },
    }


def test_missing_medication_groups_are_identified():
    dataset = FHIRDataset()
    dataset.add_resource(
        {"resourceType": "Patient", "id": "patient-1"},
        "urn:uuid:patient-1",
        "test.json",
    )
    dataset.add_resource(
        medication_request("patient-1", "200033"),
        "urn:uuid:request-beta",
        "test.json",
    )

    findings = identify_medication_gaps(
        dataset,
        today=date(2025, 2, 1),
        eligible_patient_ids={"patient-1"},
        medication_groups={
            "beta-blocker": {"200033"},
            "raas-therapy": {"314077"},
        },
    )

    assert len(findings) == 1
    assert findings[0].patient_id == "patient-1"
    assert findings[0].evidence["medication_group"] == "raas-therapy"
    assert findings[0].evidence["requires_clinical_review"] is True


def test_future_medication_request_is_ignored():
    dataset = FHIRDataset()
    dataset.add_resource(
        {"resourceType": "Patient", "id": "patient-1"},
        "urn:uuid:patient-1",
        "test.json",
    )
    dataset.add_resource(
        {
            **medication_request("patient-1", "200033"),
            "authoredOn": "2025-03-01T10:00:00Z",
        },
        "urn:uuid:future-request",
        "test.json",
    )

    findings = identify_medication_gaps(
        dataset,
        today=date(2025, 2, 1),
        eligible_patient_ids={"patient-1"},
        medication_groups={"beta-blocker": {"200033"}},
    )

    assert len(findings) == 1
