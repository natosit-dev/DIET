import concurrent.futures
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from diet_ledger import Ledger, CollisionError, ContinuityError


WORKER = Path(__file__).with_name("crash_worker.py")


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db = self.root / "recipient.sqlite"
        self.anchor = self.root / "recipient.pin"
        self.ledger = Ledger.initialize(self.db, "recipient-B", self.anchor)
        self.calls = 0

    def dispatch(self, sender="sender-A", tx="tx-1", body=b"POST /x\nabc"):
        state, result = self.ledger.reserve(sender, tx, body)
        if state == "NEW":
            self.calls += 1
            result = (200, b"\x00exact-backend-bytes\xff")
            self.ledger.record_result(sender, tx, *result)
        return state, result

    def test_new_reservation_precedes_backend(self):
        state, _ = self.ledger.reserve("sender-A", "tx", b"raw")
        self.assertEqual("NEW", state)
        self.assertIsNone(self.ledger.get("sender-A", "tx")["result"])
        self.assertEqual(["RESERVED"], [r[0] for r in self.ledger.get("sender-A", "tx")["observations"]])
        self.assertEqual(0, self.calls)

    def test_identical_completed_returns_bytes_without_dispatch(self):
        self.assertEqual("NEW", self.dispatch()[0])
        self.assertEqual("RECORDED", self.dispatch()[0])
        self.assertEqual(1, self.calls)
        self.assertEqual((200, b"\x00exact-backend-bytes\xff"), self.dispatch()[1])

    def test_concurrent_requests_one_dispatch(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=18) as pool:
            states = list(pool.map(lambda _: self.dispatch()[0], range(50)))
        self.assertEqual(1, states.count("NEW"))
        self.assertEqual(49, states.count("RECORDED") + states.count("PENDING_OR_UNKNOWN"))
        self.assertEqual(1, self.calls)

    def test_same_id_changed_digest_conflict(self):
        self.dispatch()
        with self.assertRaises(CollisionError):
            self.dispatch(body=b"POST /x\ndef")
        self.assertEqual(1, self.calls)

    def test_sender_identity_scopes_uniqueness(self):
        self.dispatch(sender="sender-A")
        self.dispatch(sender="sender-C")
        self.assertEqual(2, self.calls)

    def test_reservation_insert_abort_no_dispatch(self):
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("CREATE TRIGGER reject_reservation BEFORE INSERT ON recipient_transactions BEGIN SELECT RAISE(ABORT,'injected failure'); END")
        with self.assertRaises(ContinuityError):
            self.dispatch()
        self.assertEqual(0, self.calls)

    def test_sender_intent_and_append_only(self):
        sender_db, pin = self.root / "sender.sqlite", self.root / "sender.pin"
        sender = Ledger.initialize(sender_db, "sender-A", pin)
        self.assertEqual("CREATED", sender.record_sender_intent("tx", "recipient-B", b"request"))
        self.assertEqual("EXISTS", sender.record_sender_intent("tx", "recipient-B", b"request"))
        with self.assertRaises(CollisionError):
            sender.record_sender_intent("tx", "recipient-B", b"altered")
        sender.observe("sender", "sender-A", "tx", "TIMEOUT")
        with closing(sqlite3.connect(sender_db)) as db, db:
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("DELETE FROM observations")
        self.assertNotEqual(self.db, sender_db)
        self.assertFalse((self.root / "shared.sqlite").exists())

    def test_result_immutable(self):
        self.dispatch()
        with self.assertRaises(CollisionError):
            self.ledger.record_result("sender-A", "tx-1", 500, b"different")
        self.assertEqual(1, self.calls)

    def test_process_termination_restart(self):
        for stage, expected, expected_count in [
            ("after_reservation", "PENDING_OR_UNKNOWN", 0),
            ("after_backend", "PENDING_OR_UNKNOWN", 1),
            ("after_commit", "RECORDED", 1),
        ]:
            with self.subTest(stage=stage):
                db, pin, counter = (self.root / f"{stage}.sqlite", self.root / f"{stage}.pin", self.root / f"{stage}.count")
                Ledger.initialize(db, "recipient-B", pin)
                args = [sys.executable, str(WORKER), str(db), str(pin), str(counter), stage]
                env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[2] / "src"))
                first = subprocess.run(args, capture_output=True, text=True, env=env)
                self.assertEqual({"after_reservation":71,"after_backend":72,"after_commit":73}[stage], first.returncode, first.stderr)
                recovered = subprocess.run(args, capture_output=True, text=True, env=env)
                self.assertEqual(0, recovered.returncode, recovered.stderr)
                self.assertIn(expected, recovered.stdout)
                count = counter.read_bytes().count(b"DISPATCH\n") if counter.exists() else 0
                self.assertEqual(expected_count, count)
                state = Ledger(db, "recipient-B", pin).get("authenticated-A", "crash-tx")
                self.assertEqual("RESULT_RECORDED" if expected_count and stage=="after_commit" else "PENDING_OR_UNKNOWN", state["state"])
                if stage == "after_commit":
                    self.assertEqual((201, b'{"synthetic":"stub-response"}'), state["result"])
                print(f"CRASH {stage}: initial_exit={first.returncode} restart_exit={recovered.returncode} dispatch_count={count} observed={state['state']}")

    def test_missing_replaced_corrupted_or_wrong_participant(self):
        with self.assertRaises(ContinuityError):
            Ledger(self.root / "missing.sqlite", "recipient-B", self.anchor)
        with self.assertRaises(ContinuityError):
            Ledger(self.db, "wrong-participant", self.anchor)
        replacement = self.root / "replacement.sqlite"
        replacement_pin = self.root / "replacement.pin"
        Ledger.initialize(replacement, "recipient-B", replacement_pin)
        # Simulate stopped service / cold replacement, including stale WAL removal.
        with closing(sqlite3.connect(self.db)) as con, con:
            con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        for suffix in ("-wal", "-shm"):
            (self.root / (self.db.name + suffix)).unlink(missing_ok=True)
        os.replace(replacement, self.db)
        with self.assertRaises(ContinuityError):
            Ledger(self.db, "recipient-B", self.anchor)
        self.db.write_bytes(b"not a sqlite database")
        with self.assertRaises(ContinuityError):
            Ledger(self.db, "recipient-B", self.anchor)
        self.assertEqual(0, self.calls)

    def test_missing_anchor_does_not_bootstrap(self):
        self.anchor.unlink()
        with self.assertRaises(ContinuityError):
            Ledger(self.db, "recipient-B", self.anchor)
        with self.assertRaises(ContinuityError):
            Ledger.initialize(self.db, "recipient-B", self.anchor)


if __name__ == "__main__":
    unittest.main(verbosity=2)
