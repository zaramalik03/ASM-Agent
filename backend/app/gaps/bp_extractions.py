from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from math import isfinite
from typing import Dict, List, Optional, Set, Tuple

from app.fhir.references import get_patient_for
from app.gaps.measure_common import LOINC_SYSTEM
from app.models import FHIRDataset, GapFinding


BP_PANEL_CODE = "85354-9"
SYSTOLIC_BP_CODE = "8480-6"
DIASTOLIC_BP_CODE = "8462-4"
UCUM_SYSTEM = "http://unitsofmeasure.org"
MMHG_CODE = "mm[Hg]"
VALID_OBSERVATION_STATUSES = {"final", "amended", "corrected"}


@dataclass(frozen=True)
class BPReading:
    patient_id: str
    observed_on: date
    systolic: Optional[float]
    diastolic: Optional[float]
    observation_ids: Tuple[str, ...]


def _parse_date(value: object) -> Optional[date]:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).date()
    except ValueError:
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None


def _observation_date(observation: dict) -> Optional[date]:
    effective = observation.get("effectiveDateTime") or observation.get(
        "effectiveInstant"
    )
    parsed = _parse_date(effective)
    if parsed:
        return parsed

    period = observation.get("effectivePeriod")
    if isinstance(period, dict):
        return _parse_date(period.get("start")) or _parse_date(period.get("end"))

    return None


def _has_loinc_code(concept: object, code: str) -> bool:
    if not isinstance(concept, dict):
        return False

    codings = concept.get("coding")
    return isinstance(codings, list) and any(
        isinstance(coding, dict)
        and coding.get("system") == LOINC_SYSTEM
        and coding.get("code") == code
        for coding in codings
    )


def _quantity_value(quantity: object) -> Optional[float]:
    if not isinstance(quantity, dict):
        return None

    value = quantity.get("value")
    if (
        not isinstance(value, (int, float))
        or isinstance(value, bool)
        or not isfinite(value)
        or value <= 0
        or quantity.get("system") != UCUM_SYSTEM
        or quantity.get("code") != MMHG_CODE
    ):
        return None

    return float(value)


def is_bp_observation(observation: dict) -> bool:
    if _has_loinc_code(observation.get("code"), BP_PANEL_CODE):
        return True

    if any(
        _has_loinc_code(observation.get("code"), code)
        for code in (SYSTOLIC_BP_CODE, DIASTOLIC_BP_CODE)
    ):
        return True

    components = observation.get("component")
    return isinstance(components, list) and any(
        isinstance(component, dict)
        and any(
            _has_loinc_code(component.get("code"), code)
            for code in (SYSTOLIC_BP_CODE, DIASTOLIC_BP_CODE)
        )
        for component in components
    )


def _values_from_observation(
    observation: dict,
) -> Tuple[List[float], List[float]]:
    systolic_values = []
    diastolic_values = []

    code = observation.get("code")
    if _has_loinc_code(code, SYSTOLIC_BP_CODE):
        value = _quantity_value(observation.get("valueQuantity"))
        if value is not None:
            systolic_values.append(value)
    elif _has_loinc_code(code, DIASTOLIC_BP_CODE):
        value = _quantity_value(observation.get("valueQuantity"))
        if value is not None:
            diastolic_values.append(value)

    components = observation.get("component")
    if isinstance(components, list):
        for component in components:
            if not isinstance(component, dict):
                continue

            value = _quantity_value(component.get("valueQuantity"))
            if value is None:
                continue

            if _has_loinc_code(component.get("code"), SYSTOLIC_BP_CODE):
                systolic_values.append(value)
            elif _has_loinc_code(component.get("code"), DIASTOLIC_BP_CODE):
                diastolic_values.append(value)

    return systolic_values, diastolic_values


def extract_bp_readings(
    dataset: FHIRDataset,
    *,
    as_of: Optional[date] = None,
) -> List[BPReading]:
    report_date = as_of or date.today()
    by_patient_and_date = defaultdict(
        lambda: {"systolic": [], "diastolic": [], "observation_ids": set()}
    )

    for observation in dataset.resources_by_type.get("Observation", []):
        if observation.get("status") not in VALID_OBSERVATION_STATUSES:
            continue
        if not is_bp_observation(observation):
            continue

        observed_on = _observation_date(observation)
        if observed_on is None or observed_on > report_date:
            continue

        resolved = get_patient_for(
            observation,
            dataset.by_type_and_id,
            dataset.by_full_url,
        )
        patient = resolved.get("resource")
        patient_id = patient.get("id") if isinstance(patient, dict) else None
        if resolved.get("status") != "resolved" or not isinstance(patient_id, str):
            continue

        systolic_values, diastolic_values = _values_from_observation(observation)
        if not systolic_values and not diastolic_values:
            continue

        key = (patient_id, observed_on)
        by_patient_and_date[key]["systolic"].extend(systolic_values)
        by_patient_and_date[key]["diastolic"].extend(diastolic_values)

        observation_id = observation.get("id")
        if isinstance(observation_id, str):
            by_patient_and_date[key]["observation_ids"].add(observation_id)

    readings = []
    for (patient_id, observed_on), values in by_patient_and_date.items():
        systolic = min(values["systolic"]) if values["systolic"] else None
        diastolic = min(values["diastolic"]) if values["diastolic"] else None

        # A usable BP measurement needs both components and physiologically
        # consistent ordering. Incomplete or invalid dates are not gap evidence.
        if systolic is None or diastolic is None or systolic <= diastolic:
            continue

        readings.append(
            BPReading(
                patient_id=patient_id,
                observed_on=observed_on,
                systolic=systolic,
                diastolic=diastolic,
                observation_ids=tuple(sorted(values["observation_ids"])),
            )
        )

    return readings


def latest_bp_by_patient(
    readings: List[BPReading],
) -> Dict[str, BPReading]:
    latest = {}
    for reading in readings:
        previous = latest.get(reading.patient_id)
        if previous is None or reading.observed_on > previous.observed_on:
            latest[reading.patient_id] = reading
    return latest


def evaluate_bp_gaps(
    dataset: FHIRDataset,
    *,
    today: Optional[date] = None,
    overdue_days: int = 365,
    eligible_patient_ids: Optional[Set[str]] = None,
) -> List[GapFinding]:
    if overdue_days < 1:
        raise ValueError("overdue_days must be at least 1")

    report_date = today or date.today()
    cutoff_date = report_date - timedelta(days=overdue_days)

    if eligible_patient_ids is None:
        eligible_patient_ids = {
            patient["id"]
            for patient in dataset.resources_by_type.get("Patient", [])
            if isinstance(patient.get("id"), str)
        }

    latest_by_patient = latest_bp_by_patient(
        extract_bp_readings(dataset, as_of=report_date)
    )

    findings = []
    for patient_id in sorted(eligible_patient_ids):
        latest = latest_by_patient.get(patient_id)
        if latest is not None and latest.observed_on >= cutoff_date:
            continue

        findings.append(
            GapFinding(
                gap_id="bp-overdue:{}".format(patient_id),
                patient_id=patient_id,
                rule_id="bp-measurement-overdue",
                title=(
                    "Blood pressure monitoring reminder: no valid reading documented"
                    if latest is None
                    else "Blood pressure monitoring reminder: reading is overdue"
                ),
                status="open",
                evidence={
                    "last_bp_date": (
                        latest.observed_on.isoformat() if latest else None
                    ),
                    "last_systolic": latest.systolic if latest else None,
                    "last_diastolic": latest.diastolic if latest else None,
                    "source_observation_ids": (
                        list(latest.observation_ids) if latest else []
                    ),
                    "cutoff_date": cutoff_date.isoformat(),
                    "overdue_days": overdue_days,
                },
            )
        )

    return findings