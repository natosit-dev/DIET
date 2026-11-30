"""P-023: actual participant receipts; real TLS, SQLite, independent verifier, counting stub."""
import copy
import http.client
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import unittest
from contextlib import closing
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import jwt
from diet_ledger import ContinuityError
from diet_ledger.ledger import digest
from diet_peer.export import export_public
from diet_peer.peer import Handler, Peer, Reject, b64, instant, json_bytes, parse, stamp, unb64
import test_peer

BODY, STUB = test_peer.BODY, test_peer.STUB


class ReceiptTests(unittest.TestCase):
    start = test_peer.PeerTests.start
    setUp = test_peer.PeerTests.setUp
    make = test_peer.PeerTests.make
    raw = test_peer.PeerTests.raw
    install = test_peer.PeerTests.install

    def sender_events(self, tx):
        with self.a.ledger._connect() as db:
            return [(kind, parse(details) if details else {}) for kind, details in
                    db.execute("SELECT kind,details FROM observations WHERE role='sender' AND tx_id=? ORDER BY id", (tx,))]

    def recipient_result(self, tx):
        row = self.b.ledger.get(self.a.id, tx)
        records = [parse(details) for kind, details in row["observations"] if kind == "RESULT_RECORDED"]
        self.assertEqual(1, len(records))
        return records[0]

    def assert_pending(self, tx):
        row = self.b.ledger.get(self.a.id, tx)
        self.assertEqual("PENDING_OR_UNKNOWN", row["state"])
        self.assertIsNone(row["result"])
        self.assertNotIn("RESULT_RECORDED", [k for k, _ in row["observations"]])
        return row

    def trigger(self, peer, kind):
        # Exact deterministic SQLite failure after the result UPDATE (recipient)
        # or at a designated sender evidence INSERT. No probabilistic timing.
        self.assertIn(kind, {"RESULT_RECORDED", "RECIPIENT_RECEIPT_VALIDATED", "RESULT_OBSERVED"})
        with closing(sqlite3.connect(peer.root / "ledger.sqlite")) as db, db:
            db.execute(f"CREATE TRIGGER reject_evidence BEFORE INSERT ON observations WHEN NEW.kind='{kind}' BEGIN SELECT RAISE(ABORT,'injected evidence failure'); END")

    def drop_trigger(self, peer):
        with closing(sqlite3.connect(peer.root / "ledger.sqlite")) as db, db:
            db.execute("DROP TRIGGER reject_evidence")

    def exports(self, tx):
        a_out, b_out = self.root / "public-a", self.root / "public-b"
        a = export_public(self.a.root, "sender", self.b.id, tx, a_out)
        b = export_public(self.b.root, "recipient", self.a.id, tx, b_out)
        for path, manifest in ((a_out, a), (b_out, b)):
            self.assertEqual(set(manifest["artifacts"]) | {"manifest.json"}, {p.name for p in path.iterdir()})
            for name, h in manifest["artifacts"].items():
                raw = (path / name).read_bytes()
                self.assertEqual(h, digest(raw))
                self.assertNotIn(b"PRIVATE KEY", raw)
                self.assertNotIn(STUB, raw)
        return a_out, a, b_out, b

    def verify_cli(self, tx, directory, tokens, expected_result, report_path=None):
        # The expected transaction comes from the test, not the exported
        # manifest; the issuer key is independently configured before exchange.
        expectation = self.root / "expected.json"
        expectation.write_bytes(json_bytes({"tx_id": tx, "sender_id": self.a.id,
                                           "recipient_id": self.b.id, "operation": "crd-encounter-start-v1"}))
        proc = subprocess.run([sys.executable, "-m", "diet_verify.verify", "--issuer-key",
                               str(self.a.root / "directory.pub.pem"), "--issuer-id", "diet-test-directory",
                               "--issuer-kid", "diet-test-directory", "--expected", str(expectation),
                               str(directory), *map(str, tokens)], capture_output=True, timeout=15)
        self.assertEqual(0 if expected_result == "MATCH" else 1, proc.returncode, proc.stderr.decode("utf-8", "replace") + proc.stdout.decode("utf-8", "replace"))
        if report_path is not None:
            report_path.write_bytes(proc.stdout)
        result = json.loads(proc.stdout)
        self.assertEqual(expected_result, result["classification"], result)
        print(f"INDEPENDENT_VERIFIER: {tx} {expected_result} exit={proc.returncode}", flush=True)
        return result

    def test_actual_receipts_export_and_replay(self):
        raw = self.make("actual")
        shutil.rmtree(self.authority)
        original_sign = self.a.sign_receipt
        signed = []

        def check_durable_before_sign(request, response, phase, snapshot, policy=None):
            if phase == "sender_observed":
                last_kind, details = self.sender_events("actual")[-1]
                self.assertEqual("RECIPIENT_RECEIPT_VALIDATED", last_kind)
                self.assertEqual(response, unb64(details["evidence"]["response_descriptor"]))
                self.assertEqual(self.recipient_result("actual")["receipt"], details["evidence"]["receipt"])
                signed.append(phase)
            return original_sign(request, response, phase, snapshot, policy)

        with patch.object(self.a, "sign_receipt", side_effect=check_durable_before_sign):
            self.assertEqual((200, "recorded", STUB), self.a.send(self.b.id, raw, BODY))
            original = self.recipient_result("actual")
            self.assertEqual((200, "recorded", STUB), self.a.send(self.b.id, raw, BODY))
        self.assertEqual(["sender_observed", "sender_observed"], signed)
        self.assertEqual(original, self.recipient_result("actual"))
        self.assertEqual(1, len(self.stub.calls))
        response = unb64(original["response_descriptor"])
        self.assertEqual({"schema": "diet-response-v1", "request_digest": digest(raw), "status": 200,
                          "content_type": "application/json", "content_encoding": "identity",
                          "body_sha256": digest(STUB)}, parse(response))
        # Export must use archived policy bytes even after local policy changes.
        saved_policy = (self.b.root / "policy.json").read_bytes()
        (self.b.root / "policy.json").write_bytes(json_bytes({"schema": "diet-policy-v1", "recipient_id": self.b.id, "allow": []}))
        self.assertEqual((403, "denied", b""), self.a.send(self.b.id, raw, BODY))
        a_out, a, b_out, b = self.exports("actual")
        a_result = next(x for x in a["observations"] if x["kind"] == "RESULT_OBSERVED")
        b_result = next(x for x in b["observations"] if x["kind"] == "RESULT_RECORDED")
        self.assertEqual((b_out / b_result["policy"]).read_bytes(), saved_policy)
        self.assertEqual(raw, (a_out / a["request_descriptor"]).read_bytes())
        self.assertEqual(response, (a_out / a_result["response_descriptor"]).read_bytes())
        self.assertEqual(response, (b_out / b_result["response_descriptor"]).read_bytes())
        report_path = self.root / "independent-verifier.json"
        result = self.verify_cli("actual", b_out / b_result["directory"],
                                 [a_out / a_result["receipt"], b_out / b_result["receipt"]], "MATCH", report_path)
        self.assertTrue(result["expected_operation_advertised_by_both"])
        self.assertEqual({digest(response)}, {x["response_digest"] for x in result["records"]})
        # Optional public-only evidence retention for independent examination.
        # No participant directory, private key, SQLite DB, or clinical body is copied.
        output = os.environ.get("DIET_P023_PUBLIC_DIR")
        if output:
            public = Path(output)
            public.mkdir(mode=0o700, parents=True)
            shutil.copytree(a_out, public / "sender")
            shutil.copytree(b_out, public / "recipient")
            shutil.copyfile(self.a.root / "directory.pub.pem", public / "issuer.pem")
            shutil.copyfile(self.root / "expected.json", public / "expected.json")
            shutil.copyfile(report_path, public / "independent-verifier.json")
            print("PUBLIC_EXPORT: exact participant receipts, directory, policy and descriptors retained; no private state", flush=True)
        print("ACTUAL_RECEIPTS: 2 sender signatures after durable validation, one immutable recipient result, one backend POST", flush=True)

    def test_recipient_signing_failure_preserves_pending(self):
        raw = self.make("sign-failure")
        with patch.object(self.b, "sign_receipt", side_effect=RuntimeError("injected signing failure")):
            self.assertEqual((502, "unknown", b""), self.a.send(self.b.id, raw, BODY))
        row = self.assert_pending("sign-failure")
        unknown = parse(row["observations"][-1][1])
        self.assertEqual("OUTCOME_UNKNOWN", row["observations"][-1][0])
        self.assertEqual("RuntimeError", unknown["receipt_error"])
        self.assertNotIn("receipt", unknown)
        self.server.peer = Peer(self.b.root)
        self.assertEqual((409, "pending", b""), self.a.send(self.b.id, raw, BODY))
        self.assertEqual(1, len(self.stub.calls))
        print("RECIPIENT_SIGN_FAILURE: pending, unsigned uncertainty explicitly labeled; no redispatch", flush=True)

    def test_recipient_result_and_receipt_persistence_are_atomic(self):
        raw = self.make("atomic-failure")
        self.trigger(self.b, "RESULT_RECORDED")
        self.assertEqual((502, "unknown", b""), self.a.send(self.b.id, raw, BODY))
        row = self.assert_pending("atomic-failure")
        unknown = parse(row["observations"][-1][1])
        self.assertIn("receipt", unknown)
        self.assertNotIn("response_descriptor", unknown)
        self.drop_trigger(self.b)
        self.server.peer = Peer(self.b.root)
        self.assertEqual((409, "pending", b""), self.a.send(self.b.id, raw, BODY))
        self.assertEqual(1, len(self.stub.calls))
        print("ATOMIC_RESULT_FAILURE: evidence INSERT abort rolled back result UPDATE; no redispatch", flush=True)

    def test_sender_must_persist_validated_receipt_before_signing(self):
        raw = self.make("sender-persist")
        self.trigger(self.a, "RECIPIENT_RECEIPT_VALIDATED")
        with patch.object(self.a, "sign_receipt", wraps=self.a.sign_receipt) as sign:
            with self.assertRaises(ContinuityError):
                self.a.send(self.b.id, raw, BODY)
            self.assertNotIn("sender_observed", [call.args[2] for call in sign.call_args_list])
        self.assertEqual(["INTENT", "OUTCOME_UNKNOWN"], [k for k, _ in self.sender_events("sender-persist")])
        evidence = self.recipient_result("sender-persist")
        self.drop_trigger(self.a)
        self.assertEqual((200, "recorded", STUB), self.a.send(self.b.id, raw, BODY))
        self.assertEqual(evidence, self.recipient_result("sender-persist"))
        self.assertEqual(1, len(self.stub.calls))
        print("SENDER_VALIDATION_PERSIST_FAILURE: no sender result signature before durable receipt", flush=True)

    def test_sender_signing_failure_does_not_fabricate_unknown_or_success(self):
        raw = self.make("sender-sign")
        with patch.object(self.a, "sign_receipt", side_effect=RuntimeError("injected sender signing failure")):
            with self.assertRaises(RuntimeError):
                self.a.send(self.b.id, raw, BODY)
        self.assertEqual(["INTENT", "RECIPIENT_RECEIPT_VALIDATED", "EVIDENCE_FAILURE"],
                         [k for k, _ in self.sender_events("sender-sign")])
        self.assertEqual((200, "recorded", STUB), self.a.send(self.b.id, raw, BODY))
        self.assertEqual(1, len(self.stub.calls))

    def test_sender_signed_observation_persistence_failure(self):
        raw = self.make("sender-observe")
        self.trigger(self.a, "RESULT_OBSERVED")
        with self.assertRaises(ContinuityError):
            self.a.send(self.b.id, raw, BODY)
        self.assertEqual(["INTENT", "RECIPIENT_RECEIPT_VALIDATED", "EVIDENCE_FAILURE"],
                         [k for k, _ in self.sender_events("sender-observe")])
        self.drop_trigger(self.a)
        self.assertEqual((200, "recorded", STUB), self.a.send(self.b.id, raw, BODY))
        self.assertEqual(1, len(self.stub.calls))

    def test_missing_and_altered_receipts_and_commitments(self):
        raw = self.make("wire")
        original_reply = Handler.reply

        def missing(handler, status, outcome, body=b"", evidence=None):
            return original_reply(handler, status, outcome, body)

        with patch.object(Handler, "reply", missing):
            with self.assertRaises(Reject):
                self.a.send(self.b.id, raw, BODY)
        durable = self.recipient_result("wire")

        def altered(handler, status, outcome, body=b"", evidence=None):
            evidence = dict(evidence)
            parts = evidence["receipt"].split(".")
            parts[2] = ("A" if parts[2][0] != "A" else "B") + parts[2][1:]
            evidence["receipt"] = ".".join(parts)
            return original_reply(handler, status, outcome, body, evidence)

        with patch.object(Handler, "reply", altered):
            with self.assertRaises((Reject, jwt.PyJWTError)):
                self.a.send(self.b.id, raw, BODY)

        def altered_body(handler, status, outcome, body=b"", evidence=None):
            return original_reply(handler, status, outcome, body + b"altered", evidence)

        with patch.object(Handler, "reply", altered_body):
            with self.assertRaises(Reject):
                self.a.send(self.b.id, raw, BODY)

        def altered_status(handler, status, outcome, body=b"", evidence=None):
            return original_reply(handler, 201, outcome, body, evidence)

        with patch.object(Handler, "reply", altered_status):
            with self.assertRaises(Reject):
                self.a.send(self.b.id, raw, BODY)
        def altered_metadata(handler, status, outcome, body=b"", evidence=None):
            evidence = dict(evidence)
            descriptor = parse(unb64(evidence["response_descriptor"]))
            descriptor["content_type"] = "text/plain"
            evidence["response_descriptor"] = b64(json_bytes(descriptor))
            return original_reply(handler, status, outcome, body, evidence)

        with patch.object(Handler, "reply", altered_metadata):
            with self.assertRaises(Reject):
                self.a.send(self.b.id, raw, BODY)
        self.assertEqual(["INTENT"] + ["OUTCOME_UNKNOWN"] * 5, [k for k, _ in self.sender_events("wire")])
        self.assertEqual(durable, self.recipient_result("wire"))
        self.assertEqual((200, "recorded", STUB), self.a.send(self.b.id, raw, BODY))
        self.assertEqual(1, len(self.stub.calls))
        print("WIRE_EVIDENCE_FAILURE: missing/altered signature, body and status refused; original receipt survives", flush=True)

    def test_interrupted_delivery_preserves_signed_uncertainty_and_original_receipt(self):
        raw = self.make("interrupted")
        original_reply = Handler.reply

        def interrupted(handler, status, outcome, body=b"", evidence=None):
            if outcome != "recorded":
                return original_reply(handler, status, outcome, body, evidence)
            original_write = handler.wfile.write
            writes = 0

            def partial(data):
                nonlocal writes
                writes += 1
                if writes == 2:
                    original_write(data[:len(data) // 2])
                    handler.connection.shutdown(socket.SHUT_RDWR)
                    return len(data) // 2
                return original_write(data)

            with patch.object(handler.wfile, "write", side_effect=partial):
                return original_reply(handler, status, outcome, body, evidence)

        with patch.object(Handler, "reply", interrupted):
            with self.assertRaises((Reject, OSError, http.client.HTTPException)):
                self.a.send(self.b.id, raw, BODY)
        self.assertEqual(["INTENT", "OUTCOME_UNKNOWN"], [k for k, _ in self.sender_events("interrupted")])
        unknown = self.sender_events("interrupted")[-1][1]["receipt"]
        durable = self.recipient_result("interrupted")
        self.server.peer = Peer(self.b.root)
        with patch("diet_peer.peer.utc", return_value=instant(self.directory["valid_from"]) + timedelta(minutes=16)), \
             patch("diet_peer.peer.receipt_evaluation_time", return_value=instant(self.directory["valid_from"]) + timedelta(minutes=16)):
            self.assertEqual((200, "recorded", STUB), self.a.send(self.b.id, raw, BODY))
        self.assertEqual(durable, self.recipient_result("interrupted"))
        self.assertEqual(unknown, self.sender_events("interrupted")[1][1]["receipt"])
        self.assertEqual(1, len(self.stub.calls))
        a_out, a, b_out, b = self.exports("interrupted")
        a_unknown = next(x for x in a["observations"] if x["kind"] == "OUTCOME_UNKNOWN")
        a_result = next(x for x in a["observations"] if x["kind"] == "RESULT_OBSERVED")
        b_result = next(x for x in b["observations"] if x["kind"] == "RESULT_RECORDED")
        self.verify_cli("interrupted", b_out / b_result["directory"],
                        [a_out / a_unknown["receipt"], b_out / b_result["receipt"]], "INCOMPLETE")
        # Replay was simulated 16 minutes ahead of the actual CLI clock.
        # Real CLI must reject that future assertion; historical evaluation at
        # the independently selected later time must still match.
        self.verify_cli("interrupted", b_out / b_result["directory"],
                        [a_out / a_unknown["receipt"], a_out / a_result["receipt"], b_out / b_result["receipt"]], "INVALID")
        from diet_verify import verify as verifier
        evaluation = instant(self.directory["valid_from"]) + timedelta(minutes=16)
        report = verifier.verify((b_out / b_result["directory"]).read_bytes(),
                                 verifier.public_key((self.a.root / "directory.pub.pem").read_bytes()),
                                 "diet-test-directory", "diet-test-directory",
                                 {"tx_id": "interrupted", "sender_id": self.a.id, "recipient_id": self.b.id,
                                  "operation": "crd-encounter-start-v1"},
                                 [(a_out / a_unknown["receipt"]).read_bytes(),
                                  (a_out / a_result["receipt"]).read_bytes(),
                                  (b_out / b_result["receipt"]).read_bytes()], evaluation)
        self.assertEqual("MATCH", report["classification"], report)
        print("INTERRUPTED_RESPONSE: signed unknown retained, expired exact replay reconciles, no second POST", flush=True)

    def test_historical_replay_across_directory_generation(self):
        raw = self.make("rotation")
        self.assertEqual((200, "recorded", STUB), self.a.send(self.b.id, raw, BODY))
        durable = self.recipient_result("rotation")
        current = copy.deepcopy(self.directory)
        current["generation"] += 1
        after_expiry = instant(self.directory["valid_until"]) + timedelta(seconds=1)
        current["valid_from"], current["valid_until"] = stamp(after_expiry), stamp(after_expiry + timedelta(hours=1))
        self.install(self.a, current)
        # Same exact signed generation at both parties, not separately re-signed.
        (self.b.root / "directory.jws").write_bytes((self.a.root / "directory.jws").read_bytes())
        with patch("diet_peer.peer.utc", return_value=after_expiry), \
             patch("diet_peer.peer.receipt_evaluation_time", return_value=after_expiry):
            self.assertEqual((200, "recorded", STUB), self.a.send(self.b.id, raw, BODY))
        self.assertEqual(durable, self.recipient_result("rotation"))
        self.assertEqual(1, len(self.stub.calls))
        a_out, a, b_out, b = self.exports("rotation")
        signed = [x for x in a["observations"] if x["kind"] == "RESULT_OBSERVED"]
        b_result = next(x for x in b["observations"] if x["kind"] == "RESULT_RECORDED")
        self.assertNotEqual(signed[0]["directory"], signed[1]["directory"])
        self.assertEqual(signed[0]["directory"], b_result["directory"])
        self.verify_cli("rotation", b_out / b_result["directory"],
                        [a_out / signed[0]["receipt"], b_out / b_result["receipt"]], "MATCH")
        self.verify_cli("rotation", b_out / b_result["directory"],
                        [a_out / signed[1]["receipt"], b_out / b_result["receipt"]], "UNVERIFIED")

    def test_backward_clock_adjustment_recorded_result(self):
        start = instant(self.directory["valid_from"])
        first = start + timedelta(seconds=30)
        raw = self.make("clock-back")
        # The fixture uses separate receipt evaluation and participant clocks.
        with patch("diet_peer.peer.utc", return_value=first), patch("diet_peer.peer.receipt_evaluation_time", return_value=first):
            self.assertEqual((200, "recorded", STUB), self.a.send(self.b.id, raw, BODY))
        durable = self.recipient_result("clock-back")
        for seconds, expected in [(6, (502, "unknown", b"")), (5, (200, "recorded", STUB)), (0, (200, "recorded", STUB))]:
            with self.subTest(backward_seconds=seconds):
                now = first - timedelta(seconds=seconds)
                with patch("diet_peer.peer.utc", return_value=now), patch("diet_peer.peer.receipt_evaluation_time", return_value=now):
                    self.assertEqual(expected, self.a.send(self.b.id, raw, BODY))
                self.assertEqual(durable, self.recipient_result("clock-back"))
                self.assertEqual(1, len(self.stub.calls))
        print("P035_CLOCK backward adjustment: 6s withheld, 5s inclusive replay, original receipt preserved, dispatch=1")

    def test_legacy_unsigned_result_is_not_retroactively_signed(self):
        raw = self.make("legacy")
        self.b.ledger.reserve(self.a.id, "legacy", raw)
        self.b.ledger.record_result(self.a.id, "legacy", 200, STUB)
        self.assertEqual((502, "unknown", b""), self.a.send(self.b.id, raw, BODY))
        self.assertEqual([], self.stub.calls)
        self.assertEqual([( "RESULT_RECORDED", digest(STUB).encode())],
                         [(kind, details) for kind, details in self.b.ledger.get(self.a.id, "legacy")["observations"] if kind == "RESULT_RECORDED"])


    def test_actual_sqlite_commit_failure_rolls_back_result_and_receipt(self):
        raw = self.make("commit-failure")
        # A deferred foreign-key violation is accepted by the INSERT but
        # rejected by SQLite itself at COMMIT, after both result and receipt
        # have been written inside the transaction.
        with closing(sqlite3.connect(self.b.root / "ledger.sqlite")) as db, db:
            db.executescript("""
                CREATE TABLE fault_parent (id INTEGER PRIMARY KEY);
                CREATE TABLE fault_child (id INTEGER REFERENCES fault_parent(id) DEFERRABLE INITIALLY DEFERRED);
                CREATE TRIGGER reject_commit AFTER INSERT ON observations WHEN NEW.kind='RESULT_RECORDED'
                BEGIN INSERT INTO fault_child VALUES (1); END;
            """)
        self.assertEqual((502, "unknown", b""), self.a.send(self.b.id, raw, BODY))
        self.assert_pending("commit-failure")
        with self.b.ledger._connect() as db:
            self.assertEqual([], db.execute("SELECT * FROM fault_child").fetchall())
            db.execute("DROP TRIGGER reject_commit")
        self.server.peer = Peer(self.b.root)
        self.assertEqual((409, "pending", b""), self.a.send(self.b.id, raw, BODY))
        self.assertEqual(1, len(self.stub.calls))
        a_out, a, b_out, b = self.exports("commit-failure")
        a_unknown = next(x for x in a["observations"] if x["kind"] == "OUTCOME_UNKNOWN")
        b_unknown = next(x for x in b["observations"] if x["kind"] == "OUTCOME_UNKNOWN")
        report = self.verify_cli("commit-failure", b_out / b_unknown["directory"],
                                 [a_out / a_unknown["receipt"], b_out / b_unknown["receipt"]], "INCOMPLETE")
        self.assertEqual({None}, {x["response_digest"] for x in report["records"]})
        print("ACTUAL_SQLITE_COMMIT_FAILURE: deferred FK violation, both result and receipt rolled back; signed uncertainty verified", flush=True)

    def test_altered_durable_receipt_is_not_resigned_or_disclosed(self):
        raw = self.make("stored-alteration")
        self.assertEqual((200, "recorded", STUB), self.a.send(self.b.id, raw, BODY))
        evidence = self.recipient_result("stored-alteration")
        parts = evidence["receipt"].split(".")
        parts[2] = ("A" if parts[2][0] != "A" else "B") + parts[2][1:]
        evidence["receipt"] = ".".join(parts)
        # Simulate corruption by explicitly disabling the append-only trigger
        # in the fixture only. Production code never edits observation rows.
        with closing(sqlite3.connect(self.b.root / "ledger.sqlite")) as db, db:
            db.execute("DROP TRIGGER observations_no_update")
            db.execute("UPDATE observations SET details=? WHERE kind='RESULT_RECORDED' AND tx_id=?",
                       (json_bytes(evidence), "stored-alteration"))
        with patch.object(self.b, "sign_receipt", wraps=self.b.sign_receipt) as sign:
            self.assertEqual((502, "unknown", b""), self.a.send(self.b.id, raw, BODY))
            sign.assert_not_called()
        self.assertEqual((200, STUB), self.b.ledger.get(self.a.id, "stored-alteration")["result"])
        self.assertEqual(1, len(self.stub.calls))
        print("CORRUPT_DURABLE_RECEIPT: no cached disclosure, re-signing or redispatch", flush=True)

    def test_observed_backend_error_is_not_clinical_success(self):
        raw = self.make("backend-error")
        error_body = b'{"error":"synthetic rejection"}'

        def backend_error(handler):
            handler.server.calls.append((handler.path, handler.rfile.read(int(handler.headers["Content-Length"]))))
            handler.send_response(422)
            # Deliberately no Content-Type; preserve null in the commitment.
            handler.send_header("Content-Length", str(len(error_body)))
            handler.end_headers()
            handler.wfile.write(error_body)

        with patch.object(test_peer.Stub, "do_POST", backend_error):
            self.assertEqual((422, "recorded", error_body), self.a.send(self.b.id, raw, BODY))
        evidence = self.recipient_result("backend-error")
        descriptor = parse(unb64(evidence["response_descriptor"]))
        self.assertEqual((422, None, digest(error_body)), (descriptor["status"], descriptor["content_type"], descriptor["body_sha256"]))
        a_out, a, b_out, b = self.exports("backend-error")
        a_result = next(x for x in a["observations"] if x["kind"] == "RESULT_OBSERVED")
        b_result = next(x for x in b["observations"] if x["kind"] == "RESULT_RECORDED")
        self.verify_cli("backend-error", b_out / b_result["directory"],
                        [a_out / a_result["receipt"], b_out / b_result["receipt"]], "MATCH")
        self.assertEqual(1, len(self.stub.calls))
        print("BACKEND_ERROR: status 422 and null content-type committed; MATCH means observation agreement, not clinical success", flush=True)

if __name__ == "__main__":
    unittest.main(verbosity=2)
