from dataclasses import dataclass
from typing import Optional


@dataclass
class NormalizedPatient:
    patient_id: str
    age: Optional[int] = None
    conditions: list = None
    observations: list = None
    medications: list = None


@dataclass
class NormalizedObservation:
    observation_id: str
    patient_id: str
    code: str
    value: Optional[float]
    unit: Optional[str]
    observed_at: Optional[str]
    status: str


@dataclass
class NormalizedMedication:
    medication_id: str
    patient_id: str
    code: str
    status: str


@dataclass
class NormalizedGap:
    gap_id: str
    patient_id: str
    category: str
    rule_id: str
    title: str
    status: str
    evidence: dict

class NormalizedDataset:
    def __init__(self):
        self.patients = {}
        self.observations = {}
        self.medications = {}
        self.conditions = {}
        self.issues = []