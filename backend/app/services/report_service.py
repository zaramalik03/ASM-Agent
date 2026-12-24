
"""Assemble patient care-gap reports with blood-pressure and medication findings."""

from datetime import date
from typing import Any, Dict, List, Optional, Set

from app.gaps.blood_pressure import evaluate_bp_gaps
from app.gaps.heart_failure import identify_heart_failure_patients
from app.gaps.medication_gaps import identify_medication_gaps
from app.gaps.measure_q005 import calculate_q005
from app.gaps.measure_q008 import calculate_q008
from app.gaps.measure_q236 import calculate_q236
from app.gaps.measure_q377 import calculate_q377
from app.models import FHIRDataset


def get_patient_gaps(report: Dict[str, Any], patient_id: str) -> List[Dict[str, Any]]:
    gaps: List[Dict[str, Any]] = []
    for gap in report["blood_pressure_gaps"]["gaps"]:
        if gap["patient_id"] == patient_id:
            gaps.append({
                **gap,
                "category": "blood_pressure"
            })

    for gap in report["medication_gaps"]["gaps"]:
        if gap["patient_id"] == patient_id:
            gaps.append({
                **gap,
                "category": "medication"
            })

    for gap in report["heart_failure_cohort"].get("gaps", []):
        if gap["patient_id"] == patient_id:
            gaps.append({
                **gap,
                "category": "heart_failure"
            })

    for measure_id, measure_report in report.get("quality_measures", {}).items():
        for result in measure_report.get("patient_results", []):
            if (
                result.get("patient_id") != patient_id
                or result.get("outcome") != "performance_not_met"
            ):
                continue
            gaps.append(
                {
                    "gap_id": "{}:{}".format(measure_id.lower(), patient_id),
                    "patient_id": patient_id,
                    "rule_id": measure_id.lower(),
                    "title": "{} performance not met".format(measure_id),
                    "status": "open",
                    "category": "quality_measure",
                    "measure_id": measure_id,
                    "evidence": result,
                }
            )

    return gaps

# Evaluator for blood pressure gaps
def build_bp_gap_report(
    dataset: FHIRDataset,
    as_of: Optional[date] = None,
    overdue_days: int = 365,
    eligible_patient_ids: Optional[Set[str]] = None,
) -> Dict[str, object]:
    bp_findings = evaluate_bp_gaps(
        dataset,
        today=as_of,
        overdue_days=overdue_days,
        eligible_patient_ids=eligible_patient_ids,
    )
    return {
        "as_of": (as_of or date.today()).isoformat(),
        "gap_count": len(bp_findings),
        "gaps": [finding.to_dict() for finding in bp_findings],
        "data_files": dataset.files_loaded,
        "data_issues": dataset.issues,
    }


def build_medication_gap_report(
    dataset: FHIRDataset,
    as_of: Optional[date] = None,
    eligible_patient_ids: Optional[Set[str]] = None,
) -> Dict[str, object]:
    patient_ids = eligible_patient_ids
    if patient_ids is None:
        patient_ids = identify_heart_failure_patients(dataset)

    findings = identify_medication_gaps(
        dataset,
        today=as_of,
        eligible_patient_ids=patient_ids,
    )
    serialized = [finding.to_dict() for finding in findings]
    open_gaps = [finding for finding in serialized if finding["status"] == "open"]
    not_calculable = [
        finding for finding in serialized if finding["status"] == "not_calculable"
    ]
    return {
        "gap_count": len(open_gaps),
        "gaps": open_gaps,
        "not_calculable_count": len(not_calculable),
        "not_calculable": not_calculable,
    }


def build_care_gap_report(
    dataset: FHIRDataset,
    as_of: Optional[date] = None,
    overdue_days: int = 365,
    eligible_patient_ids: Optional[Set[str]] = None,
    *,
    performance_start: Optional[date] = None,
    performance_end: Optional[date] = None,
    measure_value_sets: Optional[Dict[str, Dict[str, Set[str]]]] = None,
) -> Dict[str, object]:
    report_date = as_of or date.today()
    period_end = performance_end or report_date
    period_start = performance_start or date(period_end.year, 1, 1)
    if period_start > period_end:
        raise ValueError("performance_start must be on or before performance_end")

    value_sets = measure_value_sets or {}
    hf_patient_ids = identify_heart_failure_patients(dataset)

    if eligible_patient_ids is not None:
        hf_patient_ids = hf_patient_ids.intersection(eligible_patient_ids)

    q005_value_sets = value_sets.get("Q005", {})
    q008_value_sets = value_sets.get("Q008", {})
    q236_value_sets = value_sets.get("Q236", {})
    q377_value_sets = value_sets.get("Q377", {})
    quality_measures = {
        "Q005": calculate_q005(
            dataset,
            period_start,
            period_end,
            outpatient_cpt_codes=q005_value_sets.get("outpatient_cpt_codes", set()),
            inpatient_discharge_cpt_codes=q005_value_sets.get(
                "inpatient_discharge_cpt_codes",
                set(),
            ),
            heart_failure_icd_codes=q005_value_sets.get(
                "heart_failure_icd_codes",
                set(),
            ),
        ),
        "Q008": calculate_q008(
            dataset,
            period_start,
            period_end,
            outpatient_cpt_codes=q008_value_sets.get("outpatient_cpt_codes", set()),
            inpatient_discharge_cpt_codes=q008_value_sets.get(
                "inpatient_discharge_cpt_codes",
                set(),
            ),
            heart_failure_icd_codes=q008_value_sets.get(
                "heart_failure_icd_codes",
                set(),
            ),
            beta_blocker_rxnorm_codes=q008_value_sets.get(
                "beta_blocker_rxnorm_codes",
                set(),
            ),
        ),
        "Q236": calculate_q236(
            dataset,
            period_start,
            period_end,
            qualifying_cpt_codes=q236_value_sets.get("qualifying_cpt_codes", set()),
            hypertension_icd_codes=q236_value_sets.get(
                "hypertension_icd_codes",
                set(),
            ),
        ),
        "Q377": calculate_q377(
            dataset,
            period_start,
            period_end,
            outpatient_cpt_codes=q377_value_sets.get("outpatient_cpt_codes", set()),
            heart_failure_icd_codes=q377_value_sets.get(
                "heart_failure_icd_codes",
                set(),
            ),
            functional_status_instrument_ids=q377_value_sets.get(
                "functional_status_instrument_ids",
                set(),
            ),
            exclusion_codes=q377_value_sets.get("exclusion_codes", set()),
        ),
    }

    return {
        "performance_period": {
            "start": period_start.isoformat(),
            "end": period_end.isoformat(),
        },
        "blood_pressure_gaps": build_bp_gap_report(
            dataset,
            as_of=report_date,
            overdue_days=overdue_days,
            eligible_patient_ids=hf_patient_ids,
        ),
        "heart_failure_cohort": {
            "patient_count": len(hf_patient_ids),
            "patient_ids": sorted(hf_patient_ids),
        },
        "medication_gaps": build_medication_gap_report(
            dataset,
            as_of=report_date,
            eligible_patient_ids=hf_patient_ids,
        ),
        "quality_measures": quality_measures,
    }

