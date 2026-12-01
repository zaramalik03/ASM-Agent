from datetime import date, datetime, timedelta
from typing import Any, List, Optional, Set

from app.fhir.references import get_patient_for
from app.models import FHIRDataset, GapFinding


BP_PANEL_CODE = "85354-9"


def get_resource_date(resource: dict[str, Any]) -> Optional[date]:
    value = resource.get("effectiveDateTime") or resource.get("issued")
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def is_blood_pressure(resource):
    """Checks if the resource is a blood pressure panel observation."""
    coding = resource.get("code", {}).get("coding", [])
    return (
        isinstance(coding, list)
        and any(
            isinstance(item, dict) and item.get("code") == BP_PANEL_CODE
            for item in coding
        )
    )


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
    cutoff = report_date - timedelta(days=overdue_days)

    patients = dataset.resources_by_type.get("Patient", [])
    eligible = (
        eligible_patient_ids
        if eligible_patient_ids is not None
        else {
            patient["id"]
            for patient in patients
            if isinstance(patient.get("id"), str)
        }
    )
    latest_by_patient: dict[str, date] = {}
    for observation in dataset.resources_by_type.get("Observation", []):
        if observation.get("status") != "final" or not is_blood_pressure(observation):
            continue
        resolved = get_patient_for(
            observation,
            dataset.by_type_and_id,
            dataset.by_full_url,
        )
        patient = resolved.get("resource")
        if resolved.get("status") != "resolved" or not isinstance(patient, dict):
            continue
        patient_id = patient.get("id")
        observed_on = get_resource_date(observation)
        if not isinstance(patient_id, str) or observed_on is None or observed_on > report_date:
            continue

        previous = latest_by_patient.get(patient_id)
        if previous is None or observed_on > previous:
            latest_by_patient[patient_id] = observed_on

    bp_findings = []
    for patient_id in sorted(eligible): 
        last_date = latest_by_patient.get(patient_id)
        if last_date is not None and last_date >= cutoff:
            continue
        reason = "No recorded blood-pressure reading" if last_date is None else "Blood-pressure reading is overdue"
        bp_findings.append(GapFinding(
            gap_id=f"bp-overdue:{patient_id}",
            patient_id=patient_id,
            rule_id="bp-measurement-overdue",
            title=reason,
            status="open",
            evidence={
                "last_bp_date": last_date.isoformat() if last_date else None,
                "cutoff_date": cutoff.isoformat(),
                "overdue_days": overdue_days,
            },
        ))
    return bp_findings



if __name__ == "__main__":
    from app.fhir.parser import load_fhir_directory

    dataset = load_fhir_directory()
    records = evaluate_bp_gaps(dataset, today=date(2025, 2, 1))

    for record in records:
        print(record.to_dict())