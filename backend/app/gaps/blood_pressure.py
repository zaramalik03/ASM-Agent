from datetime import date, datetime
from typing import Any, Optional

from app.gaps.bp_extractions import evaluate_bp_gaps, is_bp_observation


BP_PANEL_CODE = "85354-9"
SYSTOLIC_BP_CODE = "8480-6"
DIASTOLIC_BP_CODE = "8462-4"


def get_resource_date(resource: dict[str, Any]) -> Optional[date]:
    value = resource.get("effectiveDateTime") or resource.get("issued")
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def is_blood_pressure(resource):
    """Checks whether an Observation has a recognized blood-pressure code."""
    return is_bp_observation(resource)



if __name__ == "__main__":
    from app.fhir.parser import load_fhir_directory

    dataset = load_fhir_directory()
    records = evaluate_bp_gaps(dataset, today=date(2025, 2, 1))

    for record in records:
        print(record.to_dict())