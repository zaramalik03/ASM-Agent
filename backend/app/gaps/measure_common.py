from datetime import date, datetime
from typing import Any, Dict, List, Optional, Set, Tuple

from app.fhir.references import get_patient_for, resolve_reference
from app.models import FHIRDataset


SNOMED_SYSTEM = "http://snomed.info/sct"
LOINC_SYSTEM = "http://loinc.org"
UCUM_SYSTEM = "http://unitsofmeasure.org"
ICD10_CM_SYSTEM = "http://hl7.org/fhir/sid/icd-10-cm"


def parse_fhir_date(value: Any) -> Optional[date]:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).date()
    except ValueError:
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None


def resource_date(resource: Dict[str, Any]) -> Optional[date]:
    for field in (
        "effectiveDateTime",
        "issued",
        "performedDateTime",
        "authored",
        "authoredOn",
        "date",
    ):
        parsed = parse_fhir_date(resource.get(field))
        if parsed:
            return parsed

    for field in ("effectivePeriod", "performedPeriod", "period"):
        period = resource.get(field)
        if isinstance(period, dict):
            parsed = parse_fhir_date(period.get("start"))
            if parsed:
                return parsed
    return None


def codes(value: Any) -> List[Tuple[Optional[str], str]]:
    found: List[Tuple[Optional[str], str]] = []
    if isinstance(value, list):
        for item in value:
            found.extend(codes(item))
    elif isinstance(value, dict):
        code = value.get("code")
        if isinstance(code, str):
            system = value.get("system")
            found.append((system if isinstance(system, str) else None, code))
        for key in ("coding", "type", "serviceType", "valueCodeableConcept"):
            found.extend(codes(value.get(key)))
    return found


def patient_id_for(resource: Dict[str, Any], dataset: FHIRDataset) -> Optional[str]:
    resolved = get_patient_for(
        resource,
        dataset.by_type_and_id,
        dataset.by_full_url,
    )
    patient = resolved.get("resource")
    patient_id = patient.get("id") if isinstance(patient, dict) else None
    if resolved.get("status") == "resolved" and isinstance(patient_id, str):
        return patient_id
    return None


def resources_for_patient(
    dataset: FHIRDataset,
    patient_id: str,
) -> List[Dict[str, Any]]:
    return [
        resource
        for resource_type, resources in dataset.resources_by_type.items()
        if resource_type != "Patient"
        for resource in resources
        if patient_id_for(resource, dataset) == patient_id
    ]


def age_on(patient: Dict[str, Any], on_date: date) -> Optional[int]:
    birth_date = parse_fhir_date(patient.get("birthDate"))
    if birth_date is None or birth_date > on_date:
        return None
    return (
        on_date.year
        - birth_date.year
        - ((on_date.month, on_date.day) < (birth_date.month, birth_date.day))
    )


def encounter_date(encounter: Dict[str, Any]) -> Optional[date]:
    period = encounter.get("period")
    if not isinstance(period, dict):
        return None
    return parse_fhir_date(period.get("start")) or parse_fhir_date(period.get("end"))


def encounter_codes(encounter: Dict[str, Any]) -> Set[str]:
    return {
        code
        for field in ("type", "serviceType")
        for _, code in codes(encounter.get(field))
    }


def has_active_condition(
    resources: List[Dict[str, Any]],
    on_date: date,
    accepted_codes: Set[Tuple[str, str]],
) -> bool:
    for condition in resources:
        if condition.get("resourceType") != "Condition":
            continue
        condition_codes = set(codes(condition.get("code")))
        if not condition_codes.intersection(accepted_codes):
            continue
        if "active" not in {code for _, code in codes(condition.get("clinicalStatus"))}:
            continue
        verification = {
            code for _, code in codes(condition.get("verificationStatus"))
        }
        if {"refuted", "entered-in-error"}.intersection(verification):
            continue

        onset = condition.get("onsetDateTime")
        onset_period = condition.get("onsetPeriod")
        if isinstance(onset_period, dict):
            onset = onset or onset_period.get("start")
        onset_date = parse_fhir_date(onset)
        if onset_date and onset_date > on_date:
            continue

        abatement = condition.get("abatementDateTime")
        abatement_period = condition.get("abatementPeriod")
        if isinstance(abatement_period, dict):
            abatement = abatement or abatement_period.get("start")
        abatement_date = parse_fhir_date(abatement)
        if abatement_date and abatement_date <= on_date:
            continue
        return True
    return False


def has_lvsd(
    resources: List[Dict[str, Any]],
    on_date: date,
    quality_codes: Optional[Set[str]] = None,
) -> bool:
    for observation in resources:
        if observation.get("resourceType") != "Observation":
            continue
        if observation.get("status") not in {"final", "amended", "corrected"}:
            continue
        observed_on = resource_date(observation)
        if observed_on is None or observed_on > on_date:
            continue

        observation_codes = codes(observation.get("code"))
        if quality_codes and any(code in quality_codes for _, code in observation_codes):
            return True
        if not any(
            system == LOINC_SYSTEM and code == "10230-1"
            for system, code in observation_codes
        ):
            continue

        quantity = observation.get("valueQuantity")
        if isinstance(quantity, dict):
            value = quantity.get("value")
            unit = quantity.get("code") or quantity.get("unit")
            system = quantity.get("system")
            if (
                isinstance(value, (int, float))
                and not isinstance(value, bool)
                and unit == "%"
                and system in (None, UCUM_SYSTEM)
                and value <= 40
            ):
                return True

        value_string = observation.get("valueString")
        value_concept = observation.get("valueCodeableConcept")
        qualitative = [value_string]
        if isinstance(value_concept, dict):
            qualitative.append(value_concept.get("text"))
            qualitative.extend(
                item.get("display")
                for item in value_concept.get("coding", [])
                if isinstance(item, dict)
            )
        text = " ".join(
            value.lower() for value in qualitative if isinstance(value, str)
        )
        if any(
            phrase in text
            for phrase in (
                "moderately depressed",
                "severely depressed",
                "moderate dysfunction",
                "severe dysfunction",
            )
        ):
            return True
    return False


def has_qdc(
    resources: List[Dict[str, Any]],
    quality_code: str,
    event: Dict[str, Any],
    event_date: date,
    *,
    historical: bool = False,
) -> bool:
    for resource in resources:
        resource_codes = {
            code
            for _, code in codes(resource.get("code")) + codes(resource.get("type"))
        }
        if quality_code not in resource_codes:
            continue
        if resource is event:
            return True
        event_ref = resource.get("encounter")
        reference = event_ref.get("reference") if isinstance(event_ref, dict) else None
        event_id = event.get("id")
        if (
            isinstance(reference, str)
            and isinstance(event_id, str)
            and reference.rstrip("/").endswith("/" + event_id)
        ):
            return True
        coded_on = resource_date(resource)
        if coded_on == event_date:
            return True
        if historical and (coded_on is None or coded_on <= event_date):
            return True
    return False


def medication_texts(
    resource: Dict[str, Any],
    dataset: FHIRDataset,
) -> List[str]:
    medication = resource.get("medicationCodeableConcept")
    if not isinstance(medication, dict):
        medication_reference = resource.get("medicationReference")
        reference = (
            medication_reference.get("reference")
            if isinstance(medication_reference, dict)
            else None
        )
        resolved = resolve_reference(
            reference,
            dataset.by_type_and_id,
            dataset.by_full_url,
        ) if isinstance(reference, str) else {}
        medication = resolved.get("resource")

    if not isinstance(medication, dict):
        return []
    texts = [medication.get("text")]
    coding = medication.get("coding")
    if isinstance(coding, list):
        texts.extend(
            item.get("display")
            for item in coding
            if isinstance(item, dict)
        )
    return [text for text in texts if isinstance(text, str)]


def medication_codings(
    resource: Dict[str, Any],
    dataset: FHIRDataset,
) -> List[Tuple[Optional[str], str]]:
    medication = resource.get("medicationCodeableConcept")
    if not isinstance(medication, dict):
        medication_reference = resource.get("medicationReference")
        reference = (
            medication_reference.get("reference")
            if isinstance(medication_reference, dict)
            else None
        )
        resolved = resolve_reference(
            reference,
            dataset.by_type_and_id,
            dataset.by_full_url,
        ) if isinstance(reference, str) else {}
        medication = resolved.get("resource")
    if not isinstance(medication, dict):
        return []
    return codes(medication.get("coding"))
