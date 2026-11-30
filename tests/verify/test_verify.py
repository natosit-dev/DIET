import base64
from datetime import datetime, timedelta, timezone
import json
import hashlib
import sys

import jwt
from pathlib import Path
import subprocess
import tempfile
import unittest

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat, PrivateFormat, NoEncryption, load_pem_private_key
from diet_verify import verify as v


def b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=")


def der(key):
    return key.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)


def kid(key):
    return hashlib.sha256(der(key)).hexdigest()


def signed(payload, key, kid, typ, alg=v.ALG, raw=False):
    # Independent standard JWS fixture producer; does not use verifier's JOSE parser.
    head = json.dumps({"alg": alg, "kid": kid, "typ": typ}, separators=(",", ":")).encode()
    body = payload if raw else json.dumps(payload, separators=(",", ":")).encode()
    message = b64(head) + b"." + b64(body)
    return message + b"." + b64(key.sign(message))


class VerifyTests(unittest.TestCase):
    def setUp(self):
        self.issuer = ec.generate_private_key(ec.SECP256R1())
        self.a, self.b = [Ed25519PrivateKey.generate() for _ in range(2)]
        self.expected = {"tx_id": "tx-1", "sender_id": "A", "recipient_id": "B", "operation": v.OPERATION}
        self.directory = {"schema": v.DIRECTORY, "issuer": v.ISSUER, "generation": 1,
                          "valid_from": "2026-11-28T00:00:00Z", "valid_until": "2026-11-28T01:00:00Z", "members": []}
        for p, key in [("A", self.a), ("B", self.b)]:
            self.directory["members"].append({"participant_id": p, "endpoint": f"https://{p.lower()}.example.invalid:8443",
                "certificate_sha256": v.digest(p.encode()), "receipt_public_key": b64(der(key)).decode(),
                "operation": self.expected["operation"]})
        self.snapshot = self.sign_directory()
        self.now = datetime(2026, 11, 28, tzinfo=timezone.utc)

    def sign_directory(self):
        return jwt.api_jws.encode(json.dumps(self.directory).encode(), self.issuer, algorithm="ES256",
                                  headers={"kid": v.ISSUER, "typ": v.DIRECTORY_TYP}).encode("ascii")

    def receipt(self, phase, **changes):
        sender = phase.startswith("sender")
        unknown = phase.endswith("unknown")
        payload = dict(self.expected, schema=v.RECEIPT, request_digest=v.digest(b"request"),
                       response_digest=None if unknown else v.digest(b"response"), phase=phase,
                       outcome="outcome_unknown" if unknown else "response_observed",
                       observed_at="2026-11-28T00:00:00Z", trust_snapshot_digest=v.digest(self.snapshot),
                       policy_digest=None if sender else v.digest(b"policy"))
        payload.update(changes)
        return payload

    def sign(self, phase, **changes):
        return signed(self.receipt(phase, **changes), self.a if phase.startswith("sender") else self.b,
                      kid(self.a if phase.startswith("sender") else self.b), v.RECEIPT)

    def check(self, receipts, classification, snapshot=None, now=None):
        result = v.verify(self.snapshot if snapshot is None else snapshot, self.issuer.public_key(),
                          v.ISSUER, v.ISSUER, self.expected, receipts, now or self.now)
        self.assertEqual(result["classification"], classification, result)
        return result

    def test_match_and_duplicate(self):
        a, b = self.sign("sender_observed"), self.sign("recipient_result")
        self.check([a, b], "MATCH")
        self.check([a, a], "INCOMPLETE")

    def test_missing_and_unknown(self):
        self.check([], "INCOMPLETE")
        self.check([self.sign("sender_unknown"), self.sign("recipient_result")], "INCOMPLETE")
        self.check([self.sign("sender_unknown"), self.sign("sender_observed"), self.sign("recipient_result")], "MATCH")

    def test_conflict_even_with_matching_subset(self):
        a, b = self.sign("sender_observed"), self.sign("recipient_result")
        self.check([a, b, self.sign("recipient_result", response_digest=v.digest(b"changed"))], "MISMATCH")
        self.check([a, self.sign("recipient_result", request_digest=v.digest(b"other"))], "MISMATCH")
        self.check([a, self.sign("recipient_result", operation="other")], "MISMATCH")

    def test_p035_uncertainty_characterization(self):
        # Existing behavior only: no semantic approval or chronology claim.
        a, b = self.sign("sender_observed"), self.sign("recipient_result")
        unknown_a = self.sign("sender_unknown")
        unknown_b = self.sign("recipient_unknown")
        later_unknown = self.sign("sender_unknown", observed_at="2026-11-28T00:00:01Z")
        later_result = self.sign("sender_observed", observed_at="2026-11-28T00:00:01Z")
        changed_request = self.sign("sender_unknown", request_digest=v.digest(b"other request"))
        changed_response = self.sign("recipient_result", response_digest=v.digest(b"other response"))
        missing_snapshot = self.sign("sender_unknown", trust_snapshot_digest=v.digest(b"missing"))
        head, body, signature = b.split(b".")
        invalid = head + b"." + body + b"." + (b"A" if signature[:1] != b"A" else b"B") + signature[1:]
        for name, receipts, expected in [
            ("unknown_then_matching", [unknown_a, unknown_b, a, b], "MATCH"),
            ("matching_then_unknown", [a, b, later_unknown], "MATCH"),
            ("matching_and_repeated_observations", [a, b, a, later_result, b], "MATCH"),
            ("same_signed_records_reordered", [later_unknown, b, a], "MATCH"),
            ("unknown_conflicting_request", [a, b, changed_request], "MISMATCH"),
            ("conflicting_result_response", [a, b, changed_response], "MISMATCH"),
            ("unknown_only", [unknown_a, unknown_b], "INCOMPLETE"),
            ("unknown_and_recipient_result", [unknown_a, b], "INCOMPLETE"),
            ("sender_result_and_recipient_unknown", [a, unknown_b], "INCOMPLETE"),
            ("duplicated_single_result", [a, a], "INCOMPLETE"),
            ("no_records", [], "INCOMPLETE"),
            ("conflict_over_invalid_and_unverified", [a, b, changed_request, invalid, missing_snapshot], "MISMATCH"),
            ("invalid_over_unverified_and_match", [a, b, invalid, missing_snapshot], "INVALID"),
            ("unverified_over_match", [a, b, missing_snapshot], "UNVERIFIED"),
        ]:
            with self.subTest(vector=name):
                report = self.check(receipts, expected, now=self.now + timedelta(seconds=2))
                print("P035_UNCERTAINTY " + json.dumps({
                    "name": name, "classification": report["classification"],
                    "record_verdicts": [r["verdict"] for r in report["records"]],
                    "missing_phases": report["missing_phases"],
                    "chronology_independently_established": False}, sort_keys=True), flush=True)

    def test_tampering_wrong_role_algorithm_and_scope(self):
        a, b = self.sign("sender_observed"), self.sign("recipient_result")
        sig = b.split(b".")[-1]
        bad = b[:-len(sig)] + (b"A" if sig[0] != 65 else b"B") + sig[1:]
        self.check([a, bad], "INVALID")
        self.check([a, b, bad], "INVALID")
        self.check([signed(self.receipt("recipient_result"), self.a, kid(self.a), v.RECEIPT)], "INVALID")
        self.check([signed(self.receipt("sender_observed"), self.a, kid(self.a), v.RECEIPT, alg="EdDSA")], "INVALID")
        self.check([self.sign("recipient_result", tx_id="other")], "INVALID")
        self.check([self.sign("sender_unknown", response_digest=v.digest(b"response"))], "INVALID")

    def test_duplicate_json_and_bad_directory(self):
        payload = json.dumps(self.receipt("sender_observed"))[:-1] + ',"tx_id":"tx-1"}'
        self.check([signed(payload.encode(), self.a, kid(self.a), v.RECEIPT, raw=True)], "INVALID")
        self.check([], "UNVERIFIED", snapshot=self.snapshot + b"x")
        self.directory["members"][1]["receipt_public_key"] = b64(der(self.a)).decode()
        self.check([], "UNVERIFIED", snapshot=self.sign_directory())

    def test_historical_and_missing_snapshot(self):
        a, b = self.sign("sender_observed"), self.sign("recipient_result")
        report = self.check([a, b], "MATCH", now=datetime(2026, 12, 1, tzinfo=timezone.utc))
        self.assertFalse(report["snapshot_valid_at_evaluation"])
        self.check([self.sign("sender_observed", observed_at="2026-12-01T00:00:00Z")], "INVALID")
        self.check([a, self.sign("recipient_result", trust_snapshot_digest=v.digest(b"different"))], "UNVERIFIED")
        other = signed(self.receipt("recipient_result", trust_snapshot_digest=v.digest(b"different")),
                       Ed25519PrivateKey.generate(), "old-key", v.RECEIPT)
        self.check([a, other], "UNVERIFIED")

    def test_openssl_cli_signature(self):
        payload = self.receipt("sender_observed")
        head = b64(json.dumps({"alg": v.ALG, "kid": kid(self.a), "typ": v.RECEIPT}).encode())
        message = head + b"." + b64(json.dumps(payload).encode())
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            key = path / "key.pem"
            key.write_bytes(self.a.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))
            (path / "input").write_bytes(message)
            sig = subprocess.check_output(["openssl", "pkeyutl", "-sign", "-rawin", "-inkey", str(key), "-in", str(path / "input")])
        self.check([message + b"." + b64(sig), self.sign("recipient_result")], "MATCH")


    def test_directory_profile_rejects_wrong_alg_key_and_bounds(self):
        a = self.sign("sender_observed")
        wrong = signed(self.directory, self.a, v.ISSUER, v.DIRECTORY_TYP)
        self.check([a], "UNVERIFIED", snapshot=wrong)
        result = v.verify(self.snapshot, self.a.public_key(), v.ISSUER, v.ISSUER, self.expected, [a], self.now)
        self.assertEqual(result["classification"], "UNVERIFIED")
        for field, value in [("generation", 2**63), ("generation", True),
                             ("valid_until", "2026-11-30T00:00:00Z"),
                             ("valid_from", "2026-11-28T00:00:00.0Z")]:
            with self.subTest(field=field, value=value):
                previous = self.directory[field]
                self.directory[field] = value
                self.check([], "UNVERIFIED", snapshot=self.sign_directory())
                self.directory[field] = previous
        self.check([], "UNVERIFIED", snapshot=b"x"*32769)

    def test_operation_agreement_not_authorization(self):
        self.expected["operation"] = "other"
        report = self.check([self.sign("sender_observed"), self.sign("recipient_result")], "MATCH")
        self.assertFalse(report["expected_operation_advertised_by_both"])

    def test_actual_peer_provisioning_and_offline_cli(self):
        # Only this compatibility fixture imports the participant producer.
        # The verifier implementation itself never imports it.
        from diet_peer.provision import provision
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "provisioned"
            provision(root, "https://sender.example.invalid:8443", "https://recipient.example.invalid:8443", "http://payer.example.invalid:8081")
            sender, recipient = root / "sender-A", root / "recipient-B"
            snapshot = (sender / "directory.jws").read_bytes()
            self.assertEqual(snapshot, (recipient / "directory.jws").read_bytes())
            issuer_path = sender / "directory.pub.pem"
            issuer = v.public_key(issuer_path.read_bytes())
            now = datetime.now(timezone.utc)
            expected = dict(self.expected, sender_id="sender-A", recipient_id="recipient-B")
            records = []
            for folder, phase in [(sender, "sender_observed"), (recipient, "recipient_result")]:
                key = load_pem_private_key((folder / "receipt.key").read_bytes(), password=None)
                record = dict(self.receipt(phase), **expected, observed_at=now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                              trust_snapshot_digest=hashlib.sha256(snapshot).hexdigest())
                token = signed(record, key, kid(key), v.RECEIPT)
                path = Path(tmp) / (phase + ".jws")
                path.write_bytes(token)
                records.append(path)
            # Standalone CLI gets only public inputs. No participant key or authority
            # path passed; synthetic fixture signing is not live receipt production.
            expected_path = Path(tmp) / "expected.json"
            expected_path.write_text(json.dumps(expected))
            cmd = [sys.executable, "-m", "diet_verify.verify", "--issuer-key", str(issuer_path),
                   "--issuer-id", v.ISSUER, "--issuer-kid", v.ISSUER, "--expected", str(expected_path),
                   str(sender / "directory.jws")]
            for paths, verdict, code in [(records, "MATCH", 0), (records[:1], "INCOMPLETE", 1)]:
                result = subprocess.run(cmd + list(map(str, paths)), capture_output=True, check=False)
                self.assertEqual(result.returncode, code, result.stderr)
                self.assertEqual(json.loads(result.stdout)["classification"], verdict)
            historical = v.verify(snapshot, issuer, v.ISSUER, v.ISSUER, expected,
                                  [p.read_bytes() for p in records], now + timedelta(days=2))
            self.assertEqual(historical["classification"], "MATCH")
            self.assertFalse(historical["snapshot_valid_at_evaluation"])
            self.assertTrue(historical["expected_operation_advertised_by_both"])


if __name__ == "__main__":
    unittest.main()
