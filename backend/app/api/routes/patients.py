from fastapi import APIRouter, HTTPException

from app.fhir.parser import load_fhir_directory


router = APIRouter()


@router.get("/patients")
def list_patients():
    dataset = load_fhir_directory()
    patients = dataset.resources_by_type.get("Patient", [])
    return {
        "count": len(patients),
        "patients": [
            {
                "id": patient["id"],
                "birthDate": patient.get("birthDate"),
                "gender": patient.get("gender"),
            }
            for patient in patients
            if isinstance(patient.get("id"), str)
        ],
    }


@router.get("/patients/{patient_id}")
def get_patient(patient_id: str):
    dataset = load_fhir_directory()
    patient = dataset.by_type_and_id.get(("Patient", patient_id))
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient not found")
    return patient
