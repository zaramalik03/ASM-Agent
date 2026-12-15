import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


def test_health_returns_expected_body(client):
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["mode"] == "synthetic-demo"
    assert body["dataset_ready"] is True
    assert body["files_loaded"] > 0
    assert body["patients_loaded"] > 0


def test_undefined_route_returns_404(client):
    response = client.get("/not-a-route")
    assert response.status_code == 404


def test_patients_can_be_listed_and_retrieved(client):
    response = client.get("/patients")

    assert response.status_code == 200
    body = response.json()
    assert body["count"] > 0
    assert len(body["patients"]) == body["count"]
    patient_id = body["patients"][0]["id"]

    detail = client.get("/patients/" + patient_id)

    assert detail.status_code == 200
    assert detail.json()["id"] == patient_id


def test_patient_endpoints_return_404_for_unknown_patient(client):
    assert client.get("/patients/not-a-synthetic-patient").status_code == 404
    assert (
        client.get(
            "/reports/patients/not-a-synthetic-patient/care-gaps"
        ).status_code
        == 404
    )


def test_patient_specific_care_gap_report_has_expected_shape(client):
    patient_id = client.get("/patients").json()["patients"][0]["id"]

    response = client.get(
        "/reports/patients/{}/care-gaps".format(patient_id),
        params={"as_of": "2025-02-01"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["patient_id"] == patient_id
    assert body["as_of"] == "2025-02-01"
    assert isinstance(body["heart_failure_cohort_member"], bool)
    assert body["gap_count"] == len(body["gaps"])


def test_cds_discovery_and_trigger_use_patient_context(client):
    discovery = client.get("/cds-services")
    patient_id = client.get("/patients").json()["patients"][0]["id"]
    response = client.post(
        "/cds-services/care-gaps",
        json={"context": {"patientId": patient_id}},
    )

    assert discovery.status_code == 200
    service = discovery.json()["services"][0]
    assert service["id"] == "care-gaps"
    assert service["hook"] == "patient-view"
    assert service["prefetch"]["patient"] == "Patient/{{context.patientId}}"
    assert response.status_code == 200
    assert isinstance(response.json()["cards"], list)


def test_cds_trigger_validates_patient_context_and_existence(client):
    assert client.post("/cds-services/care-gaps", json={}).status_code == 400
    assert (
        client.post(
            "/cds-services/care-gaps",
            json={"context": {"patientId": "not-a-synthetic-patient"}},
        ).status_code
        == 404
    )


def test_care_gap_report_returns_bp_and_hf_cohort_sections(client):
    response = client.get("/reports/care-gaps?as_of=2025-02-01")

    assert response.status_code == 200
    body = response.json()
    assert body["blood_pressure_gaps"]["as_of"] == "2025-02-01"
    assert isinstance(body["blood_pressure_gaps"]["gaps"], list)
    assert isinstance(body["heart_failure_cohort"]["patient_count"], int)
    assert isinstance(body["medication_gaps"]["gaps"], list)
