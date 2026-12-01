import json
import tempfile
import unittest
from pathlib import Path

from app.fhir.parser import load_fhir_directory, parse_bundle


class ParserTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.fhir_dir = Path(self.temp_dir.name)
        self.bundle_path = self.fhir_dir / "bundle.json"

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_parses_resources_by_type_and_full_url(self):
        dataset = parse_bundle({
            "resourceType": "Bundle",
            "entry": [{
                "fullUrl": "urn:uuid:patient-1",
                "resource": {"resourceType": "Patient", "id": "patient-1"},
            }, {
                "fullUrl": "urn:uuid:condition-1",
                "resource": {"resourceType": "Condition", "id": "condition-1"},
            }],
        }, source_file="bundle.json")

        self.assertEqual(len(dataset.resources_by_type["Patient"]), 1)
        self.assertEqual(len(dataset.resources_by_type["Condition"]), 1)
        self.assertIn("urn:uuid:patient-1", dataset.by_full_url)
        self.assertEqual(
            dataset.by_type_and_id[("Condition", "condition-1")]["id"],
            "condition-1",
        )

    def test_records_malformed_bundle_entries(self):
        dataset = parse_bundle({
            "resourceType": "Bundle",
            "entry": [
                {"resource": {"id": "missing-type"}},
                {"resource": {"resourceType": "Patient"}},
            ],
        }, source_file="bundle.json")

        self.assertEqual(len(dataset.issues), 2)
        self.assertEqual(dataset.resources_by_type, {})

    def test_rejects_non_list_bundle_entries(self):
        with self.assertRaisesRegex(ValueError, "entry to be a list"):
            parse_bundle({"resourceType": "Bundle", "entry": {}})

    def test_invalid_json_identifies_file_in_error(self):
        self.bundle_path.write_text("{")
        with self.assertRaisesRegex(ValueError, "bundle.json"):
            load_fhir_directory(self.fhir_dir)


if __name__ == "__main__":
    unittest.main()
