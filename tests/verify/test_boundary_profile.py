"""P-035 D-016/D-017 alignment of the P-031 independent signed vectors.

Historical P-031 outputs remain at their original revision.
"""
import base64
import hashlib
import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import jwt
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric import ec, ed25519
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from diet_peer import peer as live
from diet_verify import verify as offline


LIMIT = 16 * 1024
START = datetime(2026, 1, 1, tzinfo=timezone.utc)
EVALUATION = START + timedelta(minutes=30)
END = START + timedelta(hours=1)


def stamp(value):
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=")


def unb64(data):
    return base64.urlsafe_b64decode(data + b"=" * (-len(data) % 4))


def json_bytes(obj):
    return json.dumps(obj, separators=(",", ":"), allow_nan=False).encode("utf-8")


def spki(private):
    return private.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)


class VerifierBoundaryTests(unittest.TestCase):
    def setUp(self):
        # Ephemeral keys; dates are asserted fixture values, not signing-time proof.
        self.issuer = ec.generate_private_key(ec.SECP256R1())
        self.keys = {party: ed25519.Ed25519PrivateKey.generate() for party in ("A", "B")}
        self.issuer_pem = self.issuer.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo)
        self.expected = {"tx_id": "boundary-tx", "sender_id": "A", "recipient_id": "B",
                         "operation": "crd-encounter-start-v1"}
        self.request = json_bytes(dict(self.expected, schema="diet-request-v1", method="POST",
                                       target="/cds-services/encounter-start-crd", content_type="application/json",
                                       body_sha256=sha(b"synthetic request"), admit_until=stamp(EVALUATION)))
        self.response = json_bytes({"schema": "diet-response-v1", "request_digest": sha(self.request),
                                    "status": 200, "content_type": "application/json",
                                    "content_encoding": "identity", "body_sha256": sha(b"synthetic response")})
        self.policy = json_bytes({"schema": "diet-policy-v1", "recipient_id": "B", "allow": ["A"]})
        directory = {"schema": "diet-directory-v1", "issuer": "diet-test-directory", "generation": 1,
                     "valid_from": stamp(START), "valid_until": stamp(END),
                     "members": [{"participant_id": party, "endpoint": f"https://{party.lower()}.example.invalid:8443",
                                  "certificate_sha256": sha(party.encode()), "receipt_public_key": b64(spki(key)).decode(),
                                  "operation": self.expected["operation"]} for party, key in self.keys.items()]}
        self.snapshot = jwt.api_jws.encode(json_bytes(directory), self.issuer, algorithm="ES256",
                                           headers={"kid": "diet-test-directory", "typ": "diet-directory+jws"}).encode("ascii")
        self.sender = self.token("sender_observed", START + timedelta(minutes=15))

    def parts(self, phase, observed):
        party = "A" if phase == "sender_observed" else "B"
        key = self.keys[party]
        header = json_bytes({"alg": "Ed25519", "kid": sha(spki(key)), "typ": "diet.receipt.v1"})
        claim = json_bytes(dict(self.expected, schema="diet.receipt.v1", request_digest=sha(self.request),
                                response_digest=sha(self.response), phase=phase, outcome="response_observed",
                                observed_at=stamp(observed), trust_snapshot_digest=sha(self.snapshot),
                                policy_digest=None if party == "A" else sha(self.policy)))
        return key, b64(header), claim

    def token(self, phase, observed, padding=0):
        key, header, claim = self.parts(phase, observed)
        # Whitespace is legal JSON and changes no parsed receipt fields. Sign the
        # exact padded bytes, not an altered token with an invalid signature.
        message = header + b"." + b64(claim + b" " * padding)
        return message + b"." + b64(key.sign(message))

    def boundary_padding(self, observed):
        _, header, claim = self.parts("recipient_result", observed)
        # Unpadded base64url cannot represent every encoded length. Find the
        # nearest attainable lengths on each side of the actual compact cap.
        lengths = [(len(header) + 2 + len(b64(claim + b" " * n)) + 86, n)
                   for n in range(0, LIMIT + 1)]
        lower = max((length, n) for length, n in lengths if length <= LIMIT)
        upper = min((length, n) for length, n in lengths if length > LIMIT)
        return lower, upper

    def vector(self, name, token, evaluation, expected_live, expected_offline,
               expected_record="VALID", expected_signature=True, offline_evaluation=None):
        # Independent raw Ed25519 verification isolates cryptographic validity
        # from either implementation's protocol-profile acceptance.
        head, body, signature = token.split(b".")
        observed = json.loads(unb64(body))["observed_at"]
        try:
            self.keys["B"].public_key().verify(unb64(signature), head + b"." + body)
            signature_valid = True
        except InvalidSignature:
            signature_valid = False
        self.assertEqual(expected_signature, signature_valid)
        # Independently controlled evaluation clocks, not the host clock.
        offline_evaluation = evaluation if offline_evaluation is None else offline_evaluation
        with patch.object(live, "receipt_evaluation_time", return_value=evaluation):
            # Positive sender control on the same historical directory.
            live.verify_receipt(self.sender, self.snapshot, self.issuer_pem,
                                self.request, self.response, "sender_observed")
            try:
                result = live.verify_receipt(token, self.snapshot, self.issuer_pem,
                                             self.request, self.response, "recipient_result", self.policy)
                self.assertEqual(observed, result["observed_at"])
                live_verdict = "VALID"
            except (live.Reject, jwt.PyJWTError) as exc:
                live_verdict = str(exc) if isinstance(exc, live.Reject) else type(exc).__name__
        report = offline.verify(self.snapshot, self.issuer.public_key(),
                                "diet-test-directory", "diet-test-directory",
                                self.expected, [self.sender, token], offline_evaluation)
        self.assertEqual(expected_live, live_verdict)
        self.assertEqual(expected_offline, report["classification"], report)
        self.assertEqual("VALID", report["records"][0]["verdict"], report)
        self.assertEqual(expected_record, report["records"][1]["verdict"], report)
        print("P035_VECTOR " + json.dumps({"name": name, "compact_bytes": len(token),
              "raw_signature_valid": signature_valid, "claimed_observed_at": observed,
              "participant_evaluation": evaluation.isoformat(), "offline_evaluation": offline_evaluation.isoformat(),
              "actual_signing_time_independently_established": False,
              "directory_valid_at_evaluation": report["snapshot_valid_at_evaluation"],
              "live_receipt_validation": live_verdict, "offline_record": report["records"][1]["verdict"],
              "offline_classification": report["classification"]}, sort_keys=True), flush=True)
        return report

    def test_size_boundary_and_cryptographic_control(self):
        observed = START + timedelta(minutes=20)
        self.vector("ordinary", self.token("recipient_result", observed), EVALUATION, "VALID", "MATCH")
        lower, upper = self.boundary_padding(observed)
        for label, (length, n), live_result in (
                ("at_or_nearest_below_16k", lower, "VALID"), ("nearest_above_16k", upper, "receipt too large")):
            with self.subTest(label=label):
                token = self.token("recipient_result", observed, n)
                self.assertEqual(length, len(token))
                self.assertLessEqual(abs(length - LIMIT), 2)
                self.vector(label, token, EVALUATION, live_result,
                            "MATCH" if length <= LIMIT else "INVALID",
                            expected_record="VALID" if length <= LIMIT else "INVALID")
        head, body, signature = self.token("recipient_result", observed).split(b".")
        raw = unb64(signature)
        bad = head + b"." + body + b"." + b64(bytes([raw[0] ^ 1]) + raw[1:])
        self.vector("tampered_signature", bad, EVALUATION, "InvalidSignatureError", "INVALID",
                    expected_record="INVALID", expected_signature=False)

    def test_claimed_observation_vs_evaluation(self):
        self.vector("exact_evaluation", self.token("recipient_result", EVALUATION),
                    EVALUATION, "VALID", "MATCH")
        for offset in (-6, -5, -1, 1, 5, 6):
            with self.subTest(offset=offset):
                self.vector(f"offset_{offset}", self.token("recipient_result", EVALUATION + timedelta(seconds=offset)),
                            EVALUATION, "VALID" if offset <= 5 else "receipt observation in the future",
                            "MATCH" if offset <= 5 else "INVALID",
                            expected_record="VALID" if offset <= 5 else "INVALID")
        self.vector("independent_evaluation_clocks", self.token("recipient_result", EVALUATION + timedelta(seconds=5)),
                    EVALUATION, "VALID", "INVALID", expected_record="INVALID",
                    offline_evaluation=EVALUATION - timedelta(seconds=1))
        self.vector("fractional_evaluation_boundary", self.token("recipient_result", EVALUATION + timedelta(seconds=5)),
                    EVALUATION, "VALID", "INVALID", expected_record="INVALID",
                    offline_evaluation=EVALUATION - timedelta(microseconds=1))
        historical = self.vector("historical_after_expiration", self.token("recipient_result", EVALUATION),
                                 END + timedelta(days=1), "VALID", "MATCH")
        self.assertFalse(historical["snapshot_valid_at_evaluation"])
        self.vector("observation_at_exclusive_directory_end", self.token("recipient_result", END),
                    END + timedelta(days=1), "directory validity", "INVALID", expected_record="INVALID")
