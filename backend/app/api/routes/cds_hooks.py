from typing import Any, Dict, List
from fastapi import APIRouter, HTTPException
from app.fhir.parser import load_fhir_directory
from app.services.report_service import build_care_gap_report, get_patient_gaps

router = APIRouter()


def build_cds_response(gaps: List[Dict[str, Any]]) -> Dict[str, Any]:
    cards = []
    for gap in gaps:
        if gap.get("status") != "open":
            continue

        indicator = "warning" if gap.get("category") == "blood_pressure" else "info"
        cards.append({
                "uuid": gap.get("gap_id"),
                "summary": gap.get("title", "Care gap identified"),
                "indicator": indicator,
                "detail": (
                    f"Patient: {gap.get('patient_id')}. "
                    f"Rule: {gap.get('rule_id')}. "
                    f"Evidence: {gap.get('evidence', {})}"
                ),
                "source": {
                    "label": "ASM-Agent Care Gap Engine"
                },
        })
    return {"cards": cards}


@router.get("/cds-services")
def cds_services():
    return {
        "services": [
            {
                "id": "care-gaps",
                "hook": "patient-view",
                "title": "ASM-HF Care Gap Detection",
                "description": (
                    "Identifies potential overdue observations "
                    "and heart failure care gaps."
                ),
                "prefetch": {
                    "patient": "Patient/{{context.patientId}}",
                    "observations": (
                        "Observation?subject=Patient/{{context.patientId}}"
                    ),
                    "conditions": (
                        "Condition?subject=Patient/{{context.patientId}}"
                    ),
                    "medications": (
                        "MedicationRequest?subject=Patient/{{context.patientId}}"
                    ),
                },
            }
        ]
    }


@router.post("/cds-services/care-gaps")
def care_gaps_hook(request: Dict[str, Any]):
    context = request.get("context")
    patient_id = context.get("patientId") if isinstance(context, dict) else None
    if not isinstance(patient_id, str) or not patient_id:
        raise HTTPException(
            status_code=400,
            detail="context.patientId is required",
        )

    dataset = load_fhir_directory()
    if ("Patient", patient_id) not in dataset.by_type_and_id:
        raise HTTPException(status_code=404, detail="Patient not found")

    report = build_care_gap_report(
        dataset,
        eligible_patient_ids={patient_id},
    )
    return build_cds_response(get_patient_gaps(report, patient_id))
