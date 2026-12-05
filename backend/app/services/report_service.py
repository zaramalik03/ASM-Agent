
from datetime import date
from typing import Dict, Optional, Set

from app.gaps.blood_pressure import evaluate_bp_gaps
from app.gaps.heart_failure import identify_heart_failure_patients
from app.gaps.medication_gaps import identify_medication_gaps
from app.models import FHIRDataset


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
    return {
        "gap_count": len(findings),
        "gaps": [finding.to_dict() for finding in findings],
    }


def build_care_gap_report(
    dataset: FHIRDataset,
    as_of: Optional[date] = None,
    overdue_days: int = 365,
    eligible_patient_ids: Optional[Set[str]] = None,
) -> Dict[str, object]:
    hf_patient_ids = identify_heart_failure_patients(dataset)

    if eligible_patient_ids is not None:
        hf_patient_ids = hf_patient_ids.intersection(eligible_patient_ids)

    return {
        "blood_pressure_gaps": build_bp_gap_report(
            dataset,
            as_of=as_of,
            overdue_days=overdue_days,
            eligible_patient_ids=hf_patient_ids,
        ),
        "heart_failure_cohort": {
            "patient_count": len(hf_patient_ids),
            "patient_ids": sorted(hf_patient_ids),
        },
        "medication_gaps": build_medication_gap_report(
            dataset,
            as_of=as_of,
            eligible_patient_ids=hf_patient_ids,
        ),
    }

