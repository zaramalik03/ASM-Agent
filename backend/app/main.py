"""Expose synthetic patient names and structured review, brief, and panel endpoints."""

from contextlib import asynccontextmanager
from datetime import date, datetime, timezone
from typing import Optional
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import PlainTextResponse
from fastapi.middleware.cors import CORSMiddleware
from app.api.routes.cds_hooks import build_cds_response
from app.services.pipeline_services import CareGapPipeline
from app.services.value_sets import load_value_sets


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Load the synthetic FHIR data once when the backend starts.
    # Value sets are optional. Without them measures stay "not calculable".
    pipeline = CareGapPipeline(
        overdue_days=365,
        measure_value_sets=load_value_sets(),
    )
    pipeline.load()

    app.state.pipeline = pipeline
    app.state.loaded_at = datetime.now(timezone.utc).isoformat()

    yield

    # Future: close database connections or other resources here.


app = FastAPI(
    title="ASM-Agent Clinical Decision Support",
    description="Synthetic FHIR care-gap detection prototype",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://127.0.0.1:4173",
        "http://localhost:4173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def get_pipeline(request: Request) -> CareGapPipeline:
    return request.app.state.pipeline


@app.get("/health")
def health(request: Request):
    pipeline = get_pipeline(request)
    dataset = pipeline.get_dataset()

    return {
        "status": "ok",
        "mode": "synthetic-demo",
        "dataset_ready": True,
        "files_loaded": len(dataset.files_loaded),
        "patients_loaded": len(
            dataset.resources_by_type.get("Patient", [])
        ),
    }


@app.get("/ops/summary")
def ops_summary(request: Request):
    """Return practice-safe ingestion metadata without patient-level data."""
    dataset = get_pipeline(request).get_dataset()
    resource_names = [
        "Patient",
        "Observation",
        "Condition",
        "Encounter",
        "MedicationRequest",
        "CarePlan",
    ]
    return {
        "mode": "synthetic-demo",
        "loaded_at": request.app.state.loaded_at,
        "files_loaded": len(dataset.files_loaded),
        "records_processed": sum(
            len(resources) for resources in dataset.resources_by_type.values()
        ),
        "records_requiring_review": len(dataset.issues),
        "resources": [
            {
                "name": resource_name,
                "records": len(dataset.resources_by_type.get(resource_name, [])),
            }
            for resource_name in resource_names
        ],
    }


@app.get("/patients")
def get_patients(
    request: Request,
    as_of: Optional[date] = None,
):
    pipeline = get_pipeline(request)
    report = pipeline.build_population_report(as_of)

    return {
        "patient_count": report["patient_count"],
        "count": report["patient_count"],
        "patients": [
            {
                "id": patient["patient"]["id"],
                "patient_id": patient["patient"]["id"],
                "name": patient["patient"].get("name"),
                "gender": patient["patient"]["gender"],
                "birthDate": patient["patient"]["birthDate"],
                "birth_date": patient["patient"]["birthDate"],
                "gap_count": patient["gap_count"],
            }
            for patient in report["patients"]
        ],
    }


@app.get("/patients/{patient_id}")
def get_patient(patient_id: str, request: Request):
    pipeline = get_pipeline(request)
    report = pipeline.get_patient_report(patient_id)

    if report is None:
        raise HTTPException(
            status_code=404,
            detail="Patient not found",
        )

    return {
        "id": report["patient"]["id"],
        "patient_id": report["patient"]["id"],
        "name": report["patient"].get("name"),
        "gender": report["patient"]["gender"],
        "birthDate": report["patient"]["birthDate"],
        "birth_date": report["patient"]["birthDate"],
    }


@app.get("/reports/patients/{patient_id}/care-gaps")
def get_patient_care_gap_report(
    patient_id: str,
    request: Request,
    as_of: Optional[date] = None,
):
    pipeline = get_pipeline(request)
    report = pipeline.get_patient_report(patient_id, as_of)

    if report is None:
        raise HTTPException(
            status_code=404,
            detail="Patient not found",
        )

    return {
        "patient_id": report["patient_id"],
        "as_of": report["as_of"],
        "heart_failure_cohort_member": report["heart_failure_cohort_member"],
        "gap_count": report["gap_count"],
        "gaps": report["care_gaps"],
    }


@app.get("/patients/{patient_id}/care-gaps")
def get_patient_care_gaps(
    patient_id: str,
    request: Request,
    as_of: Optional[date] = None,
):
    pipeline = get_pipeline(request)
    report = pipeline.get_patient_report(patient_id, as_of)

    if report is None:
        raise HTTPException(
            status_code=404,
            detail="Patient not found",
        )

    return report


@app.get("/panel/summary")
def get_panel_summary(
    request: Request,
    as_of: Optional[date] = None,
):
    """Patients grouped by review status, each linking to its brief."""
    return get_pipeline(request).get_panel_summary(as_of)


@app.get("/patients/{patient_id}/review")
def get_patient_review(
    patient_id: str,
    request: Request,
    as_of: Optional[date] = None,
):
    """Every measure with its individual outcome, plus structured clinical fields."""
    review = get_pipeline(request).get_patient_review(patient_id, as_of)
    if review is None:
        raise HTTPException(status_code=404, detail="Patient not found")
    return review


@app.get("/patients/{patient_id}/brief")
def get_patient_brief(
    patient_id: str,
    request: Request,
    as_of: Optional[date] = None,
    format: str = "json",
):
    """Prioritized physician brief. Use ?format=text for a plain-text export."""
    brief = get_pipeline(request).get_patient_brief(patient_id, as_of)
    if brief is None:
        raise HTTPException(status_code=404, detail="Patient not found")
    if format == "text":
        return PlainTextResponse(
            brief["text"],
            headers={
                "Content-Disposition": 'attachment; filename="brief-{}.txt"'.format(
                    patient_id
                )
            },
        )
    return brief


@app.get("/reports/care-gaps")
def get_population_care_gaps(
    request: Request,
    as_of: Optional[date] = None,
):
    pipeline = get_pipeline(request)
    return pipeline.build_population_report(as_of)


@app.get("/cds-services")
def cds_services():
    return {
        "services": [
            {
                "id": "care-gaps",
                "hook": "patient-view",
                "title": "ASM-Agent Care Gap Detection",
                "description": (
                    "Identifies potential overdue observations "
                    "and heart failure care gaps."
                ),
                "prefetch": {
                    "patient": "Patient/{{context.patientId}}",
                },
            }
        ]
    }


@app.post("/cds-services/care-gaps")
def care_gaps_hook(request_body: dict, request: Request):
    context = request_body.get("context", {})
    patient_id = context.get("patientId")

    if not isinstance(patient_id, str) or not patient_id:
        raise HTTPException(
            status_code=400,
            detail="context.patientId is required",
        )

    pipeline = get_pipeline(request)
    report = pipeline.get_patient_report(patient_id)

    if report is None:
        raise HTTPException(
            status_code=404,
            detail="Patient not found",
        )

    return build_cds_response(report["care_gaps"])