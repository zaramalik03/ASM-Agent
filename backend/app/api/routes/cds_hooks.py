
def build_cds_response(gaps: list[dict]) -> dict:
    return {
        "cards": [
            {
                "uuid": gap["gap_id"],
                "summary": gap["title"],
                "indicator": "info",
                "detail": f"Gap rule: {gap['rule_id']}",
                "source": {"label": "Synthetic-data prototype"},
            }
            for gap in gaps
            if gap["status"] == "open"
        ]
    }