"""Extract documented utilization counts as review drivers without calculating CMS scores.

Everything here is counted from coded, dated FHIR resources in this data
source. Nothing is estimated: when the data or a code list is missing the
field is returned as ``unavailable`` with the reason.

These are *drivers* for the measures CMS computes from claims (Q492 and the
heart-failure episode cost measure). No score, rate or cost is produced.
"""
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Set, Tuple

from app.gaps.measure_common import (
    LOINC_SYSTEM,
    SNOMED_SYSTEM,
    codes,
    parse_fhir_date,
    resource_date,
)

LOOKBACK_DAYS = 365
POST_DISCHARGE_WINDOW_DAYS = 30
FOLLOW_UP_WINDOW_DAYS = 7
# Thresholds for the "high utilization" brief item. Practice policy, not a CMS
# definition: have a clinician confirm them.
HIGH_UTILIZATION_ADMISSIONS = 2
HIGH_UTILIZATION_ADMISSIONS_PLUS_ED = 3
REPEAT_ECHO_COUNT = 2

INPATIENT_CLASSES = {"IMP", "ACUTE", "NONAC"}
EMERGENCY_CLASSES = {"EMER"}
FOLLOW_UP_CLASSES = {"AMB", "HH", "VR"}
EXCLUDED_ENCOUNTER_STATUSES = {"cancelled", "entered-in-error", "planned"}
VALID_OBSERVATION_STATUSES = {"final", "amended", "corrected"}
# LOINC panel codes for structured health-related social needs screening:
# PRAPARE and the CMS Accountable Health Communities tool.
HRSN_SCREENING_LOINC = {"93025-5": "PRAPARE", "96777-8": "AHC HRSN screening tool"}

GROUP_UTILIZATION = "Utilization (last 12 months)"
GROUP_PROGRAM = "Program"
DATA_SCOPE = "Counted from encounters in this data source only"


def _available(key, label, value, *, group, unit=None, on=None, source=None):
    return {
        "key": key, "label": label, "group": group, "status": "available",
        "value": value, "unit": unit,
        "date": on.isoformat() if isinstance(on, date) else on,
        "source": source, "reason": None,
    }


def _unavailable(key, label, reason, *, group):
    return {
        "key": key, "label": label, "group": group, "status": "unavailable",
        "value": None, "unit": None, "date": None, "source": None, "reason": reason,
    }


def _class_codes(encounter: Dict[str, Any]) -> Set[str]:
    value = encounter.get("class")
    if isinstance(value, dict) and isinstance(value.get("code"), str):
        return {value["code"]}
    found: Set[str] = set()
    for item in value if isinstance(value, list) else [value]:
        found.update(code for _, code in codes(item))
    return found


def _period(encounter: Dict[str, Any]) -> Tuple[Optional[date], Optional[date]]:
    period = encounter.get("period")
    if not isinstance(period, dict):
        return None, None
    return parse_fhir_date(period.get("start")), parse_fhir_date(period.get("end"))


def _has_reason(encounter, snomed_codes: Set[str], extra_codes: Set[str]) -> bool:
    for reason in encounter.get("reasonCode") or []:
        for system, code in codes(reason):
            if (system == SNOMED_SYSTEM and code in snomed_codes) or code in extra_codes:
                return True
    return False


def summarize_utilization(
    resources: List[Dict[str, Any]],
    as_of: date,
    *,
    heart_failure_snomed_codes: Set[str],
    value_sets: Optional[Dict[str, Dict[str, Set[str]]]] = None,
) -> Dict[str, Any]:
    """Return counted facts; ``None`` means the fact cannot be established."""
    config = (value_sets or {}).get("utilization", {})
    extra_reason_codes = config.get("heart_failure_reason_codes", set())
    echo_codes = config.get("echocardiography_codes", set())
    window_start = as_of - timedelta(days=LOOKBACK_DAYS)

    encounters = [
        resource
        for resource in resources
        if resource.get("resourceType") == "Encounter"
        and resource.get("status") not in EXCLUDED_ENCOUNTER_STATUSES
    ]
    dated = [(encounter, *_period(encounter)) for encounter in encounters]
    dated = [entry for entry in dated if entry[1] is not None and entry[1] <= as_of]

    facts: Dict[str, Any] = {
        "has_encounters": bool(dated),
        "admissions": None, "ed_visits": None,
        "last_discharge": None, "days_since_discharge": None, "follow_up": None,
        "echo_count": None, "hrsn": None,
    }
    if dated:
        admissions = ed_visits = 0
        discharges: List[date] = []
        for encounter, start, end in dated:
            if not _has_reason(encounter, heart_failure_snomed_codes, extra_reason_codes):
                continue
            classes = _class_codes(encounter)
            in_window = window_start < start <= as_of
            if classes & INPATIENT_CLASSES:
                admissions += in_window
                if encounter.get("status") == "finished" and end is not None and end <= as_of:
                    discharges.append(end)
            elif classes & EMERGENCY_CLASSES:
                ed_visits += in_window
        facts["admissions"], facts["ed_visits"] = admissions, ed_visits
        if discharges:
            last = max(discharges)
            facts["last_discharge"] = last
            facts["days_since_discharge"] = (as_of - last).days
            followed = any(
                classes_start is not None
                and last < classes_start <= last + timedelta(days=FOLLOW_UP_WINDOW_DAYS)
                for encounter, classes_start, _ in dated
                if _class_codes(encounter) & FOLLOW_UP_CLASSES
            )
            if followed:
                facts["follow_up"] = "yes"
            elif (as_of - last).days < FOLLOW_UP_WINDOW_DAYS:
                facts["follow_up"] = "window_open"
            else:
                facts["follow_up"] = "no"

    if echo_codes:
        facts["echo_count"] = sum(
            1
            for resource in resources
            if resource.get("resourceType") == "Procedure"
            and resource.get("status") == "completed"
            and any(code in echo_codes for _, code in codes(resource.get("code")))
            and (performed := resource_date(resource)) is not None
            and window_start < performed <= as_of
        )

    latest: Optional[Tuple[date, str]] = None
    for resource in resources:
        if resource.get("resourceType") != "Observation":
            continue
        if resource.get("status") not in VALID_OBSERVATION_STATUSES:
            continue
        matched = [
            code for system, code in codes(resource.get("code"))
            if system == LOINC_SYSTEM and code in HRSN_SCREENING_LOINC
        ]
        observed_on = resource_date(resource)
        if not matched or observed_on is None or observed_on > as_of:
            continue
        if latest is None or observed_on > latest[0]:
            latest = (observed_on, matched[0])
    if latest is not None:
        facts["hrsn"] = {
            "date": latest[0], "code": latest[1],
            "this_calendar_year": latest[0].year == as_of.year,
        }
    return facts


def build_utilization_fields(facts: Dict[str, Any]) -> List[Dict[str, Any]]:
    fields: List[Dict[str, Any]] = []
    no_encounters = "No dated encounters on file"
    for key, label, source in (
        ("hf_admissions", "Heart-failure admissions", "Encounter class IMP with a heart-failure reason code"),
        ("hf_ed_visits", "Heart-failure ED visits", "Encounter class EMER with a heart-failure reason code"),
    ):
        value = facts["admissions" if key == "hf_admissions" else "ed_visits"]
        fields.append(
            _available(key, label, value, group=GROUP_UTILIZATION,
                       source="{}. {}".format(source, DATA_SCOPE))
            if value is not None
            else _unavailable(key, label, no_encounters, group=GROUP_UTILIZATION)
        )

    if facts["last_discharge"] is not None:
        fields.append(_available(
            "days_since_hf_discharge", "Days since last heart-failure discharge",
            facts["days_since_discharge"], unit="days", on=facts["last_discharge"],
            source="Encounter.period.end", group=GROUP_UTILIZATION,
        ))
        fields.append(_available(
            "follow_up_7_days", "Visit within 7 days of that discharge",
            {"yes": "Yes", "no": "No", "window_open": "Not yet \u2013 window still open"}[facts["follow_up"]],
            source="Ambulatory, home or virtual encounter after discharge. " + DATA_SCOPE,
            group=GROUP_UTILIZATION,
        ))
    else:
        reason = (
            "No heart-failure inpatient discharge on file"
            if facts["has_encounters"] else no_encounters
        )
        fields.append(_unavailable(
            "days_since_hf_discharge", "Days since last heart-failure discharge",
            reason, group=GROUP_UTILIZATION,
        ))
        fields.append(_unavailable(
            "follow_up_7_days", "Visit within 7 days of that discharge",
            reason, group=GROUP_UTILIZATION,
        ))

    fields.append(
        _available("echo_count", "Echocardiograms", facts["echo_count"],
                   source="Completed Procedure with a configured echocardiography code",
                   group=GROUP_UTILIZATION)
        if facts["echo_count"] is not None
        else _unavailable("echo_count", "Echocardiograms",
                          "No echocardiography code list configured",
                          group=GROUP_UTILIZATION)
    )

    fields.append(_unavailable(
        "medicare_ffs", "Original Medicare (fee-for-service)",
        "Coverage type is not available as coded data; payer names on claims are not used",
        group=GROUP_PROGRAM,
    ))
    hrsn = facts["hrsn"]
    fields.append(
        _available(
            "hrsn_screening", "HRSN screening (most recent)",
            "Recorded \u2013 {}".format(HRSN_SCREENING_LOINC[hrsn["code"]]),
            on=hrsn["date"], source="Observation LOINC {}".format(hrsn["code"]),
            group=GROUP_PROGRAM,
        )
        if hrsn is not None
        else _unavailable(
            "hrsn_screening", "HRSN screening (most recent)",
            "No structured PRAPARE or AHC screening on file", group=GROUP_PROGRAM,
        )
    )
    fields.append(_unavailable(
        "primary_care_link", "Primary care link / collaborative care arrangement",
        "Not recorded in the FHIR data", group=GROUP_PROGRAM,
    ))
    return fields


def _evidence(label, value, on=None):
    return {"label": label, "value": str(value), "date": on.isoformat() if isinstance(on, date) else on}


Q492_DRIVER_NOTE = (
    "Q492 driver. CMS computes Q492 from claims; this flags a driver and is "
    "not a result or a prediction."
)


def build_drivers(facts: Dict[str, Any], as_of: date) -> List[Dict[str, Any]]:
    """Brief items for heart-failure patients. Never a score or a cost."""
    drivers: List[Dict[str, Any]] = []
    days = facts["days_since_discharge"]
    if days is not None and days <= POST_DISCHARGE_WINDOW_DAYS:
        follow_up = {
            "yes": "A follow-up visit within 7 days is on file.",
            "no": "No follow-up visit within 7 days is on file.",
            "window_open": "The 7-day follow-up window is still open.",
        }[facts["follow_up"]]
        drivers.append({
            "driver_id": "recent-hf-discharge", "kind": "action", "rank": 0,
            "title": "Recent heart-failure discharge",
            "finding": "Discharged {} day{} ago. {}".format(days, "" if days == 1 else "s", follow_up),
            "action": "Keep on the 30-day post-discharge list: symptom and weight "
                      "check, and review the diuretic plan.",
            "rationale": Q492_DRIVER_NOTE,
            "evidence": [_evidence("Heart-failure discharge", "Inpatient encounter ended", facts["last_discharge"])],
        })
    admissions, ed_visits = facts["admissions"], facts["ed_visits"]
    if admissions is not None and (
        admissions >= HIGH_UTILIZATION_ADMISSIONS
        or admissions + ed_visits >= HIGH_UTILIZATION_ADMISSIONS_PLUS_ED
    ):
        drivers.append({
            "driver_id": "high-hf-utilization", "kind": "action", "rank": 0.5,
            "title": "Repeated heart-failure admissions or ED visits",
            "finding": "{} admission{} and {} ED visit{} for heart failure in the last 12 months.".format(
                admissions, "" if admissions == 1 else "s", ed_visits, "" if ed_visits == 1 else "s"),
            "action": "Consider a diuretic action plan, nurse calls, remote "
                      "monitoring and a primary-care touchpoint.",
            "rationale": Q492_DRIVER_NOTE,
            "evidence": [
                _evidence("Heart-failure admissions, last 12 months", admissions),
                _evidence("Heart-failure ED visits, last 12 months", ed_visits),
            ],
        })
    if facts["echo_count"] is not None and facts["echo_count"] >= REPEAT_ECHO_COUNT:
        drivers.append({
            "driver_id": "repeat-echocardiography", "kind": "action", "rank": 4.5,
            "title": "Repeat echocardiography",
            "finding": "{} echocardiograms in the last 12 months.".format(facts["echo_count"]),
            "action": "Repeat imaging should rest on a documented change in status "
                      "or therapy; record the indication.",
            "rationale": "Cost driver. CMS computes the heart-failure episode cost "
                         "measure from claims; no cost is estimated here.",
            "evidence": [_evidence("Echocardiograms, last 12 months", facts["echo_count"])],
        })
    hrsn = facts["hrsn"]
    if hrsn is None or not hrsn["this_calendar_year"]:
        drivers.append({
            "driver_id": "hrsn-screening", "kind": "data", "rank": 12,
            "title": "No structured HRSN screening in {}".format(as_of.year),
            "finding": "No PRAPARE or AHC screening is recorded as structured data this calendar year.",
            "action": "Complete and record a health-related social needs screening, "
                      "or confirm it is documented elsewhere.",
            "rationale": "Improvement activity: HRSN screening with a primary-care connection.",
            "evidence": [
                _evidence("Most recent screening", "Recorded", hrsn["date"])
                if hrsn else _evidence("Most recent screening", "None on file")
            ],
        })
    return drivers
