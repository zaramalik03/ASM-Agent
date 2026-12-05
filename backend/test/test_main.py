from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)

def test_health_returns_expected_body():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "mode": "synthetic-demo"}


def test_undefined_route_returns_404():
    response = client.get("/not-a-route")
    assert response.status_code == 404


def test_care_gap_report_returns_bp_and_hf_cohort_sections():
    response = client.get("/reports/care-gaps?as_of=2025-02-01")

    assert response.status_code == 200
    body = response.json()
    assert body["blood_pressure_gaps"]["as_of"] == "2025-02-01"
    assert isinstance(body["blood_pressure_gaps"]["gaps"], list)
    assert isinstance(body["heart_failure_cohort"]["patient_count"], int)
    assert isinstance(body["medication_gaps"]["gaps"], list)
