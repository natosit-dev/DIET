"""Actual TLS and SQLite; deliberately counting synthetic stub, NOT a clinical backend."""
import copy
import http.client
import shutil
import socket
import subprocess
import sys
import ssl
import tempfile
import threading
import unittest
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from diet_ledger import CollisionError, ContinuityError
from diet_ledger.ledger import digest
from diet_peer.peer import (Peer, Reject, Handler, TARGET, b64, descriptor, json_bytes,
                            local_der, stamp, utc)
from diet_peer.provision import ca, issue_transport, provision, sign

BODY = json_bytes({"hook": "encounter-start", "hookInstance": "synthetic-1", "context": {}, "prefetch": {}})
STUB = b'{"cards":[{"summary":"COUNTING STUB ONLY"}]}'


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class Stub(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        self.server.calls.append((self.path, self.rfile.read(int(self.headers["Content-Length"]))))
        if self.server.at_dispatch:
            self.server.at_dispatch()
        if self.server.drop:
            self.connection.shutdown(socket.SHUT_RDWR)
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(STUB)))
        self.end_headers()
        self.wfile.write(STUB)


class PeerTests(unittest.TestCase):
    def start(self, server):
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.shutdown)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "trust"
        self.stub = HTTPServer(("127.0.0.1", 0), Stub)
        self.stub.calls, self.stub.drop, self.stub.at_dispatch = [], False, None
        self.start(self.stub)
        self.port = free_port()
        self.directory = provision(self.root, f"https://localhost:{free_port()}", f"https://localhost:{self.port}",
                                   f"http://127.0.0.1:{self.stub.server_port}")
        self.a, self.b = Peer(self.root / "sender-A"), Peer(self.root / "recipient-B")
        self.authority = self.root / "authority"
        self.server = self.b.server(("127.0.0.1", self.port))
        self.start(self.server)

    def make(self, tx="tx-1", body=BODY):
        return descriptor(self.a.id, self.b.id, tx, body)

    def raw(self, raw, body=BODY, ctx=None):
        conn = http.client.HTTPSConnection("localhost", self.port, context=ctx or self.a.tls(), timeout=5)
        try:
            conn.request("POST", TARGET, body, {"Content-Type": "application/json", "Connection": "keep-alive", "X-DIET-Descriptor": b64(raw)})
            r = conn.getresponse()
            status, outcome, result = r.status, r.getheader("X-DIET-Outcome"), r.read()
            self.assertTrue(r.will_close)
            self.assertIsNone(conn.sock)
            return status, outcome, result
        finally:
            conn.close()

    def install(self, peer, directory):
        raw = sign(self.authority, directory)
        (peer.root / "directory.jws").write_bytes(raw)
        return raw

    def test_offline_valid_and_replay(self):
        shutil.rmtree(self.authority)
        raw = self.make()

        def check_before_effect():
            with self.a.ledger._connect() as db:
                self.assertEqual([(self.b.id, digest(raw))], db.execute("SELECT recipient_id,digest FROM sender_intents WHERE tx_id='tx-1'").fetchall())
                self.assertEqual([("INTENT",)], db.execute("SELECT kind FROM observations").fetchall())
            r = self.b.ledger.get(self.a.id, "tx-1")
            self.assertEqual("PENDING_OR_UNKNOWN", r["state"])
            self.assertEqual(digest(raw), r["digest"])
            self.assertEqual(["RESERVED", "AUTHORIZED"], [x[0] for x in r["observations"]])

        self.stub.at_dispatch = check_before_effect
        self.assertEqual((200, "recorded", STUB), self.a.send(self.b.id, raw, BODY))
        self.assertEqual((200, "recorded", STUB), self.a.send(self.b.id, raw, BODY))
        self.assertEqual([(TARGET, BODY)], self.stub.calls)
        r = self.b.ledger.get(self.a.id, "tx-1")
        self.assertEqual((200, STUB), r["result"])
        self.assertEqual(digest(raw), r["digest"])
        with self.a.ledger._connect() as db:
            self.assertEqual([("INTENT",), ("RECIPIENT_RECEIPT_VALIDATED",), ("RESULT_OBSERVED",),
                              ("RECIPIENT_RECEIPT_VALIDATED",), ("RESULT_OBSERVED",)], db.execute("SELECT kind FROM observations ORDER BY id").fetchall())
        print("OFFLINE_AND_REPLAY: actual mTLS; durable intent and reservation before stub dispatch; calls=1; exact bytes", flush=True)

    def test_collision_and_current_policy(self):
        raw = self.make()
        self.assertEqual((200, "recorded", STUB), self.raw(raw))
        changed = BODY.replace(b"synthetic-1", b"synthetic-2")
        self.assertEqual((409, "collision", b""), self.raw(self.make(body=changed), changed))
        (self.b.root / "policy.json").write_bytes(json_bytes({"schema": "diet-policy-v1", "recipient_id": self.b.id, "allow": []}))
        self.assertEqual((403, "denied", b""), self.raw(raw))
        self.assertEqual((403, "denied", b""), self.raw(self.make("fresh")))
        self.assertEqual(1, len(self.stub.calls))
        self.assertIsNone(self.b.ledger.get(self.a.id, "fresh"))
        print("COLLISION_AND_DENIAL: counting stub calls=1; connection close enforced", flush=True)

    def test_unknown_cert_and_spoofed_identity(self):
        stranger_ca = self.root / "stranger-ca"
        ca(stranger_ca)
        stranger = self.root / "stranger"
        issue_transport(stranger_ca, stranger, "stranger", "localhost")
        ctx = ssl.create_default_context(cafile=str(self.a.root / "ca.crt"))
        ctx.load_cert_chain(str(stranger / "transport.crt"), str(stranger / "transport.key"))
        with self.assertRaises((ssl.SSLError, OSError, http.client.HTTPException)):
            self.raw(self.make(), ctx=ctx)
        rogue = self.root / "rogue"
        issue_transport(self.authority, rogue, "rogue", "localhost")
        ctx.load_cert_chain(str(rogue / "transport.crt"), str(rogue / "transport.key"))
        self.assertEqual((403, "denied", b""), self.raw(self.make(), ctx=ctx))
        self.assertEqual((400, "invalid", b""), self.raw(descriptor("impostor", self.b.id, "tx-1", BODY)))
        self.assertEqual([], self.stub.calls)
        self.assertIsNone(self.b.ledger.get(self.a.id, "tx-1"))
        print("UNKNOWN_CA_AND_UNBOUND_CERT_AND_SPOOF: counting stub calls=0", flush=True)

    def test_intended_recipient_checked_before_any_http(self):
        rogue = self.root / "wrong-server"
        issue_transport(self.authority, rogue, "wrong-server", "localhost")
        altered = copy.deepcopy(self.directory)
        altered["generation"] = 2
        altered["members"][1]["certificate_sha256"] = digest(local_der(rogue / "transport.crt"))
        self.install(self.a, altered)
        finished = threading.Event()
        original = Handler.handle

        def handle(handler):
            try:
                return original(handler)
            finally:
                finished.set()

        with patch.object(Handler, "handle", handle), patch.object(Handler, "do_POST", autospec=True, side_effect=AssertionError("HTTP released")) as observed:
            with self.assertRaises(Reject):
                self.a.send(self.b.id, self.make(), BODY)
            self.assertTrue(finished.wait(5))
            self.assertEqual(0, observed.call_count)
        self.assertEqual([], self.stub.calls)
        with self.a.ledger._connect() as db:
            self.assertEqual([("INTENT",), ("OUTCOME_UNKNOWN",)], db.execute("SELECT kind FROM observations ORDER BY id").fetchall())
        print("WRONG_RECIPIENT: valid CA/hostname but fingerprint mismatch; HTTP handler calls=0", flush=True)

    def test_tamper_expiry_rollback_substitution_restart(self):
        p = self.b.root / "directory.jws"
        original = p.read_bytes()
        parts = original.split(b".")
        parts[-1] = (b"A" if parts[-1][:1] != b"A" else b"B") + parts[-1][1:]
        p.write_bytes(b".".join(parts))
        self.assertEqual((502, "unknown", b""), self.raw(self.make()))
        expired = copy.deepcopy(self.directory)
        expired["generation"] = 2
        expired["valid_from"], expired["valid_until"] = stamp(utc() - timedelta(hours=2)), stamp(utc() - timedelta(hours=1))
        self.install(self.b, expired)
        self.assertEqual((502, "unknown", b""), self.raw(self.make()))
        higher = copy.deepcopy(self.directory)
        higher["generation"] = 2
        accepted = self.install(self.b, higher)
        Peer(self.b.root)
        p.write_bytes(original)
        with self.assertRaises(Reject):
            Peer(self.b.root)
        proc = subprocess.run([sys.executable, "-c", "from diet_peer.peer import Peer; import sys; Peer(sys.argv[1])", str(self.b.root)], capture_output=True, text=True)
        self.assertNotEqual(0, proc.returncode)
        self.assertIn("directory rollback or same-generation substitution", proc.stderr)
        substitute = copy.deepcopy(higher)
        substitute["valid_until"] = stamp(utc() + timedelta(minutes=30))
        self.install(self.b, substitute)
        with self.assertRaises(Reject):
            Peer(self.b.root)
        p.write_bytes(accepted)
        Peer(self.b.root)
        self.assertEqual([], self.stub.calls)
        print("DIRECTORY_TAMPER_EXPIRY_ROLLBACK_SUBSTITUTION: no dispatch; restart rejects", flush=True)

    def test_incomplete_reservation_and_backend_loss(self):
        self.stub.drop = True
        raw = self.make()
        self.assertEqual((502, "unknown", b""), self.a.send(self.b.id, raw, BODY))
        self.stub.drop = False
        reopened = Peer(self.b.root)
        self.server.peer = reopened
        self.assertEqual((409, "pending", b""), self.a.send(self.b.id, raw, BODY))
        self.assertEqual(1, len(self.stub.calls))
        r = reopened.ledger.get(self.a.id, "tx-1")
        self.assertEqual("PENDING_OR_UNKNOWN", r["state"])
        self.assertIsNone(r["result"])
        self.assertEqual(["RESERVED", "AUTHORIZED", "OUTCOME_UNKNOWN"], [x[0] for x in r["observations"]])
        print("BACKEND_LOSS_REOPEN: counting stub calls=1; outcome unknown; no redispatch", flush=True)

    def test_withdrawal_and_missing_watermark(self):
        raw = self.make()
        self.assertEqual((200, "recorded", STUB), self.raw(raw))
        higher = copy.deepcopy(self.directory)
        higher["generation"] = 2
        higher["members"] = [higher["members"][1]]
        self.install(self.b, higher)
        self.assertEqual((403, "denied", b""), self.raw(raw))
        self.assertEqual(1, len(self.stub.calls))
        with self.b.ledger._write() as conn:
            conn.execute("DELETE FROM peer_trust")
        with self.assertRaises(ContinuityError):
            Peer(self.b.root)
        print("WITHDRAWAL_AND_CONTINUITY: cached disclosure denied; no silent bootstrap", flush=True)

    def test_self_withdrawal_advances_watermark(self):
        p = self.b.root / "directory.jws"
        original = p.read_bytes()
        higher = copy.deepcopy(self.directory)
        higher["generation"] = 2
        higher["members"] = [higher["members"][0]]
        self.install(self.b, higher)
        self.assertEqual((403, "denied", b""), self.raw(self.make()))
        p.write_bytes(original)
        with self.assertRaisesRegex(Reject, "rollback"):
            Peer(self.b.root)
        self.assertEqual([], self.stub.calls)
        print("SELF_WITHDRAWAL: signed higher generation survives denial; rollback rejected", flush=True)

    def test_sender_collision_precedes_network(self):
        raw = self.make()
        self.a.send(self.b.id, raw, BODY)
        changed = BODY.replace(b"synthetic-1", b"synthetic-2")
        with self.assertRaises(CollisionError):
            self.a.send(self.b.id, self.make(body=changed), changed)
        self.assertEqual(1, len(self.stub.calls))


if __name__ == "__main__":
    unittest.main(verbosity=2)
