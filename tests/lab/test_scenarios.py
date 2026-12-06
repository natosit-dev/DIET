"""Offline scenario and pin checks. Not Docker or clinical qualification."""
import json
import pathlib
import re
import unittest
import uuid

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCENARIOS = ROOT / "config/scenarios/crd"


class LabScenarioTests(unittest.TestCase):
    def setUp(self):
        self.manifest = json.loads((SCENARIOS / "manifest.json").read_bytes())
        self.body = json.loads((SCENARIOS / "baseline.json").read_bytes())

    def test_manifest_references_standalone_request(self):
        self.assertEqual(self.manifest["schema_version"], 1)
        entries = self.manifest["scenarios"]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["id"], "baseline")
        self.assertEqual(entries[0]["request_file"], "baseline.json")
        self.assertTrue(entries[0]["description"])
        self.assertNotIn("expectations", entries[0])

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
