"""P-031: literal SQLite pathnames, no unintended files or implicit reopen."""
import os
import tempfile
import unittest
from pathlib import Path

from diet_ledger import ContinuityError, Ledger


PARTICIPANT = "recipient-B"
SENDER = "sender-A"
REQUEST = b"exact request"
RESULT = (201, b"\x00exact response\xff")


class PathnameTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def snapshot(self, root):
        # After every connection has closed, compare actual file names and bytes.
        return {p.relative_to(root).as_posix(): p.read_bytes()
                for p in root.rglob("*") if p.is_file()}

    def exercise(self, root, name):
        root.mkdir()
        path, pin = root / name, root / "ledger.pin"
        before = self.snapshot(root)
        ledger = Ledger.initialize(path, PARTICIPANT, pin)
        expected = set(before) | {name, pin.name}
        self.assertEqual(expected, set(self.snapshot(root)))
        self.assertEqual(("NEW", None), ledger.reserve(SENDER, "tx", REQUEST))
        self.assertEqual("PENDING_OR_UNKNOWN", ledger.get(SENDER, "tx")["state"])
        ledger.record_result(SENDER, "tx", *RESULT)
        # Reopen via relative path as well as the absolute initialization path.
        reopened = Ledger(Path(os.path.relpath(path)), PARTICIPANT, pin)
        self.assertEqual(("RECORDED", RESULT), reopened.reserve(SENDER, "tx", REQUEST))
        row = reopened.get(SENDER, "tx")
        self.assertEqual("RESULT_RECORDED", row["state"])
        self.assertEqual(REQUEST, row["descriptor"])
        self.assertEqual(RESULT, row["result"])
        self.assertEqual(["RESERVED", "RESULT_RECORDED"], [kind for kind, _ in row["observations"]])
        self.assertEqual(expected, set(self.snapshot(root)))

    def test_ordinary_and_spaces(self):
        for i, name in enumerate(("ledger.sqlite", "ledger with spaces.sqlite")):
            with self.subTest(name=name):
                self.exercise(self.root / str(i), name)

    def test_literal_percent_and_encoded_looking_names(self):
        for i, name in enumerate(("ledger%literal.sqlite", "ledger%20space.sqlite", "ledger%23hash.sqlite")):
            with self.subTest(name=name):
                self.exercise(self.root / str(i), name)

    def test_hash_in_filename_and_parent(self):
        self.exercise(self.root / "parent # with %20 and spaces", "ledger.sqlite#fragment")

    @unittest.skipIf(os.name == "nt", "Windows filenames cannot contain a literal question mark")
    def test_question_mark_and_uri_looking_query(self):
        self.exercise(self.root / "question", "ledger.sqlite?mode=rwc&ignored=1")
        self.exercise(self.root / "parent?query", "ledger?.sqlite")

    def test_existing_unintended_databases_are_not_modified(self):
        cases = [("ledger%20space.sqlite", "ledger space.sqlite"),
                 ("ledger.sqlite#fragment", "ledger.sqlite")]
        if os.name != "nt":
            cases.append(("ledger.sqlite?mode=rwc&ignored=1", "ledger.sqlite"))
        for i, (name, decoy_name) in enumerate(cases):
            with self.subTest(name=name):
                root = self.root / str(i)
                root.mkdir()
                decoy, decoy_pin = root / decoy_name, root / "decoy.pin"
                other = Ledger.initialize(decoy, PARTICIPANT, decoy_pin)
                other.reserve(SENDER, "decoy", b"do not modify")
                other.record_result(SENDER, "decoy", 202, b"untouched")
                before = self.snapshot(root)
                path, pin = root / name, root / "intended.pin"
                ledger = Ledger.initialize(path, PARTICIPANT, pin)
                self.assertEqual(("NEW", None), ledger.reserve(SENDER, "tx", REQUEST))
                ledger.record_result(SENDER, "tx", *RESULT)
                self.assertEqual(RESULT, Ledger(path, PARTICIPANT, pin).get(SENDER, "tx")["result"])
                after = self.snapshot(root)
                self.assertEqual(set(before) | {name, pin.name}, set(after))
                self.assertEqual(before, {key: after[key] for key in before})
                self.assertIsNone(other.get(SENDER, "tx"))
                self.assertEqual((202, b"untouched"), other.get(SENDER, "decoy")["result"])

    def test_special_path_continuity_and_no_creation_on_reopen(self):
        path, pin = self.root / "ledger.sqlite#fragment", self.root / "ledger.pin"
        decoy, decoy_pin = self.root / "ledger.sqlite", self.root / "decoy.pin"
        ledger = Ledger.initialize(path, PARTICIPANT, pin)
        Ledger.initialize(decoy, PARTICIPANT, decoy_pin)
        ledger.reserve(SENDER, "tx", REQUEST)
        ledger.record_result(SENDER, "tx", *RESULT)
        original = self.snapshot(self.root)
        for identity, anchor in (("wrong-participant", pin), (PARTICIPANT, decoy_pin)):
            with self.subTest(identity=identity, anchor=anchor.name):
                with self.assertRaises(ContinuityError):
                    Ledger(path, identity, anchor)
                self.assertEqual(original, self.snapshot(self.root))
        pin.unlink()
        before = self.snapshot(self.root)
        with self.assertRaises(ContinuityError):
            Ledger(path, PARTICIPANT, pin)
        with self.assertRaises(ContinuityError):
            Ledger.initialize(path, PARTICIPANT, pin)
        self.assertEqual(before, self.snapshot(self.root))
        pin.write_bytes(original[pin.name])
        # Replacing the DB under a still-open Ledger object must fail too.
        path.write_bytes(original[decoy.name])
        before = self.snapshot(self.root)
        with self.assertRaises(ContinuityError):
            Ledger(path, PARTICIPANT, pin)
        with self.assertRaises(ContinuityError):
            ledger.get(SENDER, "tx")
        self.assertEqual(before, self.snapshot(self.root))
        # Exercise mode=rw directly via a previously initialized Ledger after
        # its intended file disappears. A precheck alone would not prove this.
        path.unlink()
        before = self.snapshot(self.root)
        with self.assertRaises(ContinuityError):
            Ledger(path, PARTICIPANT, pin)
        with self.assertRaises(ContinuityError):
            ledger.get(SENDER, "tx")
        self.assertEqual(before, self.snapshot(self.root))
        self.assertFalse(path.exists())
