"""Extract dated pre-visit fields from structured FHIR evidence and identify unavailable values.

Every field comes from a coded, dated FHIR resource. When no reliable
structured value exists the field is returned as ``unavailable`` with the
reason; values are never inferred from free text or from other fields.
"""
from datetime import date
import re
from typing import Any, Dict, List, Optional, Set, Tuple

from app.gaps.bp_extractions import BPReading
from app.gaps.measure_common import (
    LOINC_SYSTEM,
    SNOMED_SYSTEM,
    age_on,
    codes,
    encounter_date,
    parse_fhir_date,
    medication_texts,
    resource_date,
)
from app.gaps.medication_gaps import is_current_therapy
from app.models import FHIRDataset

VALID_OBSERVATION_STATUSES = {"final", "amended", "corrected"}
HEART_FAILURE_SNOMED_CODES = {"88805009"}
HYPERTENSION_SNOMED_CODES = {"59621000"}

# key, label, accepted LOINC codes. Units are reported exactly as recorded.
QUANTITY_FIELDS: List[Tuple[str, str, Set[str]]] = [
    ("lvef", "LVEF (most recent)", {"10230-1"}),
    ("heart_rate", "Heart rate", {"8867-4"}),
    ("weight", "Body weight", {"29463-7"}),
    ("nt_probnp", "NT-proBNP", {"33762-6"}),
    ("potassium", "Potassium", {"2823-3", "6298-4"}),
    ("creatinine", "Creatinine", {"2160-0", "38483-4"}),
    ("egfr", "eGFR", {"33914-3", "62238-1", "98979-8"}),
]
NYHA_CLASS_CODES = {"88020-3"}

# Medication classes with a configured ingredient list in medication_gaps.py.
CONFIGURED_MEDICATION_GROUPS = [
    ("beta_blocker", "Beta-blocker (Q008 agents)", "beta-blocker"),
    ("raas_therapy", "ACE inhibitor / ARB / ARNI", "raas-therapy"),
]
# Reviewed only when the practice configures an ingredient-name list under
# "therapy" in value_sets.json. Without one they stay unavailable.
OPTIONAL_MEDICATION_GROUPS = [
    ("mra", "Mineralocorticoid receptor antagonist", "mra_ingredient_names"),
    ("sglt2_inhibitor", "SGLT2 inhibitor", "sglt2_inhibitor_ingredient_names"),
]


def _available(key, label, value, *, unit=None, on=None, source=None, group):
    return {
        "key": key,
        "label": label,
        "group": group,
        "status": "available",
        "value": value,
        "unit": unit,
        "date": on.isoformat() if isinstance(on, date) else on,
        "source": source,
        "reason": None,
    }


def _unavailable(key, label, reason, *, group):
    return {
        "key": key,
        "label": label,
        "group": group,
        "status": "unavailable",
        "value": None,
        "unit": None,
        "date": None,
        "source": None,
        "reason": reason,
    }


def _loinc_codes(resource: Dict[str, Any]) -> Set[str]:
    return {
        code
        for system, code in codes(resource.get("code"))
        if system == LOINC_SYSTEM
    }


def _latest_observation(
    resources: List[Dict[str, Any]],
    accepted_codes: Set[str],
    as_of: date,
) -> Optional[Tuple[date, Dict[str, Any]]]:
    latest: Optional[Tuple[date, Dict[str, Any]]] = None
    for observation in resources:
        if observation.get("resourceType") != "Observation":
            continue
        if observation.get("status") not in VALID_OBSERVATION_STATUSES:
            continue
        if not _loinc_codes(observation).intersection(accepted_codes):
            continue
        observed_on = resource_date(observation)
        if observed_on is None or observed_on > as_of:
            continue
        if latest is None or observed_on > latest[0]:
            latest = (observed_on, observation)
    return latest


def _quantity(observation: Dict[str, Any]) -> Optional[Tuple[float, str]]:
    quantity = observation.get("valueQuantity")
    if not isinstance(quantity, dict):
        return None
    value = quantity.get("value")
    unit = quantity.get("unit") or quantity.get("code")
    if (
        not isinstance(value, (int, float))
        or isinstance(value, bool)
        or not isinstance(unit, str)
        or not unit
    ):
        return None
    return float(value), unit


def _condition_field(
    key: str,
    label: str,
    resources: List[Dict[str, Any]],
    accepted_codes: Set[str],
    as_of: date,
) -> Dict[str, Any]:
    for condition in resources:
        if condition.get("resourceType") != "Condition":
            continue
        matching = [
            code
            for system, code in codes(condition.get("code"))
            if system == SNOMED_SYSTEM and code in accepted_codes
        ]
        if not matching:
            continue
        if "active" not in {c for _, c in codes(condition.get("clinicalStatus"))}:
            continue
        if {"refuted", "entered-in-error"}.intersection(
            {c for _, c in codes(condition.get("verificationStatus"))}
        ):
            continue
        onset = parse_fhir_date(condition.get("onsetDateTime")) or parse_fhir_date(
            condition.get("recordedDate")
        )
        if onset is not None and onset > as_of:
            continue
        return _available(
            key,
            label,
            "Active",
            on=onset,
            source="Condition SNOMED CT {}".format(matching[0]),
            group="Diagnoses",
        )
    return _unavailable(
        key,
        label,
        "No active coded diagnosis on file",
        group="Diagnoses",
    )


def is_deceased(patient: Dict[str, Any], as_of: date) -> Optional[str]:
    """Return the recorded death date (or 'recorded') when deceased by ``as_of``."""
    deceased_on = parse_fhir_date(patient.get("deceasedDateTime"))
    if deceased_on is not None:
        return deceased_on.isoformat() if deceased_on <= as_of else None
    return "recorded" if patient.get("deceasedBoolean") is True else None


def build_clinical_fields(
    patient: Dict[str, Any],
    resources: List[Dict[str, Any]],
    as_of: date,
    *,
    latest_bp: Optional[BPReading] = None,
    medication_assessment: Optional[Dict[str, Any]] = None,
    functional_status_configured: bool = False,
    dataset: Optional[FHIRDataset] = None,
    value_sets: Optional[Dict[str, Dict[str, Set[str]]]] = None,
) -> List[Dict[str, Any]]:
    fields: List[Dict[str, Any]] = []

    age = age_on(patient, as_of)
    fields.append(
        _available("age", "Age", age, unit="years", source="Patient.birthDate", group="Patient")
        if age is not None
        else _unavailable("age", "Age", "Birth date not recorded", group="Patient")
    )
    sex = patient.get("gender")
    fields.append(
        _available("sex", "Sex", sex, source="Patient.gender", group="Patient")
        if isinstance(sex, str) and sex
        else _unavailable("sex", "Sex", "Not recorded", group="Patient")
    )

    fields.append(
        _condition_field(
            "heart_failure", "Heart failure", resources, HEART_FAILURE_SNOMED_CODES, as_of
        )
    )
    fields.append(
        _condition_field(
            "hypertension", "Hypertension", resources, HYPERTENSION_SNOMED_CODES, as_of
        )
    )

    nyha = _latest_observation(resources, NYHA_CLASS_CODES, as_of)
    nyha_value = None
    if nyha is not None:
        concept = nyha[1].get("valueCodeableConcept")
        if isinstance(concept, dict):
            coded = [
                item.get("display")
                for item in concept.get("coding", [])
                if isinstance(item, dict) and isinstance(item.get("display"), str)
            ]
            nyha_value = coded[0] if coded else None
    fields.append(
        _available(
            "nyha_class", "NYHA functional class", nyha_value, on=nyha[0],
            source="Observation LOINC 88020-3", group="Heart function",
        )
        if nyha is not None and nyha_value
        else _unavailable(
            "nyha_class", "NYHA functional class",
            "No coded NYHA class observation on file", group="Heart function",
        )
    )

    for key, label, accepted in QUANTITY_FIELDS:
        group = "Heart function" if key == "lvef" else (
            "Vitals" if key in {"heart_rate", "weight"} else "Labs"
        )
        latest = _latest_observation(resources, accepted, as_of)
        quantity = _quantity(latest[1]) if latest else None
        if latest is None:
            fields.append(
                _unavailable(key, label, "No structured result on file", group=group)
            )
        elif quantity is None or (key == "lvef" and quantity[1] != "%"):
            fields.append(
                _unavailable(
                    key, label,
                    "Most recent result has no usable numeric value and unit",
                    group=group,
                )
            )
        else:
            matched = sorted(_loinc_codes(latest[1]).intersection(accepted))[0]
            fields.append(
                _available(
                    key, label, round(quantity[0], 2), unit=quantity[1], on=latest[0],
                    source="Observation LOINC {}".format(matched), group=group,
                )
            )

    fields.append(
        _available(
            "blood_pressure", "Blood pressure (most recent)",
            "{:g}/{:g}".format(latest_bp.systolic, latest_bp.diastolic),
            unit="mmHg", on=latest_bp.observed_on,
            source="Observation LOINC 85354-9 / 8480-6 / 8462-4", group="Vitals",
        )
        if latest_bp is not None
        else _unavailable(
            "blood_pressure", "Blood pressure (most recent)",
            "No valid reading with both systolic and diastolic values",
            group="Vitals",
        )
    )

    groups = (medication_assessment or {}).get("groups", {})
    lvsd = (medication_assessment or {}).get("lvsd")
    for key, label, group_name in CONFIGURED_MEDICATION_GROUPS:
        result = groups.get(group_name)
        if result is None:
            reason = (
                "Only reviewed for heart-failure patients with documented LVSD"
                if lvsd != "documented"
                else "Not assessed"
            )
            fields.append(_unavailable(key, label, reason, group="Current therapy"))
        elif result["medications"]:
            fields.append(
                _available(
                    key, label, "; ".join(result["medications"]),
                    source="Active MedicationRequest / MedicationStatement",
                    group="Current therapy",
                )
            )
        else:
            fields.append(
                _available(
                    key, label, "None found in current medication list",
                    source="Active MedicationRequest / MedicationStatement",
                    group="Current therapy",
                )
            )
    therapy_config = (value_sets or {}).get("therapy", {})
    for key, label, list_name in OPTIONAL_MEDICATION_GROUPS:
        names = {name.lower() for name in therapy_config.get(list_name, set())}
        if not names or dataset is None:
            fields.append(
                _unavailable(
                    key, label, "No ingredient value set configured",
                    group="Current therapy",
                )
            )
            continue
        pattern = re.compile(
            r"\b(" + "|".join(re.escape(name) for name in sorted(names)) + r")\b",
            re.IGNORECASE,
        )
        found: List[str] = []
        for resource in resources:
            if not is_current_therapy(resource, as_of):
                continue
            texts = medication_texts(resource, dataset)
            if any(pattern.search(text) for text in texts) and texts[0] not in found:
                found.append(texts[0])
        fields.append(
            _available(
                key, label,
                "; ".join(found) if found else "None found in current medication list",
                source="Active MedicationRequest / MedicationStatement, configured ingredient names",
                group="Current therapy",
            )
        )

    fields.append(
        _unavailable(
            "functional_status", "KCCQ / MLHFQ score",
            (
                "Shown under measure Q377 only"
                if functional_status_configured
                else "No functional-status instrument configured; never inferred from notes"
            ),
            group="Heart function",
        )
    )

    visit_dates = [
        visited_on
        for encounter in resources
        if encounter.get("resourceType") == "Encounter"
        and encounter.get("status") not in {"cancelled", "entered-in-error"}
        for visited_on in [encounter_date(encounter)]
        if visited_on is not None and visited_on <= as_of
    ]
    fields.append(
        _available(
            "last_encounter", "Last encounter", "Recorded", on=max(visit_dates),
            source="Encounter.period", group="Patient",
        )
        if visit_dates
        else _unavailable(
            "last_encounter", "Last encounter", "No dated encounter on file", group="Patient"
        )
    )
    return fields
