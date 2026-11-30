"""P-035 D-018: actual mTLS, policy files and SQLite failure boundaries."""
import copy
import io
import sqlite3
import unittest
from contextlib import closing, redirect_stderr
from unittest.mock import patch

from diet_peer.peer import Peer, Handler, json_bytes, parse
import test_peer

BODY, STUB = test_peer.BODY, test_peer.STUB


class AuthorizationFailureTests(unittest.TestCase):
    start = test_peer.PeerTests.start
    setUp = test_peer.PeerTests.setUp
    make = test_peer.PeerTests.make
    install = test_peer.PeerTests.install

    def sender_kinds(self, tx):
        with self.a.ledger._connect() as db:
            return [kind for kind, in db.execute(
                "SELECT kind FROM observations WHERE role='sender' AND tx_id=? ORDER BY id", (tx,))]

    def row(self, tx):
        return self.b.ledger.get(self.a.id, tx)

    def sql(self, statement, params=()):
        with closing(sqlite3.connect(self.b.root / "ledger.sqlite")) as db, db:
            db.execute(statement, params)

    def failed_send(self, raw, status, outcome):
        # Actual client verifies no non-result body or result-evidence headers.
        # Observe the server's reply arguments too, without replacing transport.
        replies = []
        original = Handler.reply

        def capture(handler, code, value, body=b"", evidence=None):
            replies.append((code, value, body, evidence))
            return original(handler, code, value, body, evidence)

        with patch.object(Handler, "reply", capture):
            self.assertEqual((status, outcome, b""), self.a.send(self.b.id, raw, BODY))
        self.assertEqual([(status, outcome, b"", None)], replies)
        tx = parse(raw)["tx_id"]
        if outcome == "unknown":
            self.assertNotIn("PEER_REJECTION", self.sender_kinds(tx))
            self.assertEqual("OUTCOME_UNKNOWN", self.sender_kinds(tx)[-1])
        else:
            self.assertEqual("PEER_REJECTION", self.sender_kinds(tx)[-1])

    def change_at_boundary(self, boundary, change):
        original = self.b.authorize
        count = 0

        def authorize(*args, **kwargs):
            nonlocal count
            count += 1
            if count == boundary:
                change()
            return original(*args, **kwargs)

        return patch.object(self.b, "authorize", side_effect=authorize)

    def test_explicit_policy_denial_at_all_three_boundaries_and_replay(self):
        policy = self.b.root / "policy.json"
        allow = policy.read_bytes()
        deny = json_bytes({"schema": "diet-policy-v1", "recipient_id": self.b.id, "allow": []})
        for boundary in (1, 2, 3):
            with self.subTest(boundary=boundary):
                tx = f"denial-{boundary}"
                raw = self.make(tx)
                before = len(self.stub.calls)
                with self.change_at_boundary(boundary, lambda: policy.write_bytes(deny)):
                    self.failed_send(raw, 403, "denied")
                if boundary < 3:
                    self.assertIsNone(self.row(tx))
                    self.assertEqual(before, len(self.stub.calls))
                else:
                    self.assertEqual((200, STUB), self.row(tx)["result"])
                    self.assertEqual(before + 1, len(self.stub.calls))
                policy.write_bytes(allow)
                self.assertEqual((200, "recorded", STUB), self.a.send(self.b.id, raw, BODY))
                self.assertEqual(before + 1, len(self.stub.calls))
                durable = self.row(tx)
                with self.change_at_boundary(3, lambda: policy.write_bytes(deny)):
                    self.failed_send(raw, 403, "denied")
                self.assertEqual(durable, self.row(tx))
                self.assertEqual(before + 1, len(self.stub.calls))
                policy.write_bytes(allow)
                self.assertEqual((200, "recorded", STUB), self.a.send(self.b.id, raw, BODY))
                self.assertEqual(before + 1, len(self.stub.calls))

    def test_actual_sqlite_lock_initial_authorization(self):
        raw = self.make("locked")
        logs = io.StringIO()
        with closing(sqlite3.connect(self.b.root / "ledger.sqlite")) as blocker:
            blocker.execute("BEGIN IMMEDIATE")
            try:
                with redirect_stderr(logs):
                    self.failed_send(raw, 502, "unknown")
            finally:
                blocker.rollback()
        self.assertIn("stage=initial_authorization error=ContinuityError observation=not_applicable", logs.getvalue())
        self.assertIsNone(self.row("locked"))
        self.assertEqual([], self.stub.calls)
        self.assertEqual((200, "recorded", STUB), self.a.send(self.b.id, raw, BODY))
        self.assertEqual(1, len(self.stub.calls))
        print("P035_AUTH actual SQLite writer lock: initial authorization unavailable, restored dispatch=1")

    def test_actual_reservation_write_failure_before_dispatch(self):
        raw = self.make("reserve-failure")
        self.sql("CREATE TRIGGER reject_reserve BEFORE INSERT ON recipient_transactions BEGIN SELECT RAISE(ABORT,'fault'); END")
        logs = io.StringIO()
        with redirect_stderr(logs):
            self.failed_send(raw, 502, "unknown")
        self.assertIn("stage=reservation error=ContinuityError observation=not_applicable", logs.getvalue())
        self.assertIsNone(self.row("reserve-failure"))
        self.assertEqual([], self.stub.calls)
        self.sql("DROP TRIGGER reject_reserve")
        self.assertEqual((200, "recorded", STUB), self.a.send(self.b.id, raw, BODY))
        self.assertEqual(1, len(self.stub.calls))

    def test_continuity_failure_initial_authorization(self):
        raw = self.make("watermark")
        with self.b.ledger._connect() as db:
            saved = db.execute("SELECT slot,generation,digest,signed FROM peer_trust").fetchone()
        self.sql("DELETE FROM peer_trust")
        logs = io.StringIO()
        with redirect_stderr(logs):
            self.failed_send(raw, 502, "unknown")
        self.assertIn("stage=initial_authorization error=ContinuityError observation=not_applicable", logs.getvalue())
        self.assertIsNone(self.row("watermark"))
        self.assertEqual([], self.stub.calls)
        # Fault-fixture restoration of the exact original watermark, not a runtime recovery mechanism.
        self.sql("INSERT INTO peer_trust VALUES (?,?,?,?)", saved)
        self.assertEqual((200, "recorded", STUB), self.a.send(self.b.id, raw, BODY))
        self.assertEqual(1, len(self.stub.calls))

    def test_malformed_policy_after_validation_fresh_and_cached(self):
        policy = self.b.root / "policy.json"
        saved = policy.read_bytes()
        raw = self.make("post-validation")
        logs = io.StringIO()
        with redirect_stderr(logs), self.change_at_boundary(2, lambda: policy.write_bytes(b"{")):
            self.failed_send(raw, 502, "unknown")
        self.assertIn("stage=post_validation_authorization error=JSONDecodeError observation=not_applicable", logs.getvalue())
        self.assertIsNone(self.row("post-validation"))
        self.assertEqual([], self.stub.calls)
        policy.write_bytes(saved)
        self.assertEqual((200, "recorded", STUB), self.a.send(self.b.id, raw, BODY))
        durable = self.row("post-validation")
        with self.change_at_boundary(2, lambda: policy.unlink()):
            self.failed_send(raw, 502, "unknown")
        after = self.row("post-validation")
        self.assertEqual(durable["result"], after["result"])
        self.assertEqual(durable["observations"], after["observations"][:-1])
        self.assertEqual("LOCAL_FAILURE", after["observations"][-1][0])
        self.assertEqual({"stage": "post_validation_authorization", "error_type": "FileNotFoundError",
                          "result_committed": True}, parse(after["observations"][-1][1]))
        policy.write_bytes(saved)
        self.assertEqual((200, "recorded", STUB), self.a.send(self.b.id, raw, BODY))
        self.assertEqual(1, len(self.stub.calls))

    def test_actual_watermark_write_failure_at_new_and_cached_release(self):
        raw = self.make("release")
        self.sql("CREATE TRIGGER reject_watermark BEFORE UPDATE ON peer_trust BEGIN SELECT RAISE(ABORT,'fault'); END")
        # Trigger only fires when release authorization attempts to accept a newer snapshot.
        higher = copy.deepcopy(self.directory)
        higher["generation"] += 1
        with self.change_at_boundary(3, lambda: self.install(self.b, higher)):
            self.failed_send(raw, 502, "unknown")
        durable = self.row("release")
        self.assertEqual((200, STUB), durable["result"])
        self.assertEqual(["RESERVED", "AUTHORIZED", "BACKEND_METADATA", "RESULT_RECORDED", "LOCAL_FAILURE"],
                         [kind for kind, _ in durable["observations"]])
        self.assertEqual({"stage": "release_authorization", "error_type": "ContinuityError",
                          "result_committed": True}, parse(durable["observations"][-1][1]))
        self.sql("DROP TRIGGER reject_watermark")
        self.server.peer = self.b = Peer(self.b.root)
        self.assertEqual((200, "recorded", STUB), self.a.send(self.b.id, raw, BODY))
        # Fail during cached release with actual unusable policy state.
        policy = self.b.root / "policy.json"
        saved = policy.read_bytes()
        with self.change_at_boundary(3, lambda: policy.write_bytes(b"{}")):
            self.failed_send(raw, 502, "unknown")
        after = self.row("release")
        self.assertEqual(durable["result"], after["result"])
        self.assertEqual(durable["observations"], after["observations"][:-1])
        self.assertEqual("LOCAL_FAILURE", after["observations"][-1][0])
        self.assertEqual("release_authorization", parse(after["observations"][-1][1])["stage"])
        policy.write_bytes(saved)
        self.assertEqual((200, "recorded", STUB), self.a.send(self.b.id, raw, BODY))
        self.assertEqual(1, len(self.stub.calls))
        print("P035_AUTH actual watermark UPDATE failure: committed result and original receipt preserved, restored replay dispatch=1")

    def test_persistence_failure_while_recording_release_failure(self):
        raw = self.make("cannot-log")
        self.assertEqual((200, "recorded", STUB), self.a.send(self.b.id, raw, BODY))
        durable = self.row("cannot-log")
        policy = self.b.root / "policy.json"
        saved = policy.read_bytes()
        self.sql("CREATE TRIGGER reject_log BEFORE INSERT ON observations WHEN NEW.kind='LOCAL_FAILURE' BEGIN SELECT RAISE(ABORT,'fault'); END")
        logs = io.StringIO()
        with redirect_stderr(logs), self.change_at_boundary(3, lambda: policy.unlink()):
            self.failed_send(raw, 502, "unknown")
        self.assertIn("stage=release_authorization error=FileNotFoundError observation=unavailable", logs.getvalue())
        self.assertEqual(durable, self.row("cannot-log"))
        policy.write_bytes(saved)
        self.sql("DROP TRIGGER reject_log")
        self.assertEqual((200, "recorded", STUB), self.a.send(self.b.id, raw, BODY))
        self.assertEqual(1, len(self.stub.calls))

    def test_known_pre_dispatch_observation_write_failure_not_signed_unknown(self):
        raw = self.make("pre-dispatch")
        self.sql("CREATE TRIGGER reject_authorized BEFORE INSERT ON observations WHEN NEW.kind='AUTHORIZED' BEGIN SELECT RAISE(ABORT,'fault'); END")
        self.failed_send(raw, 502, "unknown")
        row = self.row("pre-dispatch")
        self.assertIsNone(row["result"])
        self.assertEqual(["RESERVED", "LOCAL_FAILURE"], [kind for kind, _ in row["observations"]])
        self.assertEqual({"stage": "authorized_observation", "error_type": "ContinuityError",
                          "result_committed": False}, parse(row["observations"][-1][1]))
        self.assertEqual([], self.stub.calls)
        self.sql("DROP TRIGGER reject_authorized")
        self.assertEqual((409, "pending", b""), self.a.send(self.b.id, raw, BODY))
        self.assertEqual([], self.stub.calls)
