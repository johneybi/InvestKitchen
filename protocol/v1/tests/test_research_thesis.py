from copy import deepcopy
from datetime import datetime, timedelta
import json
from pathlib import Path
from unittest import TestCase

from jsonschema import Draft202012Validator, ValidationError

from protocol.v1.runtime.research_thesis import SCHEMA_PATH, review_research_thesis, validate_research_thesis


FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "research-thesis.cases.json"


class ResearchThesisTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cases = json.loads(FIXTURES.read_text(encoding="utf-8"))
        cls.cases = {case["id"]: case for case in cases}

    def review_case(self, name):
        case = self.cases[name]
        catalog = {
            (row["source_id"], row["source_version"]): datetime.fromisoformat(row["available_at"])
            for row in case["evidence_catalog"]
        }
        self.assertEqual(review_research_thesis(case["thesis"], catalog), case["expected"])

    def test_schema_is_draft_2020_12(self):
        Draft202012Validator.check_schema(json.loads(SCHEMA_PATH.read_text(encoding="utf-8")))

    def test_initial_keeps_original_after_correction_arrives(self):
        self.assertEqual(self.cases["initial"]["evidence_catalog"], self.cases["correction"]["evidence_catalog"])
        self.review_case("initial")

    def test_correction_resolves_pinned_revision_at_cutoff(self):
        initial = self.cases["initial"]["thesis"]
        correction = self.cases["correction"]["thesis"]
        self.assertEqual(initial["thesis_id"], correction["thesis_id"])
        self.assertGreater(correction["version"], initial["version"])
        self.assertNotEqual(initial["evidence_refs"], correction["evidence_refs"])
        self.review_case("correction")

    def test_missing_evidence_does_not_fall_back_to_original(self):
        self.assertEqual(self.cases["missing_evidence"]["thesis"], self.cases["correction"]["thesis"])
        self.review_case("missing_evidence")

    def test_future_evidence_does_not_resolve_even_when_part_of_catalog(self):
        thesis = deepcopy(self.cases["initial"]["thesis"])
        original = thesis["evidence_refs"][0]
        future = {**original, "source_version": "correction-1"}
        thesis["evidence_refs"].append(future)
        cutoff = datetime.fromisoformat(thesis["as_of"])
        catalog = {
            (original["source_id"], original["source_version"]): cutoff,
            (future["source_id"], future["source_version"]): cutoff + timedelta(seconds=1),
        }
        self.assertEqual(review_research_thesis(thesis, catalog), {
            "status": "missing_evidence", "resolved_evidence": [original], "missing_evidence": [future],
        })

    def test_rejects_invalid_thesis_records(self):
        valid = self.cases["initial"]["thesis"]
        for field in valid:
            with self.subTest(missing_field=field), self.assertRaises(ValidationError):
                validate_research_thesis({key: value for key, value in valid.items() if key != field})
        for field, value in (
            ("version", 0),
            ("as_of", "2026-01-05T09:00:00"),
            ("as_of", "2026-02-30T09:00:00+09:00"),
            ("thesis", " \n"),
            ("evidence_refs", []),
            ("evidence_refs", [{"source_id": "synthetic:backlog"}]),
            ("condition_ids", []),
            ("account_id", "synthetic:account"),
        ):
            with self.subTest(field=field, value=value), self.assertRaises(ValidationError):
                validate_research_thesis({**valid, field: value})
