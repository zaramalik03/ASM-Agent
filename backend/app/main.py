from contextlib import asynccontextmanager
from datetime import date
from typing import Optional
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from app.api.routes.cds_hooks import build_cds_response
from app.services.pipeline_services import CareGapPipeline


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Load the synthetic FHIR data once when the backend starts.
    pipeline = CareGapPipeline(overdue_days=365)
    pipeline.load()

    app.state.pipeline = pipeline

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