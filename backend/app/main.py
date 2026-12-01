from datetime import date
from typing import Any, Optional

from fastapi import FastAPI, HTTPException

from .api.routes.cds_hooks import build_cds_response
from app.fhir.parser import load_fhir_directory
from app.services.report_service import build_care_gap_report

app = FastAPI(title="Synthetic FHIR Care-Gap Prototype")


@app.get("/health")
def health():
    return {"status": "ok", "mode": "synthetic-demo"}

@app.get("/reports/care-gaps")
def care_gap_report(as_of: Optional[date] = None):
    dataset = load_fhir_directory()
    return build_care_gap_report(dataset, as_of=as_of)


@app.get("/cds-services")
def cds_services():
    return {
        "services": [{
            "id": "care-gaps",
            "hook": "patient-view",
            "title": "Synthetic care-gap review",
            "description": "Returns prototype care-gap cards for a patient.",
        }]
    }

@app.post("/cds-services/care-gaps")
def care_gaps_hook(request: dict[str, Any]):
    patient_id = request.get("context", {}).get("patientId")
    if not isinstance(patient_id, str) or not patient_id:
        raise HTTPException(status_code=400, detail="context.patientId is required")

    report = build_care_gap_report(load_fhir_directory())
    patient_gaps = [
        gap for gap in report["gaps"]
        if gap["patient_id"] == patient_id
    ]
    return build_cds_response(patient_gaps)