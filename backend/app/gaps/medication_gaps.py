"""Update heart-failure medication checks for current therapy, documented exceptions, and unavailable evidence."""

import re
from datetime import date
from typing import Any, Dict, List, Optional, Set

from app.gaps.measure_common import (
    LOINC_SYSTEM,
    UCUM_SYSTEM,
    codes,
    has_lvsd,
    medication_codings,
    medication_texts,
    parse_fhir_date,
    patient_id_for,
    resource_date,
)
from app.models import FHIRDataset, GapFinding


RXNORM_SYSTEM = "http://www.nlm.nih.gov/research/umls/rxnorm"
LVSD_QUALITY_CODES = {"G8923", "M1150"}

# Names are matched at ingredient level, so strengths and manufacturers do not
# matter. Add licensed RxNorm *ingredient* codes through the function argument
# when resources contain codes but no display/text. Do not add product codes.
HF_MEDICATION_GROUPS: Dict[str, Dict[str, Any]] = {
    "beta-blocker": {
        "ingredient_pattern": re.compile(
            r"\b(bisoprolol|carvedilol|metoprolol\s+(?:extended[- ]release\s+|"
            r"sustained[- ]release\s+)?succinate)\b",
            re.IGNORECASE,
        ),
        "exception_codes": {"G8451"},
    },
    "raas-therapy": {
        "ingredient_pattern": re.compile(
            r"\b(benazepril|captopril|enalapril|fosinopril|lisinopril|"
            r"moexipril|perindopril|quinapril|ramipril|trandolapril|"
            r"azilsartan|candesartan|eprosartan|irbesartan|losartan|"
            r"olmesartan|telmisartan|valsartan|sacubitril)\b",
            re.IGNORECASE,
        ),
        "exception_codes": {"G2093", "G2094"},
    },
}


def _resources_by_patient(dataset: FHIRDataset) -> Dict[str, List[Dict[str, Any]]]:
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for resources in dataset.resources_by_type.values():
        for resource in resources:
            patient_id = patient_id_for(resource, dataset)
            if patient_id:
                grouped.setdefault(patient_id, []).append(resource)
    return grouped


def _has_documented_lvef(
    resources: List[Dict[str, Any]],
    report_date: date,
) -> bool:
    """Return True only for a usable, dated LVEF observation on or before today."""
    for observation in resources:
        if observation.get("resourceType") != "Observation":
            continue
        if observation.get("status") not in {"final", "amended", "corrected"}:
            continue
        observed_on = resource_date(observation)
        if observed_on is None or observed_on > report_date:
            continue
        if not any(
            system == LOINC_SYSTEM and code == "10230-1"
            for system, code in codes(observation.get("code"))
        ):
            continue

        quantity = observation.get("valueQuantity")
        if not isinstance(quantity, dict):
            continue
        value = quantity.get("value")
        unit = quantity.get("code") or quantity.get("unit")
        system = quantity.get("system")
        if (
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and unit == "%"
            and system in (None, UCUM_SYSTEM)
        ):
            return True
    return False


def _medication_period(resource: Dict[str, Any]) -> tuple[Optional[date], Optional[date]]:
    period = resource.get("effectivePeriod")
    if not isinstance(period, dict):
        dispense_request = resource.get("dispenseRequest")
        validity_period = (
            dispense_request.get("validityPeriod")
            if isinstance(dispense_request, dict)
            else None
        )
        period = validity_period if isinstance(validity_period, dict) else {}

    start = parse_fhir_date(period.get("start")) or resource_date(resource)
    end = parse_fhir_date(period.get("end"))
    return start, end


def _is_current_therapy(resource: Dict[str, Any], report_date: date) -> bool:
    resource_type = resource.get("resourceType")
    status = resource.get("status")
    if resource_type not in {"MedicationRequest", "MedicationStatement"}:
        return False
    if resource.get("doNotPerform") is True:
        return False
    if resource_type == "MedicationRequest" and resource.get("intent") not in {
        None,
        "order",
        "plan",
        "instance-order",
    }:
        return False

    authored_on = parse_fhir_date(resource.get("authoredOn"))
    if authored_on is not None and authored_on > report_date:
        return False
    start, end = _medication_period(resource)
    if start is not None and start > report_date:
        return False
    if end is not None and end < report_date:
        return False

    if status == "active":
        return True

    # A completed request counts only when its documented supply/validity
    # interval covers the report date. Completed statements never qualify here.
    return (
        resource_type == "MedicationRequest"
        and status == "completed"
        and start is not None
        and start <= report_date
        and end is not None
        and end >= report_date
    )


def is_current_therapy(resource: Dict[str, Any], report_date: date) -> bool:
    """Public name for the current-therapy rule used across the review."""
    return _is_current_therapy(resource, report_date)


def _matches_group(
    resource: Dict[str, Any],
    dataset: FHIRDataset,
    group_name: str,
    ingredient_codes: Dict[str, Set[str]],
) -> bool:
    config = HF_MEDICATION_GROUPS[group_name]
    if any(
        system == RXNORM_SYSTEM and code in ingredient_codes.get(group_name, set())
        for system, code in medication_codings(resource, dataset)
    ):
        return True
    pattern = config["ingredient_pattern"]
    return any(pattern.search(text) for text in medication_texts(resource, dataset))


def _has_documented_exception(
    resources: List[Dict[str, Any]],
    exception_codes: Set[str],
    report_date: date,
) -> bool:
    """Recognize explicit quality-data exception codes, never allergy inference."""
    if not exception_codes:
        return False
    for resource in resources:
        # An AllergyIntolerance by itself is not a Q005/Q008 exception.
        if resource.get("resourceType") == "AllergyIntolerance":
            continue
        if resource.get("status") in {"entered-in-error", "cancelled", "refuted"}:
            continue
        documented_on = resource_date(resource)
        if documented_on is not None and documented_on > report_date:
            continue
        resource_codes = {
            code
            for _, code in codes(resource.get("code")) + codes(resource.get("type"))
        }
        if resource_codes.intersection(exception_codes):
            return True
    return False


MEDICATION_GROUP_MEASURES = {"beta-blocker": "Q008", "raas-therapy": "Q005"}


def assess_medication_therapy(
    dataset: FHIRDataset,
    *,
    today: Optional[date] = None,
    eligible_patient_ids: Optional[Set[str]] = None,
    rxnorm_ingredient_codes: Optional[Dict[str, Set[str]]] = None,
    exception_codes_by_group: Optional[Dict[str, Set[str]]] = None,
) -> Dict[str, Dict[str, Any]]:
    """Return the full per-patient therapy assessment, including met results.

    ``lvsd`` is one of ``documented``, ``not_present`` (a usable LVEF exists but
    none is 40% or lower) or ``lvef_not_documented``. ``groups`` is only filled
    when LVSD is documented; each group is ``on_therapy``, ``exception`` or
    ``not_found`` and lists the matching current medication names.
    """
    report_date = today or date.today()
    eligible = eligible_patient_ids
    if eligible is None:
        eligible = {
            patient["id"]
            for patient in dataset.resources_by_type.get("Patient", [])
            if isinstance(patient.get("id"), str)
        }

    ingredient_codes = rxnorm_ingredient_codes or {}
    custom_exceptions = exception_codes_by_group or {}
    resources_by_patient = _resources_by_patient(dataset)
    assessments: Dict[str, Dict[str, Any]] = {}

    for patient_id in sorted(eligible):
        resources = resources_by_patient.get(patient_id, [])
        if not has_lvsd(resources, report_date, LVSD_QUALITY_CODES):
            assessments[patient_id] = {
                "lvsd": (
                    "not_present"
                    if _has_documented_lvef(resources, report_date)
                    else "lvef_not_documented"
                ),
                "groups": {},
            }
            continue

        current_medications = [
            resource
            for resource in resources
            if _is_current_therapy(resource, report_date)
        ]
        groups: Dict[str, Dict[str, Any]] = {}
        for group_name in sorted(HF_MEDICATION_GROUPS):
            config = HF_MEDICATION_GROUPS[group_name]
            exception_codes = set(config["exception_codes"])
            exception_codes.update(custom_exceptions.get(group_name, set()))
            matching = [
                medication
                for medication in current_medications
                if _matches_group(medication, dataset, group_name, ingredient_codes)
            ]
            names: List[str] = []
            for medication in matching:
                texts = medication_texts(medication, dataset)
                if texts and texts[0] not in names:
                    names.append(texts[0])
            if _has_documented_exception(resources, exception_codes, report_date):
                status = "exception"
            elif matching:
                status = "on_therapy"
            else:
                status = "not_found"
            groups[group_name] = {"status": status, "medications": names}
        assessments[patient_id] = {"lvsd": "documented", "groups": groups}

    return assessments


def identify_medication_gaps(
    dataset: FHIRDataset,
    *,
    today: Optional[date] = None,
    eligible_patient_ids: Optional[Set[str]] = None,
    rxnorm_ingredient_codes: Optional[Dict[str, Set[str]]] = None,
    exception_codes_by_group: Optional[Dict[str, Set[str]]] = None,
) -> List[GapFinding]:
    """Assess potential Q005/Q008 medication gaps for HF patients with LVSD.

    Open findings are potential gaps only. Missing/ unusable LVEF documentation
    produces a separate ``not_calculable`` finding titled "LVEF not documented".
    Patients without LVSD produce no medication findings.
    """
    report_date = today or date.today()
    assessments = assess_medication_therapy(
        dataset,
        today=report_date,
        eligible_patient_ids=eligible_patient_ids,
        rxnorm_ingredient_codes=rxnorm_ingredient_codes,
        exception_codes_by_group=exception_codes_by_group,
    )
    findings: List[GapFinding] = []

    for patient_id in sorted(assessments):
        assessment = assessments[patient_id]
        if assessment["lvsd"] == "lvef_not_documented":
            findings.append(
                GapFinding(
                    gap_id="lvef-not-documented:{0}".format(patient_id),
                    patient_id=patient_id,
                    rule_id="hf-lvef-not-documented",
                    title="LVEF not documented",
                    status="not_calculable",
                    evidence={
                        "as_of": report_date.isoformat(),
                        "message": (
                            "LVEF not documented; Q005/Q008 medication-gap "
                            "assessment is not calculable."
                        ),
                    },
                )
            )
            continue

        for group_name in sorted(assessment["groups"]):
            if assessment["groups"][group_name]["status"] != "not_found":
                continue
            findings.append(
                GapFinding(
                    gap_id="medication-gap:{0}:{1}".format(patient_id, group_name),
                    patient_id=patient_id,
                    rule_id="hf-potential-missing-medication",
                    title="Potential missing {0} medication".format(group_name),
                    status="open",
                    evidence={
                        "as_of": report_date.isoformat(),
                        "medication_group": group_name,
                        "matching_method": (
                            "ingredient name or configured RxNorm ingredient code"
                        ),
                        "requires_clinical_review": True,
                    },
                )
            )

    return findings
