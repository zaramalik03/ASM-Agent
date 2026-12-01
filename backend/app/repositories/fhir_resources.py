from contextlib import closing
import json
from backend.app.models import FHIRResource, Run

def __init__(self, db_path: str):
    """Initialize repository with a SQLite database at the given path."""

def start_ingestion(self, tenant_id: str, source_id: str) -> int:
    """Insert a run with status='running'; return its ID."""

def upsert_resource(tenant_id, source_id, run_id, resource, full_url, retrieved_at):
     """Insert or update one resource by tenant/source/type/id."""

def record_ingestion_error(run_id, message, entry_index=None):
    """Persist a parse or entry error for later review."""

def finish_ingestion(run_id, status):
    """Set status and completion time."""

def list_resources(tenant_id, source_id, resource_type=None):
    """Return a list of resources for a given tenant/source/type."""
