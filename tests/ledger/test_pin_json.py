"""P-007 R1: only the continuity pin's JSON boundary and compatibility."""
import json
import tempfile
import unittest
from pathlib import Path

from diet_ledger import ContinuityError, Ledger


class PinJsonTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db = self.root / "participant.sqlite"
        self.pin = self.root / "participant.pin"
        self.participant_id = "participant-\u00e9"
        Ledger.initialize(self.db, self.participant_id, self.pin)
        self.valid = json.loads(self.pin.read_text(encoding="utf-8"))

    def assert_rejected_without_rewrite(self, raw):
        self.pin.write_bytes(raw)
        before_db = self.db.read_bytes()
        before_paths = set(self.root.iterdir())
        with self.assertRaises(ContinuityError):
            Ledger(self.db, self.participant_id, self.pin)
        self.assertEqual(raw, self.pin.read_bytes())
        self.assertEqual(before_db, self.db.read_bytes())
        self.assertEqual(before_paths, set(self.root.iterdir()))

    def test_new_pin_format_is_utf8_indented_with_newline(self):
        raw = self.pin.read_bytes()
        expected = (json.dumps(self.valid, sort_keys=True, ensure_ascii=False,
                               allow_nan=False, indent=2) + "\n").encode("utf-8")
        self.assertEqual(expected, raw)
        self.assertIn(self.participant_id.encode("utf-8"), raw)
        self.assertEqual(1, self.valid["schema_version"])
        self.assertIs(type(self.valid["schema_version"]), int)

    def test_legacy_compact_pin_loads_without_rewriting(self):
        # Exact serialization options used by the original P-007 initializer.
        raw = json.dumps(self.valid, sort_keys=True).encode("utf-8")
        self.assertNotIn(b"\n", raw)
        self.pin.write_bytes(raw)
        ledger = Ledger(self.db, self.participant_id, self.pin)
        self.assertEqual(("NEW", None), ledger.reserve("sender-A", "legacy-tx", b"request"))
        self.assertEqual("PENDING_OR_UNKNOWN", ledger.get("sender-A", "legacy-tx")["state"])
        self.assertEqual(raw, self.pin.read_bytes())

    def test_duplicate_keys_rejected_even_when_last_value_is_valid(self):
        original = json.dumps(self.valid)
        for key in self.valid:
            with self.subTest(key=key):
                raw = ("{" + json.dumps(key) + ': null, ' + original[1:]).encode("utf-8")
                self.assert_rejected_without_rewrite(raw)
        with self.subTest(key="escaped equivalent"):
            raw = ('{"schema_versi\\u006fn": 0, ' + original[1:]).encode("utf-8")
            self.assert_rejected_without_rewrite(raw)

    def test_nonstandard_numbers_and_overflow_rejected(self):
        original = json.dumps(self.valid)
        for token in ("NaN", "Infinity", "-Infinity", "1e999"):
            with self.subTest(token=token):
                raw = original.replace('"schema_version": 1', '"schema_version": ' + token)
                self.assert_rejected_without_rewrite(raw.encode("utf-8"))

    def test_malformed_json_and_non_utf8_rejected(self):
        original = json.dumps(self.valid)
        for raw in (b"", b"{", b"\xff", original.encode("utf-16"),
                    original.encode("utf-32"), (original + " trailing").encode("utf-8"),
                    (original + original).encode("utf-8")):
            with self.subTest(raw=raw):
                self.assert_rejected_without_rewrite(raw)

    def test_object_and_exact_fields_required(self):
        invalid = [None, [], list(self.valid), "pin", 1, False, {},
                   {**self.valid, "unused": "extra"}]
        invalid.extend({key: value for key, value in self.valid.items() if key != missing}
                       for missing in self.valid)
        for value in invalid:
            with self.subTest(value=value):
                self.assert_rejected_without_rewrite(json.dumps(value).encode("utf-8"))

    def test_schema_version_requires_supported_integer(self):
        for version in (True, False, 1.0, 1.5, "1", None, 0, 2, -1):
            with self.subTest(version=version):
                raw = json.dumps({**self.valid, "schema_version": version}).encode("utf-8")
                self.assert_rejected_without_rewrite(raw)

    def test_identity_fields_are_nonempty_strings_and_ledger_id_is_uuid(self):
        for field in ("participant_id", "ledger_id"):
            for value in (None, 1, True, [], {}, "", "   "):
                with self.subTest(field=field, value=value):
                    raw = json.dumps({**self.valid, field: value}).encode("utf-8")
                    self.assert_rejected_without_rewrite(raw)
        with self.subTest(field="ledger_id", value="not-a-uuid"):
            raw = json.dumps({**self.valid, "ledger_id": "not-a-uuid"}).encode("utf-8")
            self.assert_rejected_without_rewrite(raw)


if __name__ == "__main__":
    unittest.main(verbosity=2)
