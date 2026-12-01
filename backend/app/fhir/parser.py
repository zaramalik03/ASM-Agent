import json
from pathlib import Path
from typing import Any, Optional, Union

from app.models import FHIRDataset

FHIR_DIR = Path(__file__).resolve().parents[2] / "data" / "raw" / "fhir"


# Parses json bundles to extract patient information
def parse_bundle(
    bundle: Any,
    *,
    source_file: str = "<memory>",
    dataset: Optional[FHIRDataset] = None,
) -> FHIRDataset:
    if not isinstance(bundle, dict) or bundle.get('resourceType') != 'Bundle':
        raise ValueError("Expected FHIR Bundle resource")

    entries = bundle.get('entry', [])
    if not isinstance(entries, list):
        raise ValueError("Expected Bundle.entry to be a list")

    result = dataset or FHIRDataset()
    # Goes through json entries and gets information of each patient
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            result.issues.append({
                "source_file": source_file,
                "entry_index": index,
                "error": "Entry is not an object",
            })
            continue

        resource = entry.get('resource')
        if not isinstance(resource, dict):
            result.issues.append({
                "source_file": source_file,
                "entry_index": index,
                "error": "Entry has no resource object",
            })
            continue

        resource_type = resource.get('resourceType')
        resource_id = resource.get('id')
        if not isinstance(resource_type, str) or not resource_type:
            result.issues.append({
                "source_file": source_file,
                "entry_index": index,
                "error": "Resource has no resourceType",
            })
            continue
        if not isinstance(resource_id, str) or not resource_id:
            result.issues.append({
                "source_file": source_file,
                "entry_index": index,
                "error": "Resource has no id",
            })
            continue

        full_url = entry.get("fullUrl")
        result.add_resource(
            resource, full_url if isinstance(full_url, str) else None, source_file,
        )

    return result

def load_fhir_directory(fhir_dir: Union[str, Path] = FHIR_DIR) -> FHIRDataset:
    directory = Path(fhir_dir)
    if not directory.is_dir():
        raise FileNotFoundError(f"FHIR data directory does not exist: {directory}")

    paths = sorted(directory.glob("*.json"))
    if not paths:
        raise FileNotFoundError(f"No JSON files found in {directory}")
    dataset = FHIRDataset()

    for path in paths:
        try:
            bundle = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            raise ValueError(f"Unable to read valid JSON from {path}") from exc

        parse_bundle(bundle, source_file=path.name, dataset=dataset)
        dataset.files_loaded.append(path.name)

    return dataset



def iter_ndjson(lines):
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            resource = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f'Invalid JSON on line {number}') from exc
        if not isinstance(resource, dict) or not resource.get('resourceType'):
            raise ValueError(f'Expected resource object on line {number}')
        yield resource
