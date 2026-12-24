"""Test patient review outcomes, briefs, panel summaries, and date-based report caching."""

from datetime import date

from app.models import FHIRDataset
from app.services.patient_review import (
    build_brief,
    build_panel_summary,
    build_population_review,
)
from app.services.pipeline_services import CareGapPipeline
from app.services.report_service import build_care_gap_report
from app.services.value_sets import parse_value_sets

TODAY = date(2025, 6, 1)
SUBJECT = {"reference": "Patient/p1"}


def _coding(system, code, display=None):
    coding = {"system": system, "code": code}
    if display:
        coding["display"] = display
    return {"coding": [coding]}


def _condition(code, patient_id="p1"):
    return {
        "resourceType": "Condition",
        "id": "condition-{}-{}".format(code, patient_id),
        "subject": {"reference": "Patient/" + patient_id},
        "code": _coding("http://snomed.info/sct", code),
        "clinicalStatus": _coding(
            "http://terminology.hl7.org/CodeSystem/condition-clinical", "active"
        ),
        "verificationStatus": _coding(
            "http://terminology.hl7.org/CodeSystem/condition-ver-status", "confirmed"
        ),
        "onsetDateTime": "2020-01-01",
    }


def _lvef(value, on="2025-03-01"):
    return {
        "resourceType": "Observation",
        "id": "lvef-" + on,
        "status": "final",
        "subject": SUBJECT,
        "code": _coding("http://loinc.org", "10230-1"),
        "effectiveDateTime": on,
        "valueQuantity": {
            "value": value,
            "unit": "%",
            "system": "http://unitsofmeasure.org",
            "code": "%",
        },
    }


def _bp(systolic, diastolic, on="2025-05-01", patient_id="p1"):
    def component(code, value):
        return {
            "code": _coding("http://loinc.org", code),
            "valueQuantity": {
                "value": value,
                "system": "http://unitsofmeasure.org",
                "code": "mm[Hg]",
            },
        }

    return {
        "resourceType": "Observation",
        "id": "bp-{}-{}".format(on, patient_id),
        "status": "final",
        "subject": {"reference": "Patient/" + patient_id},
        "code": _coding("http://loinc.org", "85354-9"),
        "effectiveDateTime": on,
        "component": [component("8480-6", systolic), component("8462-4", diastolic)],
    }


def _medication(display):
    return {
        "resourceType": "MedicationRequest",
        "id": display.split()[0],
        "status": "active",
        "intent": "order",
        "authoredOn": "2025-01-10",
        "subject": SUBJECT,
        "medicationCodeableConcept": {"text": display},
    }


def _review(resources, patient=None, value_sets=None):
    dataset = FHIRDataset()
    dataset.add_resource(
        patient or {"resourceType": "Patient", "id": "p1", "birthDate": "1960-01-01", "gender": "male"},
        None,
        "<test>",
    )
    for resource in resources:
        dataset.add_resource(resource, None, "<test>")
    report = build_care_gap_report(dataset, as_of=TODAY, measure_value_sets=value_sets)
    reviews = build_population_review(dataset, report, TODAY, value_sets)
    return reviews["p1"], reviews


def _measures(review):
    return {measure["measure_id"]: measure for measure in review["measures"]}


def test_every_measure_gets_an_individual_outcome():
    review, _ = _review(
        [_condition("88805009"), _lvef(30), _bp(120, 70), _medication("carvedilol 25 MG Oral Tablet")]
    )
    measures = _measures(review)

    assert list(measures) == ["Q008", "Q005", "Q236", "Q377", "Q492"]
    assert measures["Q008"]["status"] == "ok"
    assert measures["Q005"]["status"] == "needs_action"
    assert measures["Q236"]["status"] == "not_applicable"
    assert measures["Q377"]["status"] == "not_calculable"
    assert measures["Q492"]["status"] == "cms_computed"
    assert review["status"] == "needs_action"


def test_fallback_is_labelled_as_a_clinical_check_not_an_official_result():
    review, _ = _review([_condition("88805009"), _lvef(30), _bp(120, 70)])

    q008 = _measures(review)["Q008"]
    assert q008["basis"] == "clinical_check"
    assert "not an official measure result" in q008["basis_label"]


def test_missing_lvef_is_not_calculable_and_never_ok_or_needs_action():
    review, _ = _review([_condition("88805009"), _bp(120, 70)])
    measures = _measures(review)

    for measure_id in ("Q005", "Q008"):
        assert measures[measure_id]["status"] == "not_calculable"
        assert measures[measure_id]["reason_type"] == "patient_data"
    assert review["status"] == "data_needed"
    lvef = next(f for f in review["clinical_fields"] if f["key"] == "lvef")
    assert lvef["status"] == "unavailable"
    assert lvef["value"] is None


def test_lvef_above_40_makes_medication_measures_not_applicable():
    review, _ = _review([_condition("88805009"), _lvef(55), _bp(120, 70)])
    measures = _measures(review)

    assert measures["Q005"]["status"] == "not_applicable"
    assert measures["Q008"]["status"] == "not_applicable"


def test_q236_applies_to_hypertension_and_uses_140_over_90():
    controlled, _ = _review([_condition("59621000"), _bp(139, 89)])
    uncontrolled, _ = _review([_condition("59621000"), _bp(140, 80)])
    no_reading, _ = _review([_condition("59621000"), _bp(120, 70, on="2024-06-01")])

    assert _measures(controlled)["Q236"]["status"] == "ok"
    assert _measures(uncontrolled)["Q236"]["status"] == "needs_action"
    assert _measures(no_reading)["Q236"]["status"] == "needs_action"


def test_q236_does_not_apply_over_age_85():
    review, _ = _review(
        [_condition("59621000"), _bp(170, 100)],
        patient={"resourceType": "Patient", "id": "p1", "birthDate": "1930-01-01"},
    )

    assert _measures(review)["Q236"]["status"] == "not_applicable"


def test_overdue_bp_for_heart_failure_is_a_reminder_not_q236():
    review, _ = _review([_condition("88805009"), _lvef(55), _bp(120, 70, on="2023-01-01")])

    assert len(review["reminders"]) == 1
    assert "not measure Q236" in review["reminders"][0]["summary"]
    assert _measures(review)["Q236"]["status"] == "not_applicable"


def test_q377_stays_not_calculable_without_configured_instruments():
    value_sets = parse_value_sets({"Q377": {"outpatient_cpt_codes": ["test-visit"]}})
    review, _ = _review([_condition("88805009"), _lvef(30)], value_sets=value_sets)

    q377 = _measures(review)["Q377"]
    assert q377["status"] == "not_calculable"
    assert q377["reason_type"] == "configuration"


def test_unconfigured_medication_classes_and_missing_labs_stay_unavailable():
    review, _ = _review([_condition("88805009"), _lvef(30)])
    fields = {field["key"]: field for field in review["clinical_fields"]}

    for key in ("mra", "sglt2_inhibitor", "potassium", "nyha_class", "functional_status"):
        assert fields[key]["status"] == "unavailable"
        assert fields[key]["value"] is None
        assert fields[key]["reason"]


def test_deceased_patient_gets_no_actions():
    review, _ = _review(
        [_condition("88805009"), _lvef(30)],
        patient={
            "resourceType": "Patient",
            "id": "p1",
            "birthDate": "1960-01-01",
            "deceasedDateTime": "2025-01-01",
        },
    )
    brief = build_brief(review)

    assert review["status"] == "not_in_scope"
    assert brief["items"] == []
    assert all(m["status"] != "needs_action" for m in review["measures"])


def test_brief_is_prioritized_with_evidence_and_exportable_text():
    review, _ = _review([_condition("88805009"), _condition("59621000"), _lvef(30), _bp(150, 95)])
    brief = build_brief(review)

    # The last item is the HRSN screening reminder, which is not a measure.
    assert [item["measure_id"] for item in brief["items"]] == ["Q008", "Q005", "Q236", None]
    assert [item["priority"] for item in brief["items"]] == [1, 2, 3, 4]
    assert "MEASURE OUTCOMES" in brief["text"]
    assert "- Q492 [COMPUTED BY CMS]" in brief["text"]
    assert all(item["evidence"] for item in brief["items"])
    assert "150/95 mmHg" in brief["text"]
    assert "Requires clinician review" in brief["text"]
    assert any(limit.startswith("Q492") for limit in brief["limits"])


def test_review_and_brief_never_include_patient_names():
    review, _ = _review(
        [_condition("88805009"), _lvef(30)],
        patient={
            "resourceType": "Patient",
            "id": "p1",
            "birthDate": "1960-01-01",
            "name": [{"family": "Testfamily", "given": ["Testgiven"]}],
        },
    )

    assert "Testfamily" not in str(review)
    assert "Testfamily" not in str(build_brief(review))


def test_panel_summary_groups_patients_by_status_and_links_to_briefs():
    dataset = FHIRDataset()
    for patient_id in ("p1", "p2", "p3"):
        dataset.add_resource(
            {"resourceType": "Patient", "id": patient_id, "birthDate": "1960-01-01"},
            None,
            "<test>",
        )
    for resource in (
        _condition("59621000", "p1"),
        _bp(150, 95, patient_id="p1"),
        _condition("59621000", "p2"),
        _bp(120, 70, patient_id="p2"),
    ):
        dataset.add_resource(resource, None, "<test>")
    report = build_care_gap_report(dataset, as_of=TODAY)
    summary = build_panel_summary(build_population_review(dataset, report, TODAY), TODAY)
    groups = {group["status"]: group for group in summary["groups"]}

    assert [g["status"] for g in summary["groups"]] == [
        "needs_action", "data_needed", "no_open_items", "not_in_scope",
    ]
    assert [p["patient_id"] for p in groups["needs_action"]["patients"]] == ["p1"]
    assert [p["patient_id"] for p in groups["no_open_items"]["patients"]] == ["p2"]
    assert [p["patient_id"] for p in groups["not_in_scope"]["patients"]] == ["p3"]
    assert groups["needs_action"]["patients"][0]["brief_path"] == "/patients/p1/brief"
    assert sum(g["patient_count"] for g in summary["groups"]) == summary["patient_count"] == 3


class _CountingProvider:
    def __init__(self):
        self.dataset = FHIRDataset()
        self.dataset.add_resource({"resourceType": "Patient", "id": "p1"}, None, "<test>")

    def load(self):
        return self.dataset


def test_pipeline_builds_once_per_date_and_resolves_date_at_call_time(monkeypatch):
    import app.services.pipeline_services as module

    calls = []
    original = module.build_care_gap_report

    def counting(*args, **kwargs):
        calls.append(kwargs["as_of"])
        return original(*args, **kwargs)

    monkeypatch.setattr(module, "build_care_gap_report", counting)
    pipeline = CareGapPipeline(provider=_CountingProvider())
    pipeline.load()

    pipeline.get_patient_review("p1")
    pipeline.get_patient_brief("p1")
    pipeline.get_patient_report("p1")
    assert calls == [date.today()]

    pipeline.get_panel_summary(date(2024, 1, 1))
    assert calls[-1] == date(2024, 1, 1)
    assert pipeline.get_patient_report("p1")["patient"]["name"] is None
    assert pipeline.get_patient_report("p1")["review"]["patient_id"] == "p1"


# --------------------------------------------------------------------------
# Utilization and program fields from the pre-visit review form
# --------------------------------------------------------------------------

HF_REASON = [_coding("http://snomed.info/sct", "88805009")]


def _encounter(class_code, start, end=None, reason=HF_REASON, status="finished"):
    return {
        "resourceType": "Encounter",
        "id": "enc-{}-{}".format(class_code, start),
        "status": status,
        "class": {"code": class_code},
        "subject": SUBJECT,
        "period": {"start": start, "end": end or start},
        "reasonCode": reason or [],
    }


def _echo(on):
    return {
        "resourceType": "Procedure",
        "id": "echo-" + on,
        "status": "completed",
        "subject": SUBJECT,
        "code": _coding("http://snomed.info/sct", "40701008"),
        "performedDateTime": on,
    }


def _hrsn(on):
    return {
        "resourceType": "Observation",
        "id": "hrsn-" + on,
        "status": "final",
        "subject": SUBJECT,
        "code": _coding("http://loinc.org", "93025-5"),
        "effectiveDateTime": on,
    }


def _fields(review):
    return {field["key"]: field for field in review["clinical_fields"]}


def _hf(*resources):
    # A recent blood pressure keeps the separate monitoring reminder quiet.
    return [_condition("88805009"), _lvef(55), _bp(120, 70), _hrsn("2025-02-01"), *resources]


def test_admissions_and_ed_visits_count_only_heart_failure_reasons_in_last_12_months():
    review, _ = _review(_hf(
        _encounter("IMP", "2025-01-10", "2025-01-14"),
        _encounter("IMP", "2023-01-10", "2023-01-14"),      # older than 12 months
        _encounter("IMP", "2025-02-01", "2025-02-03", reason=None),  # not heart failure
        _encounter("EMER", "2025-03-01"),
        _encounter("EMER", "2025-03-05", status="cancelled"),
    ))
    fields = _fields(review)

    assert fields["hf_admissions"]["value"] == 1
    assert fields["hf_ed_visits"]["value"] == 1
    assert fields["days_since_hf_discharge"]["value"] == (TODAY - date(2025, 1, 14)).days


def test_recent_discharge_is_the_first_brief_item_and_never_a_q492_result():
    review, _ = _review(_hf(_encounter("IMP", "2025-05-20", "2025-05-24")))
    brief = build_brief(review)

    assert review["status"] == "needs_action"
    assert brief["items"][0]["title"] == "Recent heart-failure discharge"
    assert "not a result or a prediction" in brief["items"][0]["rationale"]
    assert "No follow-up visit within 7 days" in brief["items"][0]["finding"]
    assert _measures(review)["Q492"]["status"] == "cms_computed"
    assert _fields(review)["follow_up_7_days"]["value"] == "No"


def test_follow_up_within_7_days_is_read_from_a_later_ambulatory_encounter():
    review, _ = _review(_hf(
        _encounter("IMP", "2025-05-10", "2025-05-14"),
        _encounter("AMB", "2025-05-19", reason=None),
    ))
    assert _fields(review)["follow_up_7_days"]["value"] == "Yes"

    review, _ = _review(_hf(_encounter("IMP", "2025-05-26", "2025-05-29")))
    assert "window still open" in _fields(review)["follow_up_7_days"]["value"]


def test_repeated_admissions_are_flagged_as_a_driver():
    review, _ = _review(_hf(
        _encounter("IMP", "2024-09-01", "2024-09-04"),
        _encounter("IMP", "2024-12-01", "2024-12-04"),
    ))
    titles = [item["title"] for item in build_brief(review)["items"]]

    assert titles == ["Repeated heart-failure admissions or ED visits"]


def test_echocardiograms_stay_unavailable_until_a_code_list_is_configured():
    resources = _hf(_echo("2025-01-05"), _echo("2025-04-05"), _echo("2022-04-05"))
    review, _ = _review(resources)
    assert _fields(review)["echo_count"]["status"] == "unavailable"
    assert all(item["title"] != "Repeat echocardiography" for item in build_brief(review)["items"])

    value_sets = parse_value_sets({"utilization": {"echocardiography_codes": ["40701008"]}})
    review, _ = _review(resources, value_sets=value_sets)
    item = next(i for i in build_brief(review)["items"] if i["title"] == "Repeat echocardiography")
    assert _fields(review)["echo_count"]["value"] == 2
    assert "no cost is estimated" in item["rationale"]


def test_mra_and_sglt2_are_read_only_from_a_configured_ingredient_list():
    value_sets = parse_value_sets({"therapy": {"mra_ingredient_names": ["Spironolactone"]}})
    review, _ = _review(_hf(_medication("spironolactone 25 MG Oral Tablet")), value_sets=value_sets)
    fields = _fields(review)

    assert fields["mra"]["value"] == "spironolactone 25 MG Oral Tablet"
    assert fields["sglt2_inhibitor"]["status"] == "unavailable"


def test_medicare_and_collaborative_care_are_never_guessed():
    claim = {
        "resourceType": "Claim", "id": "c1", "status": "active", "patient": SUBJECT,
        "insurance": [{"coverage": {"display": "Medicare"}}],
    }
    fields = _fields(_review(_hf(claim))[0])

    for key in ("medicare_ffs", "primary_care_link"):
        assert fields[key]["status"] == "unavailable"
        assert fields[key]["reason"]


def test_hrsn_screening_this_year_clears_the_item_and_an_old_one_does_not():
    review, _ = _review(_hf())
    assert review["drivers"] == []
    assert review["status"] == "not_in_scope"

    review, _ = _review([_condition("88805009"), _lvef(55), _bp(120, 70), _hrsn("2024-02-01")])
    assert [d["driver_id"] for d in review["drivers"]] == ["hrsn-screening"]
    assert review["status"] == "data_needed"
    assert _fields(review)["hrsn_screening"]["date"] == "2024-02-01"


def test_drivers_are_only_raised_for_living_heart_failure_patients():
    encounter = _encounter("IMP", "2025-05-20", "2025-05-24")
    review, _ = _review([encounter])
    assert review["drivers"] == []

    review, _ = _review(
        _hf(encounter),
        patient={"resourceType": "Patient", "id": "p1", "birthDate": "1960-01-01",
                 "deceasedDateTime": "2025-05-30"},
    )
    assert review["drivers"] == []


