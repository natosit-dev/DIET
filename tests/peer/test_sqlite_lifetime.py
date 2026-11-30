"""Direct SQLite connection ownership regression (no GC or warning dependency)."""
import sqlite3
import tempfile
import traceback
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from diet_ledger import Ledger, CollisionError, ContinuityError
from diet_peer.provision import provision
import run_reference
import test_receipts


class ConnectionOwnershipTests(unittest.TestCase):
    @contextmanager
    def connections_closed(self):
        # All exercised paths are synchronous, on this thread. Hold real
        # connections strongly until after the owner returns: GC cannot make
        # an unclosed connection appear to pass. Do not change SQLite options.
        original = sqlite3.connect
        allocated = []

        def capture(*args, **kwargs):
            db = original(*args, **kwargs)
            stack = traceback.extract_stack()[:-1]
            site = next((f for f in reversed(stack) if Path(f.filename).name in
                         {"ledger.py", "test_receipts.py", "run_reference.py", "test_sqlite_lifetime.py"}), stack[-1])
            allocated.append((db, f"{Path(site.filename).name}:{site.lineno}"))
            return db

        try:
            with patch.object(sqlite3, "connect", side_effect=capture):
                yield
            self.assertTrue(allocated, "ownership test did not exercise a real allocation")
            unclosed = []
            for db, site in allocated:
                try:
                    db.execute("SELECT 1")
                except sqlite3.ProgrammingError as exc:
                    self.assertIn("closed database", str(exc), site)
                else:
                    unclosed.append(site)
            self.assertEqual([], unclosed, "owner returned with a usable SQLite connection")
            print(f"SQLITE_CLOSURE: {len(allocated)} actual connections closed before owner return", flush=True)
        finally:
            # Test instrumentation only: release strong references and clean up
            # even in the negative control. This happens AFTER closure checks.
            for db, _ in allocated:
                db.close()

    def test_receipt_fault_fixture_owners_close(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ledger = Ledger.initialize(root / "ledger.sqlite", "recipient-B", root / "ledger.pin")
            peer = SimpleNamespace(root=root)
            with self.subTest(owner="trigger"):
                with self.connections_closed():
                    test_receipts.ReceiptTests.trigger(self, peer, "RESULT_RECORDED")
            with ledger._connect() as db:
                self.assertIsNotNone(db.execute("SELECT name FROM sqlite_master WHERE name='reject_evidence'").fetchone())
            with self.subTest(owner="drop_trigger"):
                with self.connections_closed():
                    test_receipts.ReceiptTests.drop_trigger(self, peer)
            with ledger._connect() as db:
                self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='reject_evidence'").fetchone())

    def test_reference_summary_owners_close_on_success_and_error(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "provisioned"
            provision(root, "https://localhost:8441", "https://localhost:8442", "http://localhost:8081")
            for role, participant in (("sender", "sender-A"), ("recipient", "recipient-B")):
                with self.subTest(owner=role):
                    with self.connections_closed():
                        summary = run_reference.ledger_summary(root / participant / "ledger.sqlite", role)
                        self.assertEqual([], summary["rows"])
                        self.assertEqual([], summary["events"])
                        self.assertEqual(1, summary["trust"][0])
            # An initialized bare ledger has no peer_trust table. Query error
            # must leave the read-only connection closed too.
            db_path, pin = root / "bare.sqlite", root / "bare.pin"
            Ledger.initialize(db_path, "recipient-B", pin)
            with self.subTest(owner="query_error"):
                with self.connections_closed():
                    with self.assertRaisesRegex(sqlite3.OperationalError, "no such table: peer_trust"):
                        run_reference.ledger_summary(db_path, "recipient")

    def test_ledger_owners_close_normal_rollback_and_commit_failure(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with self.connections_closed():
                ledger = Ledger.initialize(root / "ledger.sqlite", "recipient-B", root / "ledger.pin")
                ledger.record_sender_intent("outgoing", "sender-A", b"outgoing")
                self.assertEqual(("NEW", None), ledger.reserve("sender-A", "done", b"request"))
                ledger.record_result("sender-A", "done", 200, b"result", result_details=b"opaque-evidence")
                self.assertEqual((200, b"result"), ledger.get("sender-A", "done")["result"])
                with self.assertRaises(CollisionError):
                    ledger.reserve("sender-A", "done", b"collision")
                with self.assertRaisesRegex(RuntimeError, "injected rollback"):
                    with ledger._write() as db:
                        db.execute("CREATE TABLE rollback_probe (id INTEGER)")
                        raise RuntimeError("injected rollback")
                with ledger._connect() as db:
                    self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='rollback_probe'").fetchone())
                with patch.object(Ledger, "_configure", side_effect=sqlite3.OperationalError("injected configure failure")):
                    with self.assertRaisesRegex(ContinuityError, "injected configure failure"):
                        with ledger._connect():
                            self.fail("configuration failure yielded a connection")
                ledger.reserve("sender-A", "failed-commit", b"request")
                with ledger._write() as db:
                    db.execute("CREATE TABLE fault_parent (id INTEGER PRIMARY KEY)")
                    db.execute("CREATE TABLE fault_child (id INTEGER REFERENCES fault_parent(id) DEFERRABLE INITIALLY DEFERRED)")
                    db.execute("CREATE TRIGGER reject_commit AFTER INSERT ON observations WHEN NEW.kind='RESULT_RECORDED' BEGIN INSERT INTO fault_child VALUES (1); END")
                with self.assertRaisesRegex(ContinuityError, "FOREIGN KEY constraint failed"):
                    ledger.record_result("sender-A", "failed-commit", 200, b"result", result_details=b"opaque-evidence")
                row = ledger.get("sender-A", "failed-commit")
                self.assertEqual("PENDING_OR_UNKNOWN", row["state"])
                self.assertIsNone(row["result"])
                self.assertEqual(["RESERVED"], [kind for kind, _ in row["observations"]])
                with ledger._connect() as db:
                    self.assertEqual([], db.execute("SELECT * FROM fault_child").fetchall())


if __name__ == "__main__":
    unittest.main(verbosity=2)
