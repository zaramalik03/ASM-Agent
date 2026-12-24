"""Load configured clinical value sets and identify missing configuration without guessing codes.

No licensed code lists ship with this project. When a list is missing or
empty the related measure is reported as "not calculable"; nothing is guessed.
"""
import json
import os
from pathlib import Path
from typing import Any, Dict, Optional, Set

DEFAULT_VALUE_SETS_PATH = (
    Path(__file__).resolve().parents[2] / "config" / "value_sets.json"
)

MeasureValueSets = Dict[str, Dict[str, Set[str]]]


def parse_value_sets(raw: Any) -> MeasureValueSets:
    if not isinstance(raw, dict):
        raise ValueError("Value-set file must contain a JSON object")
    parsed: MeasureValueSets = {}
    for measure_id, groups in raw.items():
        if measure_id.startswith("_"):
            continue
        if not isinstance(groups, dict):
            raise ValueError("Value sets for {} must be an object".format(measure_id))
        parsed[measure_id] = {}
        for name, values in groups.items():
            if not isinstance(values, list) or not all(
                isinstance(value, str) for value in values
            ):
                raise ValueError(
                    "{}.{} must be a list of code strings".format(measure_id, name)
                )
            parsed[measure_id][name] = {value.strip() for value in values if value.strip()}
    return parsed


def load_value_sets(path: Optional[Path] = None) -> MeasureValueSets:
    """Read value sets from ``path``, ASM_VALUE_SETS_PATH or config/value_sets.json."""
    configured = path or os.environ.get("ASM_VALUE_SETS_PATH")
    target = Path(configured) if configured else DEFAULT_VALUE_SETS_PATH
    if not target.is_file():
        if configured:
            raise FileNotFoundError("Value-set file not found: {}".format(target))
        return {}
    with target.open(encoding="utf-8") as handle:
        return parse_value_sets(json.load(handle))


def is_configured(value_sets: MeasureValueSets, measure_id: str, *names: str) -> bool:
    """True when at least one of the named lists for the measure is non-empty."""
    groups = value_sets.get(measure_id, {})
    return any(groups.get(name) for name in names)
