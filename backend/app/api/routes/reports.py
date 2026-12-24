from datetime import date
from typing import Optional

from fastapi import APIRouter, HTTPException

from app.fhir.parser import load_fhir_directory
from app.services.report_service import (
    build_care_gap_report,
    get_patient_gaps,
    get_patient_not_calculable,
)


router = APIRouter()


@router.get("/reports/care-gaps")
def population_care_gap_report(as_of: Optional[date] = None):
    dataset = load_fhir_directory()
    return build_care_gap_report(dataset, as_of=as_of)


@router.get("/reports/patients/{patient_id}/care-gaps")
def patient_care_gap_report(patient_id: str, as_of: Optional[date] = None):
    dataset = load_fhir_directory()
    if ("Patient", patient_id) not in dataset.by_type_and_id:
        raise HTTPException(status_code=404, detail="Patient not found")

    report = build_care_gap_report(dataset, as_of=as_of)
    gaps = get_patient_gaps(report, patient_id)
    not_calculable = get_patient_not_calculable(report, patient_id)
    return {
        "patient_id": patient_id,
        "as_of": as_of.isoformat() if as_of else date.today().isoformat(),
        "heart_failure_cohort_member": (
            patient_id in report["heart_failure_cohort"]["patient_ids"]
        ),
        "gap_count": len(gaps),
        "gaps": gaps,
        "not_calculable": not_calculable,
        "not_calculable_count": len(not_calculable),
        "quality_measure_statuses": {
            measure_id: measure.get("status")
            for measure_id, measure in report["quality_measures"].items()
        },
    }