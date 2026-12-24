"""Include synthetic patient names and structured reviews; cache report computations by date."""

from datetime import date
from pathlib import Path
from typing import Any, Optional, Protocol
from app.fhir.parser import load_fhir_directory
from app.models import FHIRDataset
from app.services.patient_review import (
    build_brief,
    build_panel_summary,
    build_population_review,
)
from app.services.report_service import build_care_gap_report, get_patient_gaps
from app.services.value_sets import MeasureValueSets

class DatasetProvider(Protocol):
    def load(self) -> FHIRDataset:
        """Return a parsed FHIR dataset from the data source."""

class LocalFHIRProvider:
    """Loads synthetic FHIR bundles from the local data directory."""

    def __init__(self, directory: Optional[Path] = None):
        self.directory = directory

    def load(self) -> FHIRDataset:
        if self.directory is None:
            return load_fhir_directory()

        return load_fhir_directory(self.directory)
    
class CareGapPipeline:
    """
        Coordinates FHIR ingestion and care-gap report generation.

        The current implementation uses local FHIR bundles and an
        in-memory FHIRDataset. The clinical reporting interface is
        kept separate from the data-loading mechanism so that a
        persistent repository can replace it later.
    """
    def __init__(
        self,
        provider: Optional[DatasetProvider] = None,
        as_of: Optional[date] = None,
        overdue_days: int = 365,
        measure_value_sets: Optional[MeasureValueSets] = None,
    ):
        self.provider = provider or LocalFHIRProvider()
        self.overdue_days = overdue_days
        self.dataset: Optional[FHIRDataset] = None
        # A fixed report date is optional; without it the date is resolved on
        # every call so it does not go stale after midnight.
        self.as_of = as_of
        self.measure_value_sets: MeasureValueSets = measure_value_sets or {}
        self._cache: dict[date, dict[str, Any]] = {}

    def _report_date(self, as_of: Optional[date] = None) -> date:
        return as_of or self.as_of or date.today()


    def load(self) -> FHIRDataset:
        self.dataset = self.provider.load()
        self._cache.clear()
        return self.dataset

    def refresh(self) -> FHIRDataset:
        return self.load()

    def get_dataset(self) -> FHIRDataset:
        if self.dataset is None:
            return self.load()
        return self.dataset

    @staticmethod
    def _patient_summary(patient: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": patient.get("id"),
            "name": patient.get("name"),
            "gender": patient.get("gender"),
            "birthDate": patient.get("birthDate"),
            "active": patient.get("active"),
        }

    def _computed(self, as_of: Optional[date] = None) -> dict[str, Any]:
        """Build (once per report date) the clinical report and patient reviews."""
        report_date = self._report_date(as_of)
        cached = self._cache.get(report_date)
        if cached is None:
            dataset = self.get_dataset()
            clinical_report = build_care_gap_report(
                dataset,
                as_of=report_date,
                overdue_days=self.overdue_days,
                measure_value_sets=self.measure_value_sets,
            )
            cached = {
                "clinical_report": clinical_report,
                "reviews": build_population_review(
                    dataset,
                    clinical_report,
                    report_date,
                    self.measure_value_sets,
                ),
            }
            self._cache = {report_date: cached}
        return cached

    def get_patient_review(
        self,
        patient_id: str,
        as_of: Optional[date] = None,
    ) -> Optional[dict[str, Any]]:
        return self._computed(as_of)["reviews"].get(patient_id)

    def get_patient_brief(
        self,
        patient_id: str,
        as_of: Optional[date] = None,
    ) -> Optional[dict[str, Any]]:
        review = self.get_patient_review(patient_id, as_of)
        return build_brief(review) if review is not None else None

    def get_panel_summary(self, as_of: Optional[date] = None) -> dict[str, Any]:
        return build_panel_summary(
            self._computed(as_of)["reviews"],
            self._report_date(as_of),
        )

    def build_population_report(
        self,
        as_of: Optional[date] = None
    ) -> dict[str, Any]:
        dataset = self.get_dataset()
        report_date = self._report_date(as_of)
        clinical_report = self._computed(report_date)["clinical_report"]
        patient_reports = []
        total_gap_count = 0
        for patient in dataset.resources_by_type.get("Patient", []):
            patient_id = patient.get("id")
            if not isinstance(patient_id, str):
                continue
            patient_gaps = get_patient_gaps(clinical_report, patient_id)
            total_gap_count += len(patient_gaps)
            patient_report = {
                "patient": self._patient_summary(patient),
                "care_gaps": patient_gaps,
                "gap_count": len(patient_gaps)
            }
            patient_reports.append(patient_report)
        patient_reports.sort(key=lambda x: x["patient"]["id"], reverse=True)

        return {
            "as_of": report_date.isoformat(),
            "patient_count": len(patient_reports),
            "patients_with_gaps": sum(1 for report in patient_reports if report["gap_count"] > 0),
            "overdue_days": self.overdue_days,
            "total_gap_count": total_gap_count,
            "patients": patient_reports,
            "blood_pressure_gaps": clinical_report["blood_pressure_gaps"],
            "medication_gaps": clinical_report["medication_gaps"],
            "heart_failure_cohort": clinical_report["heart_failure_cohort"],
            "quality_measures": clinical_report["quality_measures"],
            "data_files": dataset.files_loaded,
            "data_issues": dataset.issues,
        }

    def get_patient_report(
        self,
        patient_id: str,
        as_of: Optional[date] = None,
    ) -> Optional[dict[str, Any]]:
        population_report = self.build_population_report(as_of=as_of)
        for patient_report in population_report["patients"]:
            if patient_report["patient"]["id"] == patient_id:
                return {
                    "as_of": population_report["as_of"],
                    "overdue_days": population_report["overdue_days"],
                    "heart_failure_cohort_member": patient_id
                    in population_report["heart_failure_cohort"]["patient_ids"],
                    "patient": patient_report["patient"],
                    "care_gaps": patient_report["care_gaps"],
                    "gap_count": patient_report["gap_count"],
                    "patient_id": patient_id,
                    "review": self.get_patient_review(patient_id, as_of),
                }
        return None