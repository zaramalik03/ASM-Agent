from dataclasses import asdict, dataclass, field
from typing import Any, Optional


@dataclass
class FHIRDataset:
    resources_by_type: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    by_type_and_id: dict[tuple[str, str], dict[str, Any]] = field(default_factory=dict)
    by_full_url: dict[str, dict[str, Any]] = field(default_factory=dict)
    files_loaded: list[str] = field(default_factory=list)
    issues: list[dict[str, Any]] = field(default_factory=list)

    def add_resource(
        self,
        resource: dict[str, Any],
        full_url: Optional[str],
        source_file: str,
    ) -> None:
        resource_type = resource["resourceType"]
        resource_id = resource["id"]

        self.resources_by_type.setdefault(resource_type, []).append(resource)
        self.by_type_and_id[(resource_type, resource_id)] = resource

        if full_url:
            self.by_full_url[full_url] = resource


@dataclass
class GapFinding:
    gap_id: str
    patient_id: str
    rule_id: str
    title: str
    status: str
    evidence: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)