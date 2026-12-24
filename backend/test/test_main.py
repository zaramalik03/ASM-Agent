"""Test patient API responses, synthetic names, structured reviews, and CDS Hooks."""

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


def test_ops_summary_returns_counts_without_patient_details(client):
    response = client.get("/ops/summary")

    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "synthetic-demo"
    assert body["records_processed"] > 0
    assert body["files_loaded"] > 0
    assert "patients" not in body
    resource_counts = {
        resource["name"]: resource["records"] for resource in body["resources"]
    }
    assert resource_counts["Patient"] > 0
    assert "MedicationRequest" in resource_counts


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


def test_panel_summary_groups_every_patient_and_links_to_briefs(client):
    response = client.get("/panel/summary", params={"as_of": "2010-12-31"})

    assert response.status_code == 200
    body = response.json()
    assert body["as_of"] == "2010-12-31"
    assert sum(group["patient_count"] for group in body["groups"]) == body["patient_count"]
    listed = [patient for group in body["groups"] for patient in group["patients"]]
    assert listed
    brief = client.get(listed[0]["brief_path"], params={"as_of": "2010-12-31"})
    assert brief.status_code == 200
    assert brief.json()["patient_id"] == listed[0]["patient_id"]


def test_patient_review_lists_all_five_measures_without_names(client):
    patient_id = client.get("/patients").json()["patients"][0]["id"]

    response = client.get("/patients/{}/review".format(patient_id))

    assert response.status_code == 200
    body = response.json()
    assert [m["measure_id"] for m in body["measures"]] == [
        "Q008", "Q005", "Q236", "Q377", "Q492",
    ]
    assert all(m["status_label"] for m in body["measures"])
    assert "name" not in body
    assert client.get("/patients/not-a-synthetic-patient/review").status_code == 404


def test_patient_brief_can_be_exported_as_text(client):
    patient_id = client.get("/patients").json()["patients"][0]["id"]

    response = client.get(
        "/patients/{}/brief".format(patient_id), params={"format": "text"}
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    assert "attachment" in response.headers["content-disposition"]
    assert "PRE-VISIT PHYSICIAN BRIEF" in response.text
    assert client.get("/patients/not-a-synthetic-patient/brief").status_code == 404


def test_synthetic_names_and_structured_review_use_the_same_patient(client):
    pipeline = client.app.state.pipeline
    patients = client.get("/patients").json()["patients"]
    original = {p["id"]: p.get("name") for p in pipeline.get_dataset().resources_by_type["Patient"]}
    assert patients and any(p.get("name") for p in patients)
    assert all(p["name"] == original[p["patient_id"]] for p in patients)
    patient = patients[0]
    response = client.get("/patients/{}/care-gaps".format(patient["patient_id"]))
    assert response.status_code == 200
    report = response.json()
    assert report["patient"]["name"] == original[patient["patient_id"]]
    assert report["review"]["patient_id"] == patient["patient_id"]
    assert report["review"]["as_of"] == report["as_of"]
    assert len(report["review"]["measures"]) == 5
    fields = {f["key"]: f for f in report["review"]["clinical_fields"]}
    assert fields["medicare_ffs"]["status"] == "unavailable"
    assert fields["primary_care_link"]["status"] == "unavailable"
    assert fields["blood_pressure"]["status"] in {"available", "unavailable"}
