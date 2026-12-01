
from typing import Dict, Optional, Set


# Quality Measures
def summarize_measure(
    measure_id: str,
    eligible_ids: Set[str],
    numerator_ids: Set[str],
    excluded_ids: Optional[Set[str]] = None,
) -> Dict[str, object]:
    denominator_ids = eligible_ids - (excluded_ids or set())
    numerator = numerator_ids & denominator_ids
    denominator = len(denominator_ids)

    return {
        "measure_id": measure_id,
        "numerator": len(numerator),
        "denominator": denominator,
        "rate": len(numerator) / denominator if denominator else None,
        "status": "calculated" if denominator else "not_calculable",
    }


def calculate_asm_score(
    quality_score: float,
    cost_score: float,
) -> float:
    return quality_score * 0.50 + cost_score * 0.50
