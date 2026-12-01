from app.scoring.quality_measures import calculate_asm_score, summarize_measure


def test_summarize_measure_applies_exclusions_to_denominator():
    result = summarize_measure(
        "measure-1",
        eligible_ids={"patient-1", "patient-2", "patient-3"},
        numerator_ids={"patient-1", "patient-3"},
        excluded_ids={"patient-3"},
    )

    assert result == {
        "measure_id": "measure-1",
        "numerator": 1,
        "denominator": 2,
        "rate": 0.5,
        "status": "calculated",
    }


def test_asm_score_is_a_number():
    result = calculate_asm_score(quality_score=80, cost_score=60)

    assert result == 70
    assert isinstance(result, float)
