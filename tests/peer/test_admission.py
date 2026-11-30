"""Deterministic admission expiry, actual mTLS and counting backend only."""
import copy
import unittest
from datetime import timedelta
from contextlib import contextmanager
from unittest.mock import patch

from diet_ledger import CollisionError
from diet_peer.peer import instant, json_bytes, parse, stamp
import test_peer

BODY, STUB = test_peer.BODY, test_peer.STUB


class AdmissionTests(unittest.TestCase):
    # Reuse the existing real-TLS fixture without inheriting its test methods.
    start = test_peer.PeerTests.start
    setUp = test_peer.PeerTests.setUp
    make = test_peer.PeerTests.make
    raw = test_peer.PeerTests.raw
    install = test_peer.PeerTests.install

    def test_expired_exact_result_retrievable_but_current_policy_and_trust_apply(self):
        start = instant(self.directory["valid_from"])
        with patch("diet_peer.peer.utc", return_value=start):
            raw = self.make("completed")
            self.assertEqual((200, "recorded", STUB), self.a.send(self.b.id, raw, BODY))
        # At the exclusive admission deadline, the still-valid directory and
        # certificates permit an exact retry. No wall-clock sleep is involved.
        with patch("diet_peer.peer.utc", return_value=start + timedelta(minutes=15)), \
             patch("diet_peer.peer.receipt_evaluation_time", return_value=start + timedelta(minutes=15)):
            with self.subTest(path="recipient"):
                self.assertEqual((200, "recorded", STUB), self.raw(raw))
            with self.subTest(path="sender"):
                self.assertEqual((200, "recorded", STUB), self.a.send(self.b.id, raw, BODY))
            self.assertEqual(1, len(self.stub.calls))
            self.assertEqual((200, STUB), self.b.ledger.get(self.a.id, "completed")["result"])
            policy = self.b.root / "policy.json"
            original = policy.read_bytes()
            policy.write_bytes(json_bytes({"schema": "diet-policy-v1", "recipient_id": self.b.id, "allow": []}))
            self.assertEqual((403, "denied", b""), self.a.send(self.b.id, raw, BODY))
            policy.write_bytes(original)
            withdrawn = copy.deepcopy(self.directory)
            withdrawn["generation"] += 1
            withdrawn["members"] = [m for m in withdrawn["members"] if m["participant_id"] != self.a.id]
            self.install(self.b, withdrawn)
            self.assertEqual((403, "denied", b""), self.a.send(self.b.id, raw, BODY))
            self.assertEqual(1, len(self.stub.calls))
        print("EXPIRED_RECORDED: exact result retrieved at deadline; policy and directory withdrawal deny; stub calls=1", flush=True)

    def test_expired_new_and_pending_and_collision_do_not_dispatch(self):
        start = instant(self.directory["valid_from"])
        with patch("diet_peer.peer.utc", return_value=start):
            pending = self.make("pending")
            new = self.make("never-admitted")
            done = self.make("completed")
            self.stub.drop = True
            self.assertEqual((502, "unknown", b""), self.a.send(self.b.id, pending, BODY))
            self.stub.drop = False
            self.assertEqual((200, "recorded", STUB), self.a.send(self.b.id, done, BODY))
        with patch("diet_peer.peer.utc", return_value=start + timedelta(minutes=16)):
            self.assertEqual((400, "invalid", b""), self.a.send(self.b.id, new, BODY))
            self.assertEqual((400, "invalid", b""), self.raw(new))
            self.assertIsNone(self.b.ledger.get(self.a.id, "never-admitted"))
            self.assertEqual((409, "pending", b""), self.a.send(self.b.id, pending, BODY))
            self.assertEqual((409, "pending", b""), self.raw(pending))
            for raw in (pending, done):
                changed = parse(raw)
                changed["admit_until"] = stamp(start + timedelta(minutes=14))
                altered = json_bytes(changed)
                self.assertEqual((409, "collision", b""), self.raw(altered))
                with self.assertRaises(CollisionError):
                    self.a.send(self.b.id, altered, BODY)
                changed_body = BODY.replace(b"synthetic-1", b"synthetic-2")
                self.assertEqual((400, "invalid", b""), self.raw(raw, changed_body))
            p = self.b.ledger.get(self.a.id, "pending")
            self.assertEqual("PENDING_OR_UNKNOWN", p["state"])
            self.assertIsNone(p["result"])
            self.assertEqual(["RESERVED", "AUTHORIZED", "OUTCOME_UNKNOWN"], [x[0] for x in p["observations"]])
            self.assertEqual((200, STUB), self.b.ledger.get(self.a.id, "completed")["result"])
            self.assertEqual(2, len(self.stub.calls))
        print("EXPIRED_NEW_PENDING_COLLISION: no new reservation or redispatch; total stub calls=2 (one pending, one completed)", flush=True)

    def test_deadline_crossed_before_reservation_is_rejected(self):
        start = instant(self.directory["valid_from"])
        original = self.b.ledger.reserve
        with patch("diet_peer.peer.utc", return_value=start) as clock:
            raw = self.make("crossed")

            def advance_at_reservation(*args, **kwargs):
                original_write = self.b.ledger._write

                @contextmanager
                def after_lock():
                    with original_write() as db:
                        self.assertTrue(db.in_transaction)
                        clock.return_value = start + timedelta(minutes=15)
                        yield db

                with patch.object(self.b.ledger, "_write", after_lock):
                    return original(*args, **kwargs)

            with patch.object(self.b.ledger, "reserve", side_effect=advance_at_reservation):
                self.assertEqual((400, "invalid", b""), self.a.send(self.b.id, raw, BODY))
            self.assertIsNone(self.b.ledger.get(self.a.id, "crossed"))
            self.assertEqual([], self.stub.calls)
        print("ADMISSION_BOUNDARY: expired after reservation write lock acquired; no row; stub calls=0", flush=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
