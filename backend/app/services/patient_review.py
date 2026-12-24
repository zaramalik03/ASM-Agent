"""Generate explicit patient review outcomes, physician briefs, and panel summaries.

Rules that hold everywhere in this module:
- Every measure gets an explicit outcome for every patient. "Not calculable"
  and "not applicable" are their own states and are never shown as OK.
- Q492 and cost are computed by CMS from claims; no result is produced here.
- Q377 has no fallback: only structured, configured instruments count.
- When encounter value sets are not configured, Q005/Q008/Q236 fall back to a
  clearly labelled clinical check built from structured data. It is not an
  official measure result.
- Only internal patient IDs are returned, never names.
"""
from datetime import date
from typing import Any, Dict, List, Optional

from app.gaps.bp_extractions import BPReading, extract_bp_readings, latest_bp_by_patient
from app.gaps.measure_common import (
    SNOMED_SYSTEM,
    age_on,
    has_active_condition,
    patient_id_for,
)
from app.gaps.medication_gaps import assess_medication_therapy
from app.models import FHIRDataset
from app.services.clinical_fields import (
    HEART_FAILURE_SNOMED_CODES,
    HYPERTENSION_SNOMED_CODES,
    build_clinical_fields,
    is_deceased,
)
from app.services.utilization import (
    build_drivers,
    build_utilization_fields,
    summarize_utilization,
)
from app.services.value_sets import MeasureValueSets, is_configured

REVIEW_NOTE = "Requires clinician review. Not clinical or financial advice."

STATUS_LABELS = {
    "ok": "OK",
    "needs_action": "Needs action",
    "exception": "Documented exception",
    "not_applicable": "Not applicable",
    "not_calculable": "Not calculable",
    "cms_computed": "Computed by CMS",
}
BASIS_LABELS = {
    "measure_criteria": "Measure criteria (prototype, configured value sets)",
    "clinical_check": "Clinical check \u2013 not an official measure result",
    "none": None,
}
PATIENT_STATUS_LABELS = {
    "needs_action": "Needs action",
    "data_needed": "Data needed",
    "no_open_items": "No open items",
    "not_in_scope": "Not in scope",
}
PATIENT_STATUS_ORDER = ["needs_action", "data_needed", "no_open_items", "not_in_scope"]

MEASURE_TITLES = {
    "Q005": "ACE inhibitor, ARB or ARNI therapy for LVSD",
    "Q008": "Beta-blocker therapy for LVSD",
    "Q236": "Controlling high blood pressure",
    "Q377": "Functional status assessment (KCCQ or MLHFQ)",
    "Q492": "Risk-standardized cardiovascular admissions",
}
MEASURE_ORDER = ["Q008", "Q005", "Q236", "Q377", "Q492"]
OUTCOME_STATUS = {
    "performance_met": "ok",
    "performance_not_met": "needs_action",
    "denominator_exception": "exception",
}
MEDICATION_GROUP = {"Q005": "raas-therapy", "Q008": "beta-blocker"}
ENCOUNTER_VALUE_SETS = {
    "Q005": ("outpatient_cpt_codes", "inpatient_discharge_cpt_codes"),
    "Q008": ("outpatient_cpt_codes", "inpatient_discharge_cpt_codes"),
    "Q236": ("qualifying_cpt_codes",),
    "Q377": ("outpatient_cpt_codes",),
}


def _measure(measure_id, status, summary, *, basis="none", reason_type=None, evidence=None):
    return {
        "measure_id": measure_id,
        "title": MEASURE_TITLES[measure_id],
        "status": status,
        "status_label": STATUS_LABELS[status],
        "basis": basis,
        "basis_label": BASIS_LABELS[basis],
        # patient_data | configuration | cms | None
        "reason_type": reason_type,
        "summary": summary,
        "evidence": evidence or [],
    }


def _evidence(label, value, on=None):
    return {"label": label, "value": value, "date": on}


def _field(fields: List[Dict[str, Any]], key: str) -> Dict[str, Any]:
    return next(field for field in fields if field["key"] == key)


def _field_evidence(fields, key) -> List[Dict[str, Any]]:
    field = _field(fields, key)
    if field["status"] != "available":
        return [_evidence(field["label"], "Unavailable \u2013 {}".format(field["reason"]))]
    value = "{} {}".format(field["value"], field["unit"]) if field["unit"] else field["value"]
    return [_evidence(field["label"], str(value), field["date"])]


def _official_result(clinical_report, measure_id, patient_id):
    report = clinical_report.get("quality_measures", {}).get(measure_id, {})
    for result in report.get("patient_results", []):
        if result.get("patient_id") == patient_id:
            return result
    return None


def _medication_measure(
    measure_id, patient_id, clinical_report, value_sets, in_hf_cohort, assessment, fields
):
    official = _official_result(clinical_report, measure_id, patient_id)
    if official is not None:
        status = OUTCOME_STATUS[official["outcome"]]
        return _measure(
            measure_id,
            status,
            {
                "ok": "Therapy documented for the qualifying encounter.",
                "needs_action": "No qualifying therapy or exception documented.",
                "exception": "A documented reason for not prescribing is on file.",
            }[status],
            basis="measure_criteria",
            evidence=[
                _evidence("Qualifying encounter", official.get("criteria"), official.get("encounter_date"))
            ] + _field_evidence(fields, "lvef"),
        )
    if is_configured(value_sets, measure_id, *ENCOUNTER_VALUE_SETS[measure_id]):
        return _measure(
            measure_id,
            "not_applicable",
            "Does not meet the configured denominator criteria, or is excluded.",
            basis="measure_criteria",
        )

    if not in_hf_cohort:
        return _measure(
            measure_id,
            "not_applicable",
            "No active, confirmed heart-failure diagnosis on file.",
            basis="clinical_check",
        )
    lvsd = (assessment or {}).get("lvsd")
    if lvsd == "lvef_not_documented":
        return _measure(
            measure_id,
            "not_calculable",
            "LVEF not documented as a structured result, so LVSD cannot be established.",
            basis="clinical_check",
            reason_type="patient_data",
            evidence=_field_evidence(fields, "lvef"),
        )
    if lvsd != "documented":
        return _measure(
            measure_id,
            "not_applicable",
            "No documented LVEF of 40% or lower; the measure applies to LVSD only.",
            basis="clinical_check",
            evidence=_field_evidence(fields, "lvef"),
        )

    group = assessment["groups"][MEDICATION_GROUP[measure_id]]
    therapy_key = "beta_blocker" if measure_id == "Q008" else "raas_therapy"
    evidence = _field_evidence(fields, "lvef") + _field_evidence(fields, therapy_key)
    if group["status"] == "on_therapy":
        return _measure(
            measure_id, "ok", "Current qualifying therapy found.",
            basis="clinical_check", evidence=evidence,
        )
    if group["status"] == "exception":
        return _measure(
            measure_id, "exception",
            "A documented reason for not prescribing is on file.",
            basis="clinical_check", evidence=evidence,
        )
    return _measure(
        measure_id, "needs_action",
        "LVSD documented and no current qualifying therapy or documented exception found.",
        basis="clinical_check", evidence=evidence,
    )


def _bp_measure(
    patient, patient_id, resources, clinical_report, value_sets, period_bp, period_start, as_of
):
    def bp_evidence(systolic, diastolic, on):
        if systolic is None or diastolic is None:
            return [_evidence("Blood pressure in measurement period", "No complete reading")]
        return [
            _evidence(
                "Most recent blood pressure in measurement period",
                "{:g}/{:g} mmHg".format(systolic, diastolic),
                on,
            )
        ]

    official = _official_result(clinical_report, "Q236", patient_id)
    if official is not None:
        status = OUTCOME_STATUS[official["outcome"]]
        return _measure(
            "Q236",
            status,
            "Most recent reading is below 140/90 mmHg."
            if status == "ok"
            else "Most recent reading is not below 140/90 mmHg, or no reading was recorded.",
            basis="measure_criteria",
            evidence=bp_evidence(
                official.get("systolic"), official.get("diastolic"),
                official.get("most_recent_bp_date"),
            ),
        )
    if is_configured(value_sets, "Q236", *ENCOUNTER_VALUE_SETS["Q236"]):
        return _measure(
            "Q236", "not_applicable",
            "Does not meet the configured denominator criteria, or is excluded.",
            basis="measure_criteria",
        )

    age = age_on(patient, as_of)
    if age is None and patient.get("birthDate"):
        return _measure(
            "Q236", "not_applicable", "Applies to ages 18\u201385.", basis="clinical_check",
        )
    if age is None:
        return _measure(
            "Q236", "not_calculable", "Birth date not recorded, so age cannot be checked.",
            basis="clinical_check", reason_type="patient_data",
        )
    if age < 18 or age > 85:
        return _measure(
            "Q236", "not_applicable", "Applies to ages 18\u201385.", basis="clinical_check",
        )
    if not has_active_condition(
        resources, as_of, {(SNOMED_SYSTEM, code) for code in HYPERTENSION_SNOMED_CODES}
    ):
        return _measure(
            "Q236", "not_applicable",
            "No active hypertension diagnosis on file; Q236 is a hypertension measure.",
            basis="clinical_check",
        )
    if period_bp is None:
        return _measure(
            "Q236", "needs_action",
            "No complete blood-pressure reading since {}.".format(period_start.isoformat()),
            basis="clinical_check",
            evidence=bp_evidence(None, None, None),
        )
    controlled = period_bp.systolic < 140 and period_bp.diastolic < 90
    return _measure(
        "Q236",
        "ok" if controlled else "needs_action",
        "Most recent reading is below 140/90 mmHg."
        if controlled
        else "Most recent reading is not below 140/90 mmHg.",
        basis="clinical_check",
        evidence=bp_evidence(
            period_bp.systolic, period_bp.diastolic, period_bp.observed_on.isoformat()
        ),
    )


def _functional_status_measure(patient_id, clinical_report, value_sets):
    official = _official_result(clinical_report, "Q377", patient_id)
    configured = is_configured(
        value_sets, "Q377", "functional_status_instrument_ids"
    ) and is_configured(value_sets, "Q377", *ENCOUNTER_VALUE_SETS["Q377"])
    if official is not None and configured:
        status = OUTCOME_STATUS[official["outcome"]]
        return _measure(
            "Q377",
            status,
            "A structured assessment and its 30\u2013180 day follow-up are on file."
            if status == "ok"
            else "No structured assessment with a 30\u2013180 day follow-up using the same instrument.",
            basis="measure_criteria",
        )
    if configured:
        return _measure(
            "Q377", "not_applicable",
            "Does not meet the configured denominator criteria, or is excluded.",
            basis="measure_criteria",
        )
    return _measure(
        "Q377", "not_calculable",
        "Needs structured KCCQ or MLHFQ responses and configured instrument and "
        "encounter value sets. There is no fallback; results are never inferred "
        "from notes or scanned documents.",
        reason_type="configuration",
    )


def _q492_measure():
    return _measure(
        "Q492", "cms_computed",
        "CMS computes this measure from claims. No patient-level result or "
        "prediction is produced here.",
        reason_type="cms",
    )


def build_patient_review(
    patient: Dict[str, Any],
    resources: List[Dict[str, Any]],
    clinical_report: Dict[str, Any],
    as_of: date,
    *,
    value_sets: MeasureValueSets,
    latest_bp: Optional[BPReading],
    period_bp: Optional[BPReading],
    medication_assessment: Optional[Dict[str, Any]],
    dataset: Optional[FHIRDataset] = None,
) -> Dict[str, Any]:
    patient_id = patient["id"]
    period = clinical_report["performance_period"]
    period_start = date.fromisoformat(period["start"])
    in_hf_cohort = patient_id in clinical_report["heart_failure_cohort"][
        "patient_ids"
    ] and has_active_condition(
        resources, as_of, {(SNOMED_SYSTEM, code) for code in HEART_FAILURE_SNOMED_CODES}
    )
    functional_configured = is_configured(
        value_sets, "Q377", "functional_status_instrument_ids"
    )
    fields = build_clinical_fields(
        patient,
        resources,
        as_of,
        latest_bp=latest_bp,
        medication_assessment=medication_assessment if in_hf_cohort else None,
        functional_status_configured=functional_configured,
        dataset=dataset,
        value_sets=value_sets,
    )
    utilization = summarize_utilization(
        resources,
        as_of,
        heart_failure_snomed_codes=HEART_FAILURE_SNOMED_CODES,
        value_sets=value_sets,
    )
    fields += build_utilization_fields(utilization)
    deceased = is_deceased(patient, as_of)
    # Drivers are flagged for living heart-failure patients only.
    drivers: List[Dict[str, Any]] = (
        build_drivers(utilization, as_of) if in_hf_cohort and deceased is None else []
    )

    reminders: List[Dict[str, Any]] = []
    if deceased is not None:
        measures = [
            _measure(
                measure_id, "not_applicable",
                "Patient is recorded as deceased; no review actions are generated.",
            )
            for measure_id in MEASURE_ORDER[:-1]
        ] + [_q492_measure()]
    else:
        by_id = {
            "Q008": _medication_measure(
                "Q008", patient_id, clinical_report, value_sets, in_hf_cohort,
                medication_assessment, fields,
            ),
            "Q005": _medication_measure(
                "Q005", patient_id, clinical_report, value_sets, in_hf_cohort,
                medication_assessment, fields,
            ),
            "Q236": _bp_measure(
                patient, patient_id, resources, clinical_report, value_sets,
                period_bp, period_start, as_of,
            ),
            "Q377": _functional_status_measure(patient_id, clinical_report, value_sets),
            "Q492": _q492_measure(),
        }
        measures = [by_id[measure_id] for measure_id in MEASURE_ORDER]
        if in_hf_cohort:
            for gap in clinical_report["blood_pressure_gaps"]["gaps"]:
                if gap["patient_id"] != patient_id:
                    continue
                evidence = gap.get("evidence", {})
                reminders.append(
                    {
                        "reminder_id": gap["gap_id"],
                        "title": gap["title"],
                        "summary": (
                            "Monitoring reminder for heart-failure patients "
                            "({}-day window). This is not measure Q236."
                        ).format(evidence.get("overdue_days")),
                        "evidence": [
                            _evidence(
                                "Last valid blood pressure",
                                "{:g}/{:g} mmHg".format(
                                    evidence["last_systolic"], evidence["last_diastolic"]
                                )
                                if evidence.get("last_bp_date")
                                else "None on file",
                                evidence.get("last_bp_date"),
                            )
                        ],
                    }
                )

    statuses = [measure["status"] for measure in measures]
    if deceased is not None:
        status = "not_in_scope"
    elif "needs_action" in statuses or any(
        driver["kind"] == "action" for driver in drivers
    ):
        status = "needs_action"
    elif any(measure["reason_type"] == "patient_data" for measure in measures):
        status = "data_needed"
    elif reminders:
        status = "needs_action"
    elif drivers:
        status = "data_needed"
    elif "ok" in statuses or "exception" in statuses:
        status = "no_open_items"
    else:
        status = "not_in_scope"

    return {
        "patient_id": patient_id,
        "as_of": as_of.isoformat(),
        "performance_period": period,
        "heart_failure_cohort_member": in_hf_cohort,
        "deceased": deceased is not None,
        "status": status,
        "status_label": PATIENT_STATUS_LABELS[status],
        "measure_counts": {
            key: statuses.count(key) for key in STATUS_LABELS
        },
        "measures": measures,
        "reminders": reminders,
        "drivers": drivers,
        "clinical_fields": fields,
        "review_note": REVIEW_NOTE,
    }


def build_population_review(
    dataset: FHIRDataset,
    clinical_report: Dict[str, Any],
    as_of: date,
    value_sets: Optional[MeasureValueSets] = None,
) -> Dict[str, Dict[str, Any]]:
    value_sets = value_sets or {}
    period_start = date.fromisoformat(clinical_report["performance_period"]["start"])

    resources_by_patient: Dict[str, List[Dict[str, Any]]] = {}
    for resource_type, resources in dataset.resources_by_type.items():
        if resource_type == "Patient":
            continue
        for resource in resources:
            patient_id = patient_id_for(resource, dataset)
            if patient_id:
                resources_by_patient.setdefault(patient_id, []).append(resource)

    readings = extract_bp_readings(dataset, as_of=as_of)
    latest_bp = latest_bp_by_patient(readings)
    period_bp = latest_bp_by_patient(
        [reading for reading in readings if reading.observed_on >= period_start]
    )
    assessments = assess_medication_therapy(
        dataset,
        today=as_of,
        eligible_patient_ids=set(clinical_report["heart_failure_cohort"]["patient_ids"]),
    )

    reviews: Dict[str, Dict[str, Any]] = {}
    for patient in dataset.resources_by_type.get("Patient", []):
        patient_id = patient.get("id")
        if not isinstance(patient_id, str):
            continue
        reviews[patient_id] = build_patient_review(
            patient,
            resources_by_patient.get(patient_id, []),
            clinical_report,
            as_of,
            value_sets=value_sets,
            latest_bp=latest_bp.get(patient_id),
            period_bp=period_bp.get(patient_id),
            medication_assessment=assessments.get(patient_id),
            dataset=dataset,
        )
    return reviews


# --------------------------------------------------------------------------
# Physician brief
# --------------------------------------------------------------------------

BRIEF_ACTIONS = {
    "Q008": (
        1,
        "Review beta-blocker therapy",
        "If clinically appropriate, consider bisoprolol, carvedilol or "
        "sustained-release metoprolol succinate, or document the medical, "
        "patient or system reason it is not prescribed.",
        "Q008: beta-blocker therapy for heart failure with LVSD (LVEF 40% or lower).",
    ),
    "Q005": (
        2,
        "Review ACE inhibitor, ARB or ARNI therapy",
        "If clinically appropriate, consider an ACE inhibitor, ARB or ARNI, or "
        "document the medical, patient or system reason it is not prescribed.",
        "Q005: ACE inhibitor, ARB or ARNI therapy for heart failure with LVSD "
        "(LVEF 40% or lower).",
    ),
    "Q236": (
        3,
        "Review blood-pressure control",
        "Recheck blood pressure this visit and review management if it remains "
        "at or above 140/90 mmHg.",
        "Q236: most recent blood pressure below 140/90 mmHg for patients aged "
        "18\u201385 with hypertension.",
    ),
    "Q377": (
        4,
        "Complete a structured functional-status assessment",
        "Record a KCCQ or MLHFQ as structured data and repeat the same "
        "instrument 30\u2013180 days later.",
        "Q377: functional status assessment for heart failure (eCQM, no fallback).",
    ),
}


def build_brief(review: Dict[str, Any]) -> Dict[str, Any]:
    """Turn a patient review into a prioritized, evidence-backed brief."""
    items: List[Dict[str, Any]] = []
    limits: List[str] = []

    for measure in review["measures"]:
        measure_id = measure["measure_id"]
        if measure["status"] == "needs_action":
            rank, title, action, rationale = BRIEF_ACTIONS[measure_id]
            items.append(
                {
                    "rank": rank,
                    "kind": "action",
                    "measure_id": measure_id,
                    "title": title,
                    "action": action,
                    "rationale": rationale,
                    "finding": measure["summary"],
                    "basis_label": measure["basis_label"],
                    "evidence": measure["evidence"],
                }
            )
        elif measure["reason_type"] == "patient_data":
            items.append(
                {
                    "rank": 5 + MEASURE_ORDER.index(measure_id),
                    "kind": "data",
                    "measure_id": measure_id,
                    "title": "Missing data for {}".format(measure_id),
                    "action": "Document the missing result as structured data so "
                    "this measure can be assessed.",
                    "rationale": "{}: {}".format(measure_id, measure["title"]),
                    "finding": measure["summary"],
                    "basis_label": measure["basis_label"],
                    "evidence": measure["evidence"],
                }
            )
        elif measure["reason_type"] in {"configuration", "cms"}:
            limits.append("{}: {}".format(measure_id, measure["summary"]))

    for reminder in review["reminders"]:
        items.append(
            {
                "rank": 20,
                "kind": "reminder",
                "measure_id": None,
                "title": reminder["title"],
                "action": "Record a blood-pressure reading at this visit.",
                "rationale": reminder["summary"],
                "finding": reminder["title"],
                "basis_label": "Monitoring reminder \u2013 not a quality measure",
                "evidence": reminder["evidence"],
            }
        )

    for driver in review.get("drivers", []):
        items.append(
            {
                "rank": driver["rank"],
                "kind": driver["kind"],
                "measure_id": None,
                "title": driver["title"],
                "action": driver["action"],
                "rationale": driver["rationale"],
                "finding": driver["finding"],
                "basis_label": "Counted from structured encounters in this data source",
                "evidence": driver["evidence"],
            }
        )

    items.sort(key=lambda item: item["rank"])
    for position, item in enumerate(items, start=1):
        item["priority"] = position
        del item["rank"]

    key_facts = [
        field
        for field in review["clinical_fields"]
        if field["key"]
        in {
            "age", "sex", "heart_failure", "hypertension", "lvef", "nyha_class",
            "blood_pressure", "beta_blocker", "raas_therapy", "mra",
            "sglt2_inhibitor", "potassium", "creatinine", "egfr",
            "hf_admissions", "hf_ed_visits", "days_since_hf_discharge",
            "follow_up_7_days", "echo_count", "hrsn_screening",
        }
    ]
    brief = {
        "patient_id": review["patient_id"],
        "as_of": review["as_of"],
        "status": review["status"],
        "status_label": review["status_label"],
        "deceased": review["deceased"],
        "items": items,
        "measure_outcomes": [
            {
                "measure_id": measure["measure_id"],
                "status": measure["status"],
                "status_label": measure["status_label"],
                "summary": measure["summary"],
            }
            for measure in review["measures"]
        ],
        "key_facts": key_facts,
        "limits": limits,
        "review_note": REVIEW_NOTE,
    }
    brief["text"] = render_brief_text(brief)
    return brief


def _fact_text(field: Dict[str, Any]) -> str:
    if field["status"] != "available":
        return "{}: unavailable ({})".format(field["label"], field["reason"])
    value = "{} {}".format(field["value"], field["unit"]) if field["unit"] else field["value"]
    dated = " ({})".format(field["date"]) if field["date"] else ""
    return "{}: {}{}".format(field["label"], value, dated)


def render_brief_text(brief: Dict[str, Any]) -> str:
    lines = [
        "PRE-VISIT PHYSICIAN BRIEF",
        "Patient ID: {}".format(brief["patient_id"]),
        "As of: {}".format(brief["as_of"]),
        "Status: {}".format(brief["status_label"]),
        "",
        "PRIORITIZED ITEMS",
    ]
    if brief["deceased"]:
        lines.append("Patient is recorded as deceased. No actions generated.")
    elif not brief["items"]:
        lines.append("No open items from the available structured data.")
    for item in brief["items"]:
        lines.append("{}. {}".format(item["priority"], item["title"]))
        lines.append("   Finding: {}".format(item["finding"]))
        lines.append("   Suggested action: {}".format(item["action"]))
        lines.append("   Basis: {}".format(item["rationale"]))
        if item["basis_label"]:
            lines.append("   Source: {}".format(item["basis_label"]))
        for evidence in item["evidence"]:
            dated = " ({})".format(evidence["date"]) if evidence["date"] else ""
            lines.append(
                "   Evidence: {}: {}{}".format(evidence["label"], evidence["value"], dated)
            )
    lines += ["", "MEASURE OUTCOMES"]
    lines += [
        "- {} [{}]: {}".format(
            outcome["measure_id"], outcome["status_label"].upper(), outcome["summary"]
        )
        for outcome in brief["measure_outcomes"]
    ]
    lines += ["", "KEY CLINICAL FACTS"]
    lines += ["- {}".format(_fact_text(field)) for field in brief["key_facts"]]
    if brief["limits"]:
        lines += ["", "NOT ASSESSED HERE"]
        lines += ["- {}".format(limit) for limit in brief["limits"]]
    lines += ["", brief["review_note"]]
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Panel summary
# --------------------------------------------------------------------------

def build_panel_summary(reviews: Dict[str, Dict[str, Any]], as_of: date) -> Dict[str, Any]:
    groups = []
    for status in PATIENT_STATUS_ORDER:
        patients = []
        for patient_id in sorted(reviews):
            review = reviews[patient_id]
            if review["status"] != status:
                continue
            brief = build_brief(review)
            patients.append(
                {
                    "patient_id": patient_id,
                    "heart_failure_cohort_member": review["heart_failure_cohort_member"],
                    "deceased": review["deceased"],
                    "measure_counts": review["measure_counts"],
                    "open_item_count": len(brief["items"]),
                    "top_item": brief["items"][0]["title"] if brief["items"] else None,
                    "brief_path": "/patients/{}/brief".format(patient_id),
                }
            )
        patients.sort(key=lambda entry: (-entry["open_item_count"], entry["patient_id"]))
        groups.append(
            {
                "status": status,
                "label": PATIENT_STATUS_LABELS[status],
                "patient_count": len(patients),
                "patients": patients,
            }
        )
    return {
        "as_of": as_of.isoformat(),
        "patient_count": len(reviews),
        "heart_failure_cohort_count": sum(
            review["heart_failure_cohort_member"] for review in reviews.values()
        ),
        "groups": groups,
        "review_note": REVIEW_NOTE,
    }
