import re
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Set, Tuple
from app.gaps.heart_failure import HEART_FAILURE_CODES
from app.fhir.references import get_patient_for, resolve_reference
from app.models import FHIRDataset


CMS_Q005_VERSION = "2026"
SNOMED_SYSTEM = "http://snomed.info/sct"
LOINC_SYSTEM = "http://loinc.org"
UCUM_SYSTEM = "http://unitsofmeasure.org"
CPT_SYSTEMS = {
    "http://www.ama-assn.org/go/cpt",
    "https://www.ama-assn.org/go/cpt",
}

Q005_MEDICATIONS = re.compile(
    r"\b(captopril|enalapril|fosinopril|lisinopril|perindopril|quinapril|"
    r"ramipril|trandolapril|candesartan|losartan|valsartan|sacubitril)\b",
    re.IGNORECASE,
)


def _parse_fhir_date(value: Any) -> Optional[date]:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).date()
    except ValueError:
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None


def _resource_date(resource: Dict[str, Any]) -> Optional[date]:
    for field in (
        "effectiveDateTime",
        "issued",
        "performedDateTime",
        "authoredOn",
        "date",
    ):
        parsed = _parse_fhir_date(resource.get(field))
        if parsed:
            return parsed

    for field in ("effectivePeriod", "performedPeriod", "period"):
        period = resource.get(field)
        if isinstance(period, dict):
            parsed = _parse_fhir_date(period.get("start"))
            if parsed:
                return parsed
    return None


def _codes(value: Any) -> List[Tuple[Optional[str], str]]:
    found: List[Tuple[Optional[str], str]] = []
    if isinstance(value, list):
        for item in value:
            found.extend(_codes(item))
    elif isinstance(value, dict):
        code = value.get("code")
        if isinstance(code, str):
            system = value.get("system")
            found.append((system if isinstance(system, str) else None, code))
        for key in ("coding", "type", "serviceType", "valueCodeableConcept"):
            found.extend(_codes(value.get(key)))
    return found


def _has_code(resource: Dict[str, Any], code: str) -> bool:
    return any(found_code == code for _, found_code in _codes(resource))


def _patient_id(resource: Dict[str, Any], dataset: FHIRDataset) -> Optional[str]:
    result = get_patient_for(
        resource,
        dataset.by_type_and_id,
        dataset.by_full_url,
    )
    patient = result.get("resource")
    patient_id = patient.get("id") if isinstance(patient, dict) else None
    return patient_id if result.get("status") == "resolved" and isinstance(patient_id, str) else None


def _patient_resources(dataset: FHIRDataset, patient_id: str) -> List[Dict[str, Any]]:
    return [
        resource
        for resources in dataset.resources_by_type.values()
        for resource in resources
        if _patient_id(resource, dataset) == patient_id
    ]


def _encounter_date(encounter: Dict[str, Any]) -> Optional[date]:
    period = encounter.get("period")
    if not isinstance(period, dict):
        return None
    return _parse_fhir_date(period.get("start")) or _parse_fhir_date(period.get("end"))


def _encounter_cpt_codes(encounter: Dict[str, Any]) -> Set[str]:
    codes = set()
    for field in ("type", "serviceType"):
        for system, code in _codes(encounter.get(field)):
            if system in CPT_SYSTEMS:
                codes.add(code)
    return codes


def _has_active_hf(
    resources: List[Dict[str, Any]],
    encounter_date: date,
    heart_failure_icd_codes: Set[str],
    hf_snomed_codes: Set[str],
) -> bool:
    for condition in resources:
        if condition.get("resourceType") != "Condition":
            continue
        condition_codes = _codes(condition.get("code"))
        if not any(
            (
                system == "http://hl7.org/fhir/sid/icd-10-cm"
                and code in heart_failure_icd_codes
            )
            or (system == SNOMED_SYSTEM and code in hf_snomed_codes)
            for system, code in condition_codes
        ):
            continue

        clinical_status = {code for _, code in _codes(condition.get("clinicalStatus"))}
        if "active" not in clinical_status:
            continue
        verification_status = {
            code for _, code in _codes(condition.get("verificationStatus"))
        }
        if "refuted" in verification_status or "entered-in-error" in verification_status:
            continue

        onset = condition.get("onsetDateTime")
        onset_period = condition.get("onsetPeriod")
        if isinstance(onset_period, dict):
            onset = onset or onset_period.get("start")
        onset_date = _parse_fhir_date(onset)
        if onset_date and onset_date > encounter_date:
            continue

        abatement = condition.get("abatementDateTime")
        abatement_period = condition.get("abatementPeriod")
        if isinstance(abatement_period, dict):
            abatement = abatement or abatement_period.get("start")
        abatement_date = _parse_fhir_date(abatement)
        if abatement_date and abatement_date <= encounter_date:
            continue
        return True
    return False


def _has_lvsd(resources: List[Dict[str, Any]], encounter_date: date) -> bool:
    for observation in resources:
        if observation.get("resourceType") != "Observation":
            continue
        if observation.get("status") not in {"final", "amended", "corrected"}:
            continue
        observation_date = _resource_date(observation)
        if observation_date is None or observation_date > encounter_date:
            continue

        observation_codes = _codes(observation.get("code"))
        if any(code == "M1150" for _, code in observation_codes):
            return True
        if not any(system == LOINC_SYSTEM and code == "10230-1" for system, code in observation_codes):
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

        qualitative_values = [observation.get("valueString")]
        value_concept = observation.get("valueCodeableConcept")
        if isinstance(value_concept, dict):
            qualitative_values.append(value_concept.get("text"))
            qualitative_values.extend(
                coding.get("display")
                for coding in value_concept.get("coding", [])
                if isinstance(coding, dict)
            )
        qualitative_text = " ".join(
            value.lower() for value in qualitative_values if isinstance(value, str)
        )
        if any(
            phrase in qualitative_text
            for phrase in (
                "moderately depressed",
                "severely depressed",
                "moderate dysfunction",
                "severe dysfunction",
            )
        ):
            return True
    return False


def _references_encounter(resource: Dict[str, Any], encounter: Dict[str, Any]) -> bool:
    encounter_ref = resource.get("encounter")
    reference = encounter_ref.get("reference") if isinstance(encounter_ref, dict) else None
    encounter_id = encounter.get("id")
    return (
        isinstance(reference, str)
        and isinstance(encounter_id, str)
        and reference.rstrip("/").endswith("/" + encounter_id)
    )


def _has_qdc(
    resources: List[Dict[str, Any]],
    code: str,
    encounter: Dict[str, Any],
    encounter_date: date,
    *,
    historical: bool = False,
) -> bool:
    for resource in resources:
        if code not in {found_code for _, found_code in _codes(resource.get("code")) + _codes(resource.get("type"))}:
            continue
        if resource is encounter or _references_encounter(resource, encounter):
            return True
        resource_date = _resource_date(resource)
        if resource_date == encounter_date:
            return True
        if historical and (resource_date is None or resource_date <= encounter_date):
            return True
    return False


def _medication_texts(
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


def _has_q005_medication(
    resources: List[Dict[str, Any]],
    dataset: FHIRDataset,
    encounter_date: date,
) -> bool:
    try:
        lookback_start = date(encounter_date.year - 1, encounter_date.month, encounter_date.day)
    except ValueError:
        lookback_start = date(encounter_date.year - 1, 2, 28)

    for medication in resources:
        resource_type = medication.get("resourceType")
        status = medication.get("status")
        authored_date = _parse_fhir_date(medication.get("authoredOn"))
        effective_period = medication.get("effectivePeriod")
        dispense_request = medication.get("dispenseRequest")
        dispense_period = (
            dispense_request.get("validityPeriod")
            if isinstance(dispense_request, dict)
            else None
        )
        effective_end = (
            _parse_fhir_date(effective_period.get("end"))
            if isinstance(effective_period, dict)
            else None
        )
        if effective_end is None and isinstance(dispense_period, dict):
            effective_end = _parse_fhir_date(dispense_period.get("end"))
        effective_start = (
            _parse_fhir_date(effective_period.get("start"))
            if isinstance(effective_period, dict)
            else _resource_date(medication)
        )
        if effective_end and effective_end < encounter_date:
            continue
        if effective_start and effective_start > encounter_date:
            continue
        if authored_date and authored_date > encounter_date:
            continue

        is_current = (
            resource_type == "MedicationStatement" and status == "active"
        ) or (
            resource_type == "MedicationRequest"
            and status == "active"
            and (authored_date is None or authored_date <= encounter_date)
        )
        was_prescribed_recently = (
            resource_type == "MedicationRequest"
            and status in {"active", "completed"}
            and authored_date is not None
            and lookback_start <= authored_date <= encounter_date
        )
        if not (is_current or was_prescribed_recently):
            continue
        if any(Q005_MEDICATIONS.search(text) for text in _medication_texts(medication, dataset)):
            return True
    return False


def _age_on(patient: Dict[str, Any], encounter_date: date) -> Optional[int]:
    birth_date = _parse_fhir_date(patient.get("birthDate"))
    if birth_date is None or birth_date > encounter_date:
        return None
    return (
        encounter_date.year
        - birth_date.year
        - ((encounter_date.month, encounter_date.day) < (birth_date.month, birth_date.day))
    )


def _case_outcome(
    resources: List[Dict[str, Any]],
    dataset: FHIRDataset,
    encounter: Dict[str, Any],
    encounter_date: date,
) -> str:
    if _has_qdc(resources, "G2092", encounter, encounter_date):
        return "performance_met"
    if _has_q005_medication(resources, dataset, encounter_date):
        return "performance_met"
    if _has_qdc(resources, "G2093", encounter, encounter_date) or _has_qdc(
        resources, "G2094", encounter, encounter_date
    ):
        return "denominator_exception"
    return "performance_not_met"


def calculate_q005(
    dataset: FHIRDataset,
    performance_start: date,
    performance_end: date,
    *,
    outpatient_cpt_codes: Set[str],
    inpatient_discharge_cpt_codes: Set[str],
    heart_failure_icd_codes: Set[str],
    heart_failure_snomed_codes: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    if performance_start > performance_end:
        raise ValueError("performance_start must be on or before performance_end")
    hf_snomed_codes = (
        HEART_FAILURE_CODES
        if heart_failure_snomed_codes is None
        else heart_failure_snomed_codes
    )
    patients = {
        patient.get("id"): patient
        for patient in dataset.resources_by_type.get("Patient", [])
        if isinstance(patient.get("id"), str)
    }
    encounters_by_patient: Dict[str, List[Dict[str, Any]]] = {}
    cpt_encounter_count = 0
    for encounter in dataset.resources_by_type.get("Encounter", []):
        encounter_date = _encounter_date(encounter)
        if encounter_date is None or not performance_start <= encounter_date <= performance_end:
            continue
        cpt_codes = _encounter_cpt_codes(encounter)
        if cpt_codes & (outpatient_cpt_codes | inpatient_discharge_cpt_codes):
            cpt_encounter_count += 1
        patient_id = _patient_id(encounter, dataset)
        if patient_id:
            encounters_by_patient.setdefault(patient_id, []).append(encounter)

    cases: List[Dict[str, Any]] = []
    exclusions = 0
    outpatient_count = 0
    inpatient_count = 0
    for patient_id, patient in patients.items():
        resources = _patient_resources(dataset, patient_id)
        eligible_encounters = []
        inpatient_encounters = []
        for encounter in encounters_by_patient.get(patient_id, []):
            encounter_date = _encounter_date(encounter)
            if encounter_date is None:
                continue
            if encounter.get("status") in {"cancelled", "entered-in-error"}:
                continue
            cpt_codes = _encounter_cpt_codes(encounter)
            if cpt_codes & outpatient_cpt_codes:
                eligible_encounters.append(encounter)
            if (
                cpt_codes & inpatient_discharge_cpt_codes
                and not _has_code(encounter, "M1426")
            ):
                inpatient_encounters.append(encounter)

        outpatient_candidates = []
        outpatient_excluded = False
        if len(eligible_encounters) >= 2:
            for encounter in eligible_encounters:
                encounter_date = _encounter_date(encounter)
                if encounter_date is None:
                    continue
                age = _age_on(patient, encounter_date)
                if (
                    age is None
                    or age < 18
                    or not _has_active_hf(
                        resources,
                        encounter_date,
                        heart_failure_icd_codes,
                        hf_snomed_codes,
                    )
                    or not _has_lvsd(resources, encounter_date)
                ):
                    continue
                if _has_qdc(resources, "M1151", encounter, encounter_date, historical=True):
                    outpatient_excluded = True
                    continue
                outpatient_candidates.append(
                    {
                        "patient_id": patient_id,
                        "criteria": "outpatient",
                        "encounter_id": encounter.get("id"),
                        "encounter_date": encounter_date.isoformat(),
                        "outcome": _case_outcome(resources, dataset, encounter, encounter_date),
                    }
                )

        if outpatient_candidates:
            outpatient_count += 1
            best_outpatient = next(
                (
                    candidate
                    for outcome in ("performance_met", "denominator_exception")
                    for candidate in outpatient_candidates
                    if candidate["outcome"] == outcome
                ),
                outpatient_candidates[0],
            )
            cases.append(best_outpatient)
        elif outpatient_excluded:
            exclusions += 1

        for encounter in inpatient_encounters:
            encounter_date = _encounter_date(encounter)
            if encounter_date is None:
                continue
            age = _age_on(patient, encounter_date)
            if (
                age is None
                or age < 18
                or not _has_active_hf(
                    resources,
                    encounter_date,
                    heart_failure_icd_codes,
                    hf_snomed_codes,
                )
                or not _has_lvsd(resources, encounter_date)
            ):
                continue
            if _has_qdc(resources, "M1151", encounter, encounter_date, historical=True):
                exclusions += 1
                continue
            inpatient_count += 1
            cases.append(
                {
                    "patient_id": patient_id,
                    "criteria": "inpatient_discharge",
                    "encounter_id": encounter.get("id"),
                    "encounter_date": encounter_date.isoformat(),
                    "outcome": _case_outcome(resources, dataset, encounter, encounter_date),
                }
            )

    initial_population = outpatient_count + inpatient_count + exclusions
    denominator = len(cases) + exclusions
    exceptions = sum(case["outcome"] == "denominator_exception" for case in cases)
    numerator = sum(case["outcome"] == "performance_met" for case in cases)
    effective_denominator = denominator - exclusions - exceptions
    performance_rate = (
        round(numerator / effective_denominator * 100, 2)
        if effective_denominator > 0
        else None
    )
    issues = [
        "Prototype implementation of the 2026 CMS Q005 criteria; validate value-set mappings and exception documentation before MIPS use.",
        "Supply CPT and ICD-10-CM code sets from an authorized source; the synthetic SNOMED CT heart-failure code is accepted locally as a fixture mapping.",
        "Medication identification uses drug names in FHIR text/display fields; map and validate RxNorm value sets for production.",
        "Transplant/LVAD exclusions and numerator exceptions require explicit Q005 quality-data codes; an AllergyIntolerance alone is not treated as an exception.",
    ]
    if cpt_encounter_count == 0:
        issues.append(
            "No encounters with recognized CPT coding were found in the performance period; the fixture's SNOMED encounter types cannot establish the Q005 encounter criteria."
        )

    return {
        "measure_id": "Q005",
        "specification_version": CMS_Q005_VERSION,
        "initial_population": initial_population,
        "denominator": denominator,
        "denominator_exclusions": exclusions,
        "denominator_exceptions": exceptions,
        "numerator": numerator,
        "performance_rate": performance_rate,
        "status": "calculated" if effective_denominator > 0 else "not_calculable",
        "strata": {
            "outpatient_cases": outpatient_count,
            "inpatient_discharge_cases": inpatient_count,
        },
        "patient_results": cases,
        "issues": issues,
    }
