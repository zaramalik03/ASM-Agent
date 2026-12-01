from datetime import date, datetime
from typing import Dict, List, Optional, Set

from app.fhir.references import get_patient_for, resolve_reference
from app.models import FHIRDataset, GapFinding


RXNORM_SYSTEM = "http://www.nlm.nih.gov/research/umls/rxnorm"

HF_MEDICATION_GROUPS = {
    "beta-blocker": {"200033"},
    "raas-therapy": {"314077", "979492", "1656356"},
    "diuretic": {"313988"},
}

def parse_date(value: object) -> Optional[date]:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def _concept_codes(concept: object) -> Set[str]:
    if not isinstance(concept, dict):
        return set()

    codings = concept.get("coding", [])
    if not isinstance(codings, list):
        return set()

    codes = set()
    for coding in codings:
        if (
            isinstance(coding, dict)
            and coding.get("system") == RXNORM_SYSTEM
            and isinstance(coding.get("code"), str)
        ):
            codes.add(coding["code"])
    return codes


def _medication_request_codes(
    request: dict,
    by_type_and_id: Dict,
    by_full_url: Dict,
) -> Set[str]:
    direct_codes = _concept_codes(request.get("medicationCodeableConcept"))
    if direct_codes:
        return direct_codes

    medication_ref = request.get("medicationReference")
    reference = (
        medication_ref.get("reference")
        if isinstance(medication_ref, dict)
        else None
    )
    if not isinstance(reference, str):
        return set()

    resolved = resolve_reference(reference, by_type_and_id, by_full_url)
    medication = resolved["resource"]
    if resolved["status"] != "resolved" or not isinstance(medication, dict):
        return set()
    return _concept_codes(medication.get("code"))


def identify_medication_gaps(
    dataset: FHIRDataset,
    *,
    today: Optional[date] = None,
    eligible_patient_ids: Optional[Set[str]] = None,
    medication_groups: Optional[Dict[str, Set[str]]] = None,
) -> List[GapFinding]:
    report_date = today or date.today()
    eligible = eligible_patient_ids
    if eligible is None:
        eligible = {
            patient["id"]
            for patient in dataset.resources_by_type.get("Patient", [])
            if isinstance(patient.get("id"), str)
        }

    groups = medication_groups or HF_MEDICATION_GROUPS
    found_codes_by_patient = {patient_id: set() for patient_id in eligible}

    for request in dataset.resources_by_type.get("MedicationRequest", []):
        if request.get("status") not in {"active", "completed"}:
            continue
        if request.get("intent") not in {None, "order", "plan"}:
            continue

        authored_on = parse_date(request.get("authoredOn"))
        if authored_on is not None and authored_on > report_date:
            continue

        resolved = get_patient_for(
            request,
            dataset.by_type_and_id,
            dataset.by_full_url,
        )
        patient = resolved["resource"]
        if resolved["status"] != "resolved" or not isinstance(patient, dict):
            continue

        patient_id = patient.get("id")
        if not isinstance(patient_id, str) or patient_id not in eligible:
            continue

        found_codes_by_patient[patient_id].update(
            _medication_request_codes(
                request,
                dataset.by_type_and_id,
                dataset.by_full_url,
            )
        )

    findings = []
    for patient_id in sorted(eligible):
        found_codes = found_codes_by_patient[patient_id]
        for group_name, qualifying_codes in sorted(groups.items()):
            if found_codes.intersection(qualifying_codes):
                continue

            findings.append(GapFinding(
                gap_id="medication-gap:{0}:{1}".format(patient_id, group_name),
                patient_id=patient_id,
                rule_id="hf-potential-missing-medication",
                title="Potential missing {0} medication".format(group_name),
                status="open",
                evidence={
                    "as_of": report_date.isoformat(),
                    "medication_group": group_name,
                    "qualifying_rxnorm_codes": sorted(qualifying_codes),
                    "requires_clinical_review": True,
                },
            ))

    return findings
