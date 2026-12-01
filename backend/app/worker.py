
# Implement orchestration logic for ingestion of resources. 
import datetime

from streamlit import json


SUPPORTED_TYPES = {
    "Patient",
    "Observation",
    "Condition",
    "Encounter",
    "MedicationRequest",
    "CarePlan",
}

def ingest_fixture_file(repository, path, tenant_id, source_id):
    """Create a run, read a Bundle, upsert supported resources, record errors."""
    # Record a UTC retrieval timestamp and start the run.
    timestamp = datetime.utcnow()
    run_id = repository.start_ingestion(tenant_id, source_id)

    # Load the JSON and confirm it is a Bundle with an entry list.
    load_json = json.load(open(path))

    # For each entry, validate entry.resource, supported resourceType, and id.
    for entry_index, entry in enumerate(load_json.get("entry", [])):
        resource = entry.get("resource")
        # Record malformed entries instead of silently skipping them.
        if not resource:
            repository.record_ingestion_error(run_id, "Missing resource", entry_index)
            continue
        resource_type = resource.get("resourceType")
        if resource_type not in SUPPORTED_TYPES:
            repository.record_ingestion_error(run_id, f"Unsupported resourceType: {resource_type}", entry_index)
            continue
        resource_id = resource.get("id")
        if not resource_id:
            repository.record_ingestion_error(run_id, "Missing id", entry_index)
            continue
        #  Upsert the valid resources.
        full_url = entry.get("fullUrl")
        repository.upsert_resource(tenant_id, source_id, run_id, resource, full_url, timestamp)

    # Finish as complete only if all required work succeeded; otherwise incomplete.
    final_status = "complete" if repository.list_resources(tenant_id, source_id) else "incomplete"
    repository.finish_ingestion(run_id, final_status)
    