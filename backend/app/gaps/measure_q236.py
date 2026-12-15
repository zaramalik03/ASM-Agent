from datetime import date
from typing import Any, Dict, List, Optional, Set, Tuple
from app.gaps.blood_pressure import is_blood_pressure
from app.gaps.measure_common import (
    ICD10_CM_SYSTEM,
    LOINC_SYSTEM,
    SNOMED_SYSTEM,
    UCUM_SYSTEM,
    age_on,
    codes,
    encounter_codes,
    encounter_date,
    has_active_condition,
    has_qdc,
    patient_id_for,
    resources_for_patient,
    resource_date,
)
from app.models import FHIRDataset
from app.fhir.references import get_patient_for


CMS_Q236_VERSION = "2026"
HYPERTENSION_SNOMED_CODES = {"59621000"}
SYSTOLIC_CODE = "8480-6"
DIASTOLIC_CODE = "8462-4"
BLOOD_PRESSURE_PANEL_CODE = "85354-9"
EXCLUSION_QUALITY_CODES = {
    "G9740",
    "G0031",
    "G9231",
    "G9910",
    "G2115",
    "G2116",
    "G2118",
}

def latest_bp_patient_readings(dataset):
    """Returns a dictionary mapping patient IDs to their latest blood pressure readings."""
    readings_by_patient: Dict[str, List[Tuple[date, Optional[float], Optional[float]]]] = {}
    for observation in dataset.resources_by_type.get("Observation", []):
        if observation.get("status") != "final" or not is_blood_pressure(observation):
            continue
        patient_id = get_patient_for(observation, dataset)
        if not patient_id:
            continue
        measured_on = resource_date(observation)
        if measured_on is None or measured_on > date(2026, 12, 31):
            continue

        systolic: Optional[float] = None
        diastolic: Optional[float] = None
        observation_codes = set(codes(observation.get("code")))
        if (LOINC_SYSTEM, SYSTOLIC_CODE) in observation_codes:
            systolic = _quantity_value(observation.get("valueQuantity"))
        if (LOINC_SYSTEM, DIASTOLIC_CODE) in observation_codes:
            diastolic = _quantity_value(observation.get("valueQuantity"))

        components = observation.get("component")
        if isinstance(components, list):
            for component in components:
                if not isinstance(component, dict):
                    continue
                component_codes = set(codes(component.get("code")))
                value = _quantity_value(component.get("valueQuantity"))
                if (LOINC_SYSTEM, SYSTOLIC_CODE) in component_codes:
                    systolic = value
                elif (LOINC_SYSTEM, DIASTOLIC_CODE) in component_codes:
                    diastolic = value

        is_panel = (LOINC_SYSTEM, BLOOD_PRESSURE_PANEL_CODE) in observation_codes
        if is_panel or systolic is not None or diastolic is not None:
            readings_by_patient.setdefault(patient_id, []).append(
                (measured_on, systolic, diastolic)
            )

    latest_readings_by_patient: Dict[str, Tuple[Optional[date], Optional[float], Optional[float]]] = {}
    for patient_id, readings in readings_by_patient.items():
        latest_readings_by_patient[patient_id] = _latest_bp(readings)

    return latest_readings_by_patient



def _quantity_value(value: Any) -> Optional[float]:
    if not isinstance(value, dict):
        return None
    amount = value.get("value")
    unit = value.get("code") or value.get("unit")
    system = value.get("system")
    if (
        isinstance(amount, (int, float))
        and not isinstance(amount, bool)
        and (unit in {"mm[Hg]", "mmHg"} or unit is None)
        and system in {None, UCUM_SYSTEM}
    ):
        return float(amount)
    return None


def _blood_pressure_readings(
    resources: List[Dict[str, Any]],
    performance_start: date,
    performance_end: date,
) -> List[Tuple[date, Optional[float], Optional[float]]]:
    readings: List[Tuple[date, Optional[float], Optional[float]]] = []
    for observation in resources:
        if (
            observation.get("resourceType") != "Observation"
            or observation.get("status") not in {"final", "amended", "corrected"}
        ):
            continue
        measured_on = resource_date(observation)
        if (
            measured_on is None
            or not performance_start <= measured_on <= performance_end
        ):
            continue

        systolic: Optional[float] = None
        diastolic: Optional[float] = None
        observation_codes = set(codes(observation.get("code")))
        if (LOINC_SYSTEM, SYSTOLIC_CODE) in observation_codes:
            systolic = _quantity_value(observation.get("valueQuantity"))
        if (LOINC_SYSTEM, DIASTOLIC_CODE) in observation_codes:
            diastolic = _quantity_value(observation.get("valueQuantity"))

        components = observation.get("component")
        if isinstance(components, list):
            for component in components:
                if not isinstance(component, dict):
                    continue
                component_codes = set(codes(component.get("code")))
                value = _quantity_value(component.get("valueQuantity"))
                if (LOINC_SYSTEM, SYSTOLIC_CODE) in component_codes:
                    systolic = value
                elif (LOINC_SYSTEM, DIASTOLIC_CODE) in component_codes:
                    diastolic = value

        is_panel = (LOINC_SYSTEM, BLOOD_PRESSURE_PANEL_CODE) in observation_codes
        if is_panel or systolic is not None or diastolic is not None:
            readings.append((measured_on, systolic, diastolic))
    return readings


def _latest_bp(
    readings: List[Tuple[date, Optional[float], Optional[float]]],
) -> Tuple[Optional[date], Optional[float], Optional[float]]:
    if not readings:
        return None, None, None
    latest_date = max(reading[0] for reading in readings)
    latest_readings = [
        reading for reading in readings if reading[0] == latest_date
    ]
    systolic_values = [
        reading[1] for reading in latest_readings if reading[1] is not None
    ]
    diastolic_values = [
        reading[2] for reading in latest_readings if reading[2] is not None
    ]
    return (
        latest_date,
        min(systolic_values) if systolic_values else None,
        min(diastolic_values) if diastolic_values else None,
    )


def calculate_q236(
    dataset: FHIRDataset,
    performance_start: date,
    performance_end: date,
    *,
    qualifying_cpt_codes: Set[str],
    hypertension_icd_codes: Set[str],
) -> Dict[str, Any]:
    if performance_start > performance_end:
        raise ValueError("performance_start must be on or before performance_end")

    accepted_hypertension_codes = {
        (ICD10_CM_SYSTEM, code) for code in hypertension_icd_codes
    } | {
        (SNOMED_SYSTEM, code) for code in HYPERTENSION_SNOMED_CODES
    }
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
        if encounter_codes(encounter).intersection(qualifying_cpt_codes):
            recognized_encounters += 1
            patient_id = patient_id_for(encounter, dataset)
            if patient_id:
                encounters_by_patient.setdefault(patient_id, []).append(encounter)

    cases: List[Dict[str, Any]] = []
    exclusions = 0
    for patient_id, patient in patients.items():
        age = age_on(patient, performance_end)
        if age is None or age < 18 or age > 85:
            continue
        qualifying_encounters = [
            encounter
            for encounter in encounters_by_patient.get(patient_id, [])
            if encounter.get("status") not in {"cancelled", "entered-in-error"}
        ]
        if not qualifying_encounters:
            continue

        resources = resources_for_patient(dataset, patient_id)
        if not any(
            encounter_date(encounter)
            and has_active_condition(
                resources,
                encounter_date(encounter),
                accepted_hypertension_codes,
            )
            for encounter in qualifying_encounters
        ):
            continue

        if any(
            has_qdc(
                resources,
                quality_code,
                encounter,
                encounter_date(encounter),
            )
            for encounter in qualifying_encounters
            for quality_code in EXCLUSION_QUALITY_CODES
            if encounter_date(encounter) is not None
        ):
            exclusions += 1
            continue

        readings = _blood_pressure_readings(
            resources,
            performance_start,
            performance_end,
        )
        bp_date, systolic, diastolic = _latest_bp(readings)
        met = (
            systolic is not None
            and diastolic is not None
            and systolic < 140
            and diastolic < 90
        )
        cases.append(
            {
                "patient_id": patient_id,
                "outcome": "performance_met" if met else "performance_not_met",
                "most_recent_bp_date": bp_date.isoformat() if bp_date else None,
                "systolic": systolic,
                "diastolic": diastolic,
            }
        )

    denominator = len(cases) + exclusions
    numerator = sum(case["outcome"] == "performance_met" for case in cases)
    effective_denominator = denominator - exclusions
    issues = [
        "Prototype of the 2026 CMS Q236 criteria; validate supplied CPT, ICD-10-CM, and exclusion-code value sets before MIPS use.",
        "Blood pressure is read from LOINC 85354-9 panels or LOINC 8480-6/8462-4 observations with UCUM-compatible mmHg values.",
        "For multiple readings on the latest measurement date, the lowest systolic and lowest diastolic values are used independently.",
    ]
    if recognized_encounters == 0:
        issues.append(
            "No encounters with configured Q236 CPT codes were found in the measurement period."
        )
    return {
        "measure_id": "Q236",
        "specification_version": CMS_Q236_VERSION,
        "initial_population": denominator,
        "denominator": denominator,
        "denominator_exclusions": exclusions,
        "denominator_exceptions": 0,
        "numerator": numerator,
        "performance_rate": (
            round(numerator / effective_denominator * 100, 2)
            if effective_denominator
            else None
        ),
        "status": "calculated" if effective_denominator else "not_calculable",
        "patient_results": cases,
        "issues": issues,
    }
