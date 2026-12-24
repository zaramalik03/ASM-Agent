from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Set, Tuple
from app.gaps.heart_failure import HEART_FAILURE_CODES

from app.gaps.measure_common import (
    ICD10_CM_SYSTEM,
    SNOMED_SYSTEM,
    age_on,
    codes,
    encounter_codes,
    encounter_date,
    patient_id_for,
    parse_fhir_date,
    resources_for_patient,
    resource_date,
)
from app.models import FHIRDataset

CMS_Q377_VERSION = "2026"


def _has_hf_during(
    resources: List[Dict[str, Any]],
    performance_start: date,
    performance_end: date,
    heart_failure_icd_codes: Set[str],
    heart_failure_snomed_codes: Set[str],
) -> bool:
    accepted_codes = {
        (ICD10_CM_SYSTEM, code) for code in heart_failure_icd_codes
    } | {
        (SNOMED_SYSTEM, code) for code in heart_failure_snomed_codes
    }
    for condition in resources:
        if condition.get("resourceType") != "Condition":
            continue
        if not set(codes(condition.get("code"))).intersection(accepted_codes):
            continue
        verification = {
            code for _, code in codes(condition.get("verificationStatus"))
        }
        if {"refuted", "entered-in-error"}.intersection(verification):
            continue

        onset_value = condition.get("onsetDateTime")
        onset_period = condition.get("onsetPeriod")
        if isinstance(onset_period, dict):
            onset_value = onset_value or onset_period.get("start")
        onset = parse_fhir_date(onset_value)
        if onset and onset > performance_end:
            continue
        abatement_value = condition.get("abatementDateTime")
        abatement_period = condition.get("abatementPeriod")
        if isinstance(abatement_period, dict):
            abatement_value = abatement_value or abatement_period.get("start")
        abatement = parse_fhir_date(abatement_value)
        if abatement and abatement < performance_start:
            continue
        return True
    return False


def _resource_codes(
    resource: Dict[str, Any],
) -> Set[Tuple[Optional[str], str]]:
    return set(codes(resource.get("code")) + codes(resource.get("type")))


def _has_exclusion(
    resources: List[Dict[str, Any]],
    performance_start: date,
    performance_end: date,
    exclusion_codes: Set[str],
) -> bool:
    for resource in resources:
        if not any(code in exclusion_codes for _, code in _resource_codes(resource)):
            continue
        if resource.get("resourceType") == "Condition":
            onset_value = resource.get("onsetDateTime")
            onset_period = resource.get("onsetPeriod")
            if isinstance(onset_period, dict):
                onset_value = onset_value or onset_period.get("start")
            onset = parse_fhir_date(onset_value)
            abatement_value = resource.get("abatementDateTime")
            abatement_period = resource.get("abatementPeriod")
            if isinstance(abatement_period, dict):
                abatement_value = abatement_value or abatement_period.get("start")
            abatement = parse_fhir_date(abatement_value)
            if (
                onset is not None
                and onset <= performance_end
                and (abatement is None or abatement >= performance_start)
            ):
                return True
            continue
        resource_on = resource_date(resource)
        if resource_on and performance_start <= resource_on <= performance_end:
            return True
    return False


def _assessment_instrument(response: Dict[str, Any]) -> str:
    questionnaire = response.get("questionnaire")
    if isinstance(questionnaire, str) and questionnaire:
        return questionnaire
    identifier = response.get("identifier")
    if isinstance(identifier, dict):
        value = identifier.get("value")
        if isinstance(value, str) and value:
            return value
    return ""

def _has_structured_result(response: Dict[str, Any]) -> bool:
    def has_answer(items: Any) -> bool:
        if not isinstance(items, list):
            return False

        for item in items:
            if not isinstance(item, dict):
                continue

            answers = item.get("answer")
            if isinstance(answers, list):
                for answer in answers:
                    if not isinstance(answer, dict):
                        continue
                    if any(key.startswith("value") for key in answer):
                        return True
                    if has_answer(answer.get("item")):
                        return True

            if has_answer(item.get("item")):
                return True

        return False

    return has_answer(response.get("item"))


def _references_encounter(
    response: Dict[str, Any],
    encounter: Dict[str, Any],
) -> bool:
    encounter_ref = response.get("encounter")
    reference = (
        encounter_ref.get("reference")
        if isinstance(encounter_ref, dict)
        else None
    )
    encounter_id = encounter.get("id")
    return (
        isinstance(reference, str)
        and isinstance(encounter_id, str)
        and reference.rstrip("/").endswith("/" + encounter_id)
    )


def _within_initial_window(
    response: Dict[str, Any],
    assessment_date: date,
    encounters: List[Dict[str, Any]],
) -> bool:
    for encounter in encounters:
        start = encounter_date(encounter)
        if start is None:
            continue
        period = encounter.get("period")
        end = (
            parse_fhir_date(period.get("end"))
            if isinstance(period, dict)
            else start
        )
        in_measure_window = (
            start - timedelta(days=14) <= assessment_date <= (end or start)
        )
        encounter_reference = response.get("encounter")
        has_encounter_reference = (
            isinstance(encounter_reference, dict)
            and isinstance(encounter_reference.get("reference"), str)
        )
        if has_encounter_reference:
            if in_measure_window and _references_encounter(response, encounter):
                return True
            continue
        if in_measure_window:
            return True
    return False


def calculate_q377(
    dataset: FHIRDataset,
    performance_start: date,
    performance_end: date,
    *,
    outpatient_cpt_codes: Set[str],
    heart_failure_icd_codes: Set[str],
    functional_status_instrument_ids: Set[str],
    exclusion_codes: Set[str],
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
    recognized_encounters = 0
    for encounter in dataset.resources_by_type.get("Encounter", []):
        on_date = encounter_date(encounter)
        if on_date is None or not performance_start <= on_date <= performance_end:
            continue
        if not encounter_codes(encounter).intersection(outpatient_cpt_codes):
            continue
        recognized_encounters += 1
        patient_id = patient_id_for(encounter, dataset)
        if patient_id:
            encounters_by_patient.setdefault(patient_id, []).append(encounter)

    cases: List[Dict[str, Any]] = []
    exclusions = 0
    for patient_id, patient in patients.items():
        age = age_on(patient, performance_end)
        if age is None or age < 18:
            continue
        qualifying_encounters = [
            encounter
            for encounter in encounters_by_patient.get(patient_id, [])
            if encounter.get("status") not in {"cancelled", "entered-in-error"}
        ]
        if len(qualifying_encounters) < 2:
            continue
        resources = resources_for_patient(dataset, patient_id)
        if not _has_hf_during(
            resources,
            performance_start,
            performance_end,
            heart_failure_icd_codes,
            hf_snomed_codes,
        ):
            continue
        if _has_exclusion(
            resources,
            performance_start,
            performance_end,
            exclusion_codes,
        ):
            exclusions += 1
            continue

        assessments = []
        for response in resources:
            if (
                response.get("resourceType") != "QuestionnaireResponse"
                or response.get("status") != "completed"
            ):
                continue
            instrument = _assessment_instrument(response)
            if not instrument or instrument not in functional_status_instrument_ids:
                continue
            assessed_on = resource_date(response)
            if (
                assessed_on is None
                or not performance_start <= assessed_on <= performance_end
            ):
                continue
            if not _has_structured_result(response):
                continue
            assessments.append((assessed_on, instrument, response))

        initial_assessments = [
            assessment
            for assessment in assessments
            if assessment[0] <= performance_end - timedelta(days=180)
            and _within_initial_window(
                assessment[2],
                assessment[0],
                qualifying_encounters,
            )
        ]
        completed_pair = False
        for initial_date, initial_instrument, _ in initial_assessments:
            if any(
                instrument == initial_instrument
                and 30 <= (follow_up_date - initial_date).days <= 180
                for follow_up_date, instrument, _ in assessments
            ):
                completed_pair = True
                break

        outcome = (
            "not_calculable"
            if len(assessments) < 2
            else "performance_met"
            if completed_pair
            else "performance_not_met"
        )
        cases.append(
            {
                "patient_id": patient_id,
                "outcome": outcome,
                "functional_status_assessment_pair_found": completed_pair,
            }
        )

    denominator = len(cases) + exclusions
    effective_denominator = denominator - exclusions
    has_uncalculable_cases = any(
        case["outcome"] == "not_calculable" for case in cases
    )
    is_calculable = effective_denominator > 0 and not has_uncalculable_cases
    numerator = (
        sum(case["outcome"] == "performance_met" for case in cases)
        if is_calculable
        else None
    )
    issues = [
        "Prototype of the 2026 CMS90v15/Q377 criteria; validate encounter, diagnosis, instrument, and exclusion value sets before MIPS use.",
        "Only completed FHIR QuestionnaireResponse resources with configured instrument identifiers are evaluated; Observation-only or scanned assessments are not interpreted.",
        "The synthetic dataset currently lacks Questionnaire/QuestionnaireResponse resources, so assessment completion cannot be demonstrated from those fixtures.",
    ]
    if has_uncalculable_cases:
        issues.append(
            "One or more eligible patients lack two structured functional-status results."
        )
    if not functional_status_instrument_ids:
        issues.append(
            "No supported functional-status instrument identifiers were configured; the numerator cannot be established."
        )
    if recognized_encounters == 0:
        issues.append(
            "No encounters with configured Q377 CPT codes were found in the measurement period."
        )
    return {
        "measure_id": "Q377",
        "specification_version": CMS_Q377_VERSION,
        "initial_population": denominator,
        "denominator": denominator,
        "denominator_exclusions": exclusions,
        "denominator_exceptions": 0,
        "numerator": numerator,
        "performance_rate": (
            round(numerator / effective_denominator * 100, 2)
            if is_calculable
            else None
        ),
        "status": "calculated" if is_calculable else "not_calculable",
        "patient_results": cases,
        "issues": issues,
    }
