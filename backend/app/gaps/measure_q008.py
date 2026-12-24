import re
from datetime import date
from typing import Any, Dict, List, Optional, Set
from app.gaps.heart_failure import HEART_FAILURE_CODES

from app.gaps.measure_common import (
    ICD10_CM_SYSTEM,
    SNOMED_SYSTEM,
    age_on,
    encounter_codes,
    encounter_date,
    has_active_condition,
    has_lvsd,
    has_qdc,
    medication_codings,
    medication_texts,
    parse_fhir_date,
    patient_id_for,
    resources_for_patient,
    resource_date,
)
from app.models import FHIRDataset


CMS_Q008_VERSION = "2026"
RXNORM_SYSTEM = "http://www.nlm.nih.gov/research/umls/rxnorm"
BETA_BLOCKER_NAME = re.compile(
    r"\b(bisoprolol|carvedilol|metoprolol\s+\w*\s*succinate|"
    r"succinate\s+\w*\s*metoprolol)\b",
    re.IGNORECASE,
)
INACTIVE_MEDICATION_STATUSES = {
    "cancelled",
    "entered-in-error",
    "stopped",
    "on-hold",
}


def _is_beta_blocker(
    medication: Dict[str, Any],
    dataset: FHIRDataset,
    rxnorm_codes: Set[str],
) -> bool:
    if any(
        system == RXNORM_SYSTEM and code in rxnorm_codes
        for system, code in medication_codings(medication, dataset)
    ):
        return True
    return any(
        BETA_BLOCKER_NAME.search(text)
        for text in medication_texts(medication, dataset)
    )


def _has_beta_blocker(
    resources: List[Dict[str, Any]],
    dataset: FHIRDataset,
    on_date: date,
    rxnorm_codes: Set[str],
) -> bool:
    try:
        lookback_start = date(on_date.year - 1, on_date.month, on_date.day)
    except ValueError:
        lookback_start = date(on_date.year - 1, 2, 28)

    for medication in resources:
        resource_type = medication.get("resourceType")
        status = medication.get("status")
        if status in INACTIVE_MEDICATION_STATUSES:
            continue

        authored_on = resource_date(medication)
        if authored_on and authored_on > on_date:
            continue
        effective_period = medication.get("effectivePeriod")
        dispense_request = medication.get("dispenseRequest")
        dispense_period = (
            dispense_request.get("validityPeriod")
            if isinstance(dispense_request, dict)
            else None
        )
        effective_start = (
            effective_period.get("start")
            if isinstance(effective_period, dict)
            else None
        )
        effective_end = (
            effective_period.get("end")
            if isinstance(effective_period, dict)
            else None
        )
        if effective_end is None and isinstance(dispense_period, dict):
            effective_end = dispense_period.get("end")
        start_date = parse_fhir_date(effective_start) or authored_on
        end_date = parse_fhir_date(effective_end)
        if start_date and start_date > on_date:
            continue
        if end_date and end_date < on_date:
            continue

        current_statement = (
            resource_type == "MedicationStatement" and status == "active"
        )
        recent_request = (
            resource_type == "MedicationRequest"
            and status in {"active", "completed"}
            and authored_on is not None
            and lookback_start <= authored_on <= on_date
        )
        if (current_statement or recent_request) and _is_beta_blocker(
            medication,
            dataset,
            rxnorm_codes,
        ):
            return True
    return False


def _outcome(
    resources: List[Dict[str, Any]],
    dataset: FHIRDataset,
    encounter: Dict[str, Any],
    on_date: date,
    rxnorm_codes: Set[str],
) -> str:
    if has_qdc(resources, "G8450", encounter, on_date):
        return "performance_met"
    if _has_beta_blocker(resources, dataset, on_date, rxnorm_codes):
        return "performance_met"
    if has_qdc(resources, "G8451", encounter, on_date):
        return "denominator_exception"
    return "performance_not_met"


def calculate_q008(
    dataset: FHIRDataset,
    performance_start: date,
    performance_end: date,
    *,
    outpatient_cpt_codes: Set[str],
    inpatient_discharge_cpt_codes: Set[str],
    heart_failure_icd_codes: Set[str],
    beta_blocker_rxnorm_codes: Set[str],
    heart_failure_snomed_codes: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    if performance_start > performance_end:
        raise ValueError("performance_start must be on or before performance_end")
    hf_snomed_codes = (
        HEART_FAILURE_CODES
        if heart_failure_snomed_codes is None
        else heart_failure_snomed_codes
    )

    accepted_hf_codes = {
        (ICD10_CM_SYSTEM, code) for code in heart_failure_icd_codes
    } | {
        (SNOMED_SYSTEM, code) for code in hf_snomed_codes
    }
    patients = {
        patient.get("id"): patient
        for patient in dataset.resources_by_type.get("Patient", [])
        if isinstance(patient.get("id"), str)
    }
    encounters_by_patient: Dict[str, List[Dict[str, Any]]] = {}
    recognized_encounter_count = 0
    all_encounter_codes = outpatient_cpt_codes | inpatient_discharge_cpt_codes
    for encounter in dataset.resources_by_type.get("Encounter", []):
        on_date = encounter_date(encounter)
        if on_date is None or not performance_start <= on_date <= performance_end:
            continue
        if encounter_codes(encounter).intersection(all_encounter_codes):
            recognized_encounter_count += 1
        patient_id = patient_id_for(encounter, dataset)
        if patient_id:
            encounters_by_patient.setdefault(patient_id, []).append(encounter)

    cases: List[Dict[str, Any]] = []
    exclusions = 0
    outpatient_patients = 0
    inpatient_patients = 0
    for patient_id, patient in patients.items():
        resources = resources_for_patient(dataset, patient_id)
        outpatient_encounters: List[Dict[str, Any]] = []
        discharge_encounters: List[Dict[str, Any]] = []
        for encounter in encounters_by_patient.get(patient_id, []):
            if encounter.get("status") in {"cancelled", "entered-in-error"}:
                continue
            codes = encounter_codes(encounter)
            if codes.intersection(outpatient_cpt_codes):
                outpatient_encounters.append(encounter)
            if codes.intersection(inpatient_discharge_cpt_codes):
                discharge_encounters.append(encounter)

        candidates: List[Dict[str, Any]] = []
        eligible_excluded = False
        outpatient_dates = {
            encounter_date(encounter)
            for encounter in outpatient_encounters
            if encounter_date(encounter) is not None
        }
        if len(outpatient_dates) >= 2:
            for encounter in outpatient_encounters:
                on_date = encounter_date(encounter)
                age = age_on(patient, on_date) if on_date else None
                if (
                    on_date is None
                    or age is None
                    or age < 18
                    or not has_active_condition(resources, on_date, accepted_hf_codes)
                    or not has_lvsd(resources, on_date, {"G8923"})
                ):
                    continue
                if has_qdc(resources, "M1152", encounter, on_date, historical=True):
                    eligible_excluded = True
                    continue
                candidates.append(
                    {
                        "patient_id": patient_id,
                        "criteria": "outpatient",
                        "encounter_id": encounter.get("id"),
                        "encounter_date": on_date.isoformat(),
                        "outcome": _outcome(
                            resources,
                            dataset,
                            encounter,
                            on_date,
                            beta_blocker_rxnorm_codes,
                        ),
                    }
                )

        for encounter in discharge_encounters:
            on_date = encounter_date(encounter)
            age = age_on(patient, on_date) if on_date else None
            if (
                on_date is None
                or age is None
                or age < 18
                or not has_active_condition(resources, on_date, accepted_hf_codes)
                or not has_lvsd(resources, on_date, {"G8923"})
            ):
                continue
            if has_qdc(resources, "M1152", encounter, on_date, historical=True):
                eligible_excluded = True
                continue
            candidates.append(
                {
                    "patient_id": patient_id,
                    "criteria": "inpatient_discharge",
                    "encounter_id": encounter.get("id"),
                    "encounter_date": on_date.isoformat(),
                    "outcome": _outcome(
                        resources,
                        dataset,
                        encounter,
                        on_date,
                        beta_blocker_rxnorm_codes,
                    ),
                }
            )

        if not candidates:
            if eligible_excluded:
                exclusions += 1
            continue

        selected = next(
            (
                candidate
                for outcome in ("performance_met", "denominator_exception")
                for candidate in candidates
                if candidate["outcome"] == outcome
            ),
            candidates[0],
        )
        if any(candidate["criteria"] == "outpatient" for candidate in candidates):
            outpatient_patients += 1
        elif any(
            candidate["criteria"] == "inpatient_discharge"
            for candidate in candidates
        ):
            inpatient_patients += 1
        cases.append(selected)

    denominator = len(cases) + exclusions
    exceptions = sum(
        case["outcome"] == "denominator_exception" for case in cases
    )
    numerator = sum(case["outcome"] == "performance_met" for case in cases)
    effective_denominator = denominator - exclusions - exceptions
    issues = [
        "Prototype of the 2026 CMS Q008 criteria; confirm supplied CPT, ICD-10-CM, and RxNorm value sets before MIPS use.",
        "The synthetic SNOMED CT heart-failure mapping is accepted locally; LVSD may be supported by LVEF observations or QDC G8923.",
        "Medication matching uses configured RxNorm codes or ingredient names in FHIR display/text fields.",
    ]
    if recognized_encounter_count == 0:
        issues.append(
            "No encounters with configured Q008 CPT codes were found in the measurement period."
        )
    return {
        "measure_id": "Q008",
        "specification_version": CMS_Q008_VERSION,
        "initial_population": denominator,
        "denominator": denominator,
        "denominator_exclusions": exclusions,
        "denominator_exceptions": exceptions,
        "numerator": numerator,
        "performance_rate": (
            round(numerator / effective_denominator * 100, 2)
            if effective_denominator
            else None
        ),
        "status": "calculated" if effective_denominator else "not_calculable",
        "strata": {
            "outpatient_cases": outpatient_patients,
            "inpatient_discharge_cases": inpatient_patients,
        },
        "patient_results": cases,
        "issues": issues,
    }
