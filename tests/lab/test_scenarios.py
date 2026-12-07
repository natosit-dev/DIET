"""Offline scenario and pin checks. Not Docker or clinical qualification."""
import json
import pathlib
import re
import tempfile
import unittest
import uuid

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCENARIOS = ROOT / "config/scenarios/crd"


class LabScenarioTests(unittest.TestCase):
    def setUp(self):
        self.body = json.loads((SCENARIOS / "baseline.json").read_bytes())

    def validate_library(self, directory):
        """Validate manifest and JSON references, not clinical request semantics."""
        directory = directory.resolve()
        manifest = json.loads((directory / "manifest.json").read_bytes())
        self.assertIsInstance(manifest, dict)
        self.assertIs(type(manifest.get("schema_version")), int)
        self.assertEqual(manifest["schema_version"], 1)
        entries = manifest.get("scenarios")
        self.assertIsInstance(entries, list)
        by_id = {}
        for entry in entries:
            self.assertIsInstance(entry, dict)
            for field in ("id", "description", "request_file"):
                value = entry.get(field)
                self.assertIsInstance(value, str, field)
                self.assertTrue(value.strip(), field)
            scenario_id = entry["id"]
            self.assertNotIn(scenario_id, by_id, "duplicate scenario identifier")
            relative = pathlib.Path(entry["request_file"])
            self.assertFalse(relative.is_absolute(), scenario_id)
            self.assertEqual(relative.suffix, ".json", scenario_id)
            request = (directory / relative).resolve()
            self.assertTrue(request.is_relative_to(directory), scenario_id)
            self.assertNotEqual(request, directory / "manifest.json", scenario_id)
            self.assertTrue(request.is_file(), scenario_id)
            # Any parseable JSON body is allowed here, including intentionally
            # invalid CDS Hooks requests for future negative scenarios.
            json.loads(request.read_bytes())
            by_id[scenario_id] = entry
        self.assertIn("baseline", by_id)
        # The existing qualification harness reads this stable baseline path.
        self.assertEqual((directory / by_id["baseline"]["request_file"]).resolve(),
                         directory / "baseline.json")
        return by_id

    def test_manifest_references_standalone_requests(self):
        self.validate_library(SCENARIOS)

    def test_library_accepts_additional_negative_scenario(self):
        # Temporary data only; do not expand the committed clinical library.
        with tempfile.TemporaryDirectory() as tmp:
            directory = pathlib.Path(tmp)
            (directory / "baseline.json").write_text("{}", encoding="utf-8")
            (directory / "negative.json").write_text("[]", encoding="utf-8")
            entries = [
                {"id": "negative", "description": "Deliberately invalid hook",
                 "request_file": "negative.json"},
                {"id": "baseline", "description": "Baseline",
                 "request_file": "baseline.json"},
            ]
            (directory / "manifest.json").write_text(
                json.dumps({"schema_version": 1, "scenarios": entries}), encoding="utf-8")
            self.assertEqual(set(self.validate_library(directory)), {"baseline", "negative"})

    def test_library_rejects_invalid_manifest_entries(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = pathlib.Path(tmp)
            (directory / "baseline.json").write_text("{}", encoding="utf-8")
            (directory / "broken.json").write_text("{", encoding="utf-8")
            baseline = {"id": "baseline", "description": "Baseline",
                        "request_file": "baseline.json"}
            manifest_path = directory / "manifest.json"
            invalid = {
                "missing baseline": [],
                "duplicate id": [baseline, baseline],
                "blank description": [dict(baseline, description=" ")],
                "missing field": [{"id": "baseline", "request_file": "baseline.json"}],
                "invalid id": [dict(baseline, id=1)],
                "missing fixture": [baseline, dict(baseline, id="missing", request_file="missing.json")],
                "manifest as fixture": [baseline, dict(baseline, id="manifest", request_file="manifest.json")],
                "path outside library": [baseline, dict(baseline, id="outside", request_file="../outside.json")],
                "absolute path": [baseline, dict(baseline, id="absolute", request_file=str(directory / "baseline.json"))],
            }
            for name, entries in invalid.items():
                with self.subTest(name=name):
                    manifest_path.write_text(json.dumps({"schema_version": 1, "scenarios": entries}),
                                             encoding="utf-8")
                    with self.assertRaises(AssertionError):
                        self.validate_library(directory)
            manifest_path.write_text(json.dumps({"schema_version": 1, "scenarios": [
                baseline, dict(baseline, id="broken", request_file="broken.json")]}),
                encoding="utf-8")
            with self.assertRaises(json.JSONDecodeError):
                self.validate_library(directory)

    def test_request_is_prefetch_only(self):
        b = self.body
        self.assertEqual(set(b), {"hook", "hookInstance", "context", "prefetch", "extension"})
        self.assertEqual(b["hook"], "encounter-start")
        self.assertEqual(str(uuid.UUID(b["hookInstance"])), b["hookInstance"])
        self.assertEqual(b["extension"], {"davinci-crd.requestedVersion": "2.2"})
        self.assertEqual(set(b["prefetch"]), {
            "patient", "coverage", "encounter", "user", "practitionerRoles",
            "conditions", "questionnaireResponses"
        })

    def test_prefetch_references_are_self_contained(self):
        ctx, pf = self.body["context"], self.body["prefetch"]
        patient_ref = "Patient/" + ctx["patientId"]
        self.assertEqual(pf["patient"]["resourceType"], "Patient")
        self.assertEqual(pf["patient"]["id"], ctx["patientId"])
        self.assertEqual(pf["encounter"]["id"], ctx["encounterId"])
        self.assertEqual(pf["encounter"]["subject"]["reference"], patient_ref)
        self.assertEqual(pf["user"]["resourceType"] + "/" + pf["user"]["id"], ctx["userId"])
        self.assertEqual(pf["encounter"]["participant"][0]["individual"]["reference"], ctx["userId"])
        coverage_bundle = pf["coverage"]
        resources = [e["resource"] for e in coverage_bundle["entry"]]
        coverages = [r for r in resources if r["resourceType"] == "Coverage"]
        orgs = [r for r in resources if r["resourceType"] == "Organization"]
        self.assertEqual(len(coverages), 1)
        self.assertEqual(coverage_bundle["total"], 1)
        self.assertEqual(coverages[0]["beneficiary"]["reference"], patient_ref)
        self.assertEqual(coverages[0]["status"], "active")
        self.assertEqual(len(orgs), 1)
        self.assertEqual(coverages[0]["payor"][0]["reference"], "Organization/" + orgs[0]["id"])
        self.assertTrue(orgs[0]["identifier"])
        self.assertEqual(pf["practitionerRoles"]["entry"][0]["resource"]["practitioner"]["reference"], ctx["userId"])
        for entry in pf["conditions"]["entry"]:
            self.assertEqual(entry["resource"]["subject"]["reference"], patient_ref)
        self.assertEqual(pf["questionnaireResponses"]["total"], 0)

    def test_compose_image_literal_matches_existing_pin(self):
        selected = json.loads((ROOT / "config/reference-stack.json").read_bytes())["images"]["payer"]
        compose = (ROOT / "deploy/lab/compose.yaml").read_text()
        self.assertEqual(re.findall(r"^\s+image:\s+(\S+)\s*$", compose, re.M), [selected])
        self.assertRegex(selected, r"@sha256:[0-9a-f]{64}$")


if __name__ == "__main__":
    unittest.main()
