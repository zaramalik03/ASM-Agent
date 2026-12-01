
from typing import Dict, Optional


# Directional cost-trend scoring against the practice's own historical baseline 
def estimate_cost_trend(
    current_total: Optional[float],
    baseline_total: Optional[float],
) -> Dict[str, object]:
    if current_total is None or baseline_total is None or baseline_total <= 0:
        return {"status": "unavailable", "is_estimate": True}

    return {
        "status": "estimated",
        "is_estimate": True,
        "percent_change": round(
            (current_total - baseline_total) / baseline_total * 100,
            2,
        ),
    }