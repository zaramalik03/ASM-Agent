from app.fhir.references import get_patient_for
from app.models import FHIRDataset

SNOMED_SYSTEM = "http://snomed.info/sct"
HEART_FAILURE_CODES = {"88805009"}


def _has_code(concept: object, system: str, codes: set[str]) -> bool:
    if not isinstance(concept, dict):
        return False

    codings = concept.get("coding", [])
    return (
        isinstance(codings, list)
        and any(
            isinstance(coding, dict)
            and coding.get("system") == system
            and coding.get("code") in codes
            for coding in codings
        )
    )


def identify_heart_failure_patients(dataset: FHIRDataset) -> set[str]:
    patient_ids = set()

    for condition in dataset.resources_by_type.get("Condition", []):
        if not _has_code(
            condition.get("code"),
            SNOMED_SYSTEM,
            HEART_FAILURE_CODES,
        ):
            continue

        if not _has_code(
            condition.get("clinicalStatus"),
            "http://terminology.hl7.org/CodeSystem/condition-clinical",
            {"active"},
        ):
            continue

        if not _has_code(
            condition.get("verificationStatus"),
            "http://terminology.hl7.org/CodeSystem/condition-ver-status",
            {"confirmed"},
        ):
            continue

        resolved = get_patient_for(
            condition,
            dataset.by_type_and_id,
            dataset.by_full_url,
        )
        patient = resolved.get("resource")

        if resolved.get("status") == "resolved" and isinstance(patient, dict):
            patient_id = patient.get("id")
            if isinstance(patient_id, str):
                patient_ids.add(patient_id)

    return patient_ids