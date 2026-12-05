from datetime import date
from typing import Any, Dict

from app.models import FHIRDataset


CMS_Q492_VERSION = "2026"


def calculate_q492(
    dataset: FHIRDataset,
    performance_start: date,
    performance_end: date,
) -> Dict[str, Any]:
    if performance_start > performance_end:
        raise ValueError("performance_start must be on or before performance_end")

    claim_resource_count = len(dataset.resources_by_type.get("Claim", []))
    explanation_of_benefit_count = len(
        dataset.resources_by_type.get("ExplanationOfBenefit", [])
    )
    return {
        "measure_id": "Q492",
        "specification_version": CMS_Q492_VERSION,
        "initial_population": None,
        "denominator": None,
        "denominator_exclusions": None,
        "denominator_exceptions": None,
        "numerator": None,
        "performance_rate": None,
        "status": "not_calculable",
        "patient_results": [],
        "claims_resources_observed": {
            "Claim": claim_resource_count,
            "ExplanationOfBenefit": explanation_of_benefit_count,
        },
        "issues": [
            "Q492 is a risk-standardized, claims-based hospital admission measure; a clinical FHIR dataset alone cannot produce its official result.",
            "A valid calculation requires eligible Medicare fee-for-service claims, beneficiary attribution, measure-specific exclusions, and the CMS risk-adjustment model/reference data.",
            "Observed Claim or ExplanationOfBenefit resources are counted for inventory only and are not assumed to be eligible Medicare claims.",
        ],
    }
