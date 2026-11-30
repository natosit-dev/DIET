"""Candidate P-022 offline verification profile; no runtime or signing authority."""
import argparse
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

import jwt
from jwt.algorithms import OKPAlgorithm
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat, load_der_public_key, load_pem_public_key
from cryptography.exceptions import UnsupportedAlgorithm

ALG = "Ed25519"
DIRECTORY = "diet-directory-v1"
DIRECTORY_TYP = "diet-directory+jws"
ISSUER = "diet-test-directory"
OPERATION = "crd-encounter-start-v1"
RECEIPT = "diet.receipt.v1"
HEX = re.compile(r"[0-9a-f]{64}\Z")
PHASES = {"sender_observed": ("sender_id", "response_observed"),
          "recipient_result": ("recipient_id", "response_observed"),
          "sender_unknown": ("sender_id", "outcome_unknown"),
          "recipient_unknown": ("recipient_id", "outcome_unknown")}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def strict_json(data):
    def pairs(items):
        result = {}
        for k, v in items:
            if k in result:
                raise ValueError("duplicate JSON member")
            result[k] = v
        return result
    def number(value):
        n = float(value)
        if not math.isfinite(n):
            raise ValueError("nonfinite JSON number")
        return n
    return json.loads(data.decode("utf-8"), object_pairs_hook=pairs, parse_float=number, parse_constant=number)


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def fields(obj, names):
    require(isinstance(obj, dict) and set(obj) == set(names.split()), "unexpected record fields")


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def is_digest(value):
    return isinstance(value, str) and HEX.fullmatch(value) is not None


def timestamp(value):
    require(isinstance(value, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?Z", value), "UTC timestamp required")
    return datetime.fromisoformat(value[:-1] + "+00:00")


def public_key(pem):
    key = load_pem_public_key(pem)
    require(isinstance(key, ec.EllipticCurvePublicKey) and isinstance(key.curve, ec.SECP256R1), "P-256 issuer public key required")
    return key


def unb64(value):
    require(isinstance(value, bytes) and re.fullmatch(rb"[A-Za-z0-9_-]+", value), "invalid base64url")
    raw = base64.urlsafe_b64decode(value + b"=" * (-len(value) % 4))
    require(base64.urlsafe_b64encode(raw).rstrip(b"=") == value, "noncanonical base64url")
    return raw


def jws_engine():
    # PyJWT 2.13.0 exposes OKPAlgorithm under legacy EdDSA only. Explicit
    # candidate RFC 9864 alias; callers constrain keys to Ed25519, never Ed448.
    engine = jwt.PyJWS(algorithms=[])
    engine.register_algorithm(ALG, OKPAlgorithm())
    return engine


def header(token, typ, alg=ALG):
    parts = token.split(b".")
    require(len(parts) == 3 and all(re.fullmatch(rb"[A-Za-z0-9_-]+", p) for p in parts), "compact JWS required")
    # Reject alternate encodings so exact artifact hashes are unambiguous.
    for part in parts:
        unb64(part)
    h = strict_json(base64.urlsafe_b64decode(parts[0] + b"=" * (-len(parts[0]) % 4)))
    fields(h, "alg kid typ")
    require(h["alg"] == alg and h["typ"] == typ and nonempty(h["kid"]), "unexpected protected header")
    return h


def decode(token, typ, kid, key):
    require(header(token, typ)["kid"] == kid, "unexpected key identifier")
    require(isinstance(key, Ed25519PublicKey), "Ed25519 public key required")
    result = jws_engine().decode_complete(token, key=key, algorithms=[ALG])
    return strict_json(result["payload"])


def directory(token, issuer_key, issuer_id, issuer_kid):
    # Separate verification from the live peer implementation: no watermark,
    # local membership or current-time admission check for archived evidence.
    require(len(token) <= 32768, "directory too large")
    require(issuer_id == issuer_kid == ISSUER, "unexpected issuer profile")
    require(isinstance(issuer_key, ec.EllipticCurvePublicKey) and isinstance(issuer_key.curve, ec.SECP256R1), "P-256 issuer key required")
    require(header(token, DIRECTORY_TYP, "ES256")["kid"] == issuer_kid, "unexpected issuer kid")
    d = strict_json(jwt.PyJWS(algorithms=["ES256"]).decode_complete(token, key=issuer_key, algorithms=["ES256"])["payload"])
    fields(d, "schema issuer generation valid_from valid_until members")
    require(d["schema"] == DIRECTORY and d["issuer"] == issuer_id, "directory issuer/schema mismatch")
    require(type(d["generation"]) is int and 1 <= d["generation"] < 2**63, "invalid generation")
    for name in ("valid_from", "valid_until"):
        require(isinstance(d[name], str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", d[name]), "directory UTC seconds required")
    start, end = timestamp(d["valid_from"]), timestamp(d["valid_until"])
    require(start < end and end - start <= timedelta(hours=24) and isinstance(d["members"], list), "invalid directory bounds/members")
    members, keys, fingerprints, endpoints = {}, {}, set(), set()
    for m in d["members"]:
        fields(m, "participant_id endpoint certificate_sha256 receipt_public_key operation")
        p, ep, fp = (m[x] for x in ("participant_id", "endpoint", "certificate_sha256"))
        require(isinstance(p, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", p) and is_digest(fp), "invalid member binding")
        require(isinstance(ep, str), "invalid endpoint")
        u = urlsplit(ep)
        require(u.hostname and u.port and re.fullmatch(r"[a-z0-9][a-z0-9.-]*", u.hostname) and ep == f"https://{u.hostname}:{u.port}", "endpoint must be explicit HTTPS host and port")
        require(m["operation"] == OPERATION, "unsupported directory operation")
        require(isinstance(m["receipt_public_key"], str), "invalid receipt key encoding")
        der = unb64(m["receipt_public_key"].encode("ascii"))
        key = load_der_public_key(der)
        require(isinstance(key, Ed25519PublicKey) and key.public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo) == der, "canonical Ed25519 DER SPKI required")
        k = digest(der)
        require(p not in members and k not in keys and fp not in fingerprints and ep not in endpoints, "ambiguous member binding")
        members[p], keys[k] = k, key
        fingerprints.add(fp); endpoints.add(ep)
    return d, members, keys, start, end

def verify(snapshot, issuer_key, issuer_id, issuer_kid, expected, tokens, as_of):
    fields(expected, "tx_id sender_id recipient_id operation")
    require(all(nonempty(x) for x in expected.values()) and expected["sender_id"] != expected["recipient_id"], "invalid transaction expectation")
    report = {"expected": expected, "directory_sha256": digest(snapshot), "as_of": as_of.isoformat(),
              "records": [], "limits": ["Signed assertions and commitment agreement only; not clinical truth or actual signing time.", "Single archived directory; no current membership, rollback, policy enforcement, or completeness guarantee.", "MATCH compares signed commitments to expected operation; does not establish advertised operation or authorization."]}
    try:
        d, members, keys, start, end = directory(snapshot, issuer_key, issuer_id, issuer_kid)
    except (ValueError, TypeError, AttributeError, UnsupportedAlgorithm, jwt.PyJWTError) as exc:
        return dict(report, classification="UNVERIFIED", directory_error=str(exc))
    report["snapshot_valid_at_evaluation"] = start <= as_of < end
    report["generation"] = d["generation"]
    advertised = {m["participant_id"]: m["operation"] for m in d["members"]}
    report["expected_operation_advertised_by_both"] = all(advertised.get(expected[role]) == expected["operation"] for role in ("sender_id", "recipient_id"))
    valid = []
    for token in tokens:
        entry = {"sha256": digest(token)}
        try:
            require(len(token) <= 16384, "receipt too large")
            kid = header(token, RECEIPT)["kid"]
            # Snapshot routing is an untrusted hint, never proof of a receipt.
            body = token.split(b".")[1]
            hint = strict_json(base64.urlsafe_b64decode(body + b"=" * (-len(body) % 4)))
            require(isinstance(hint, dict) and is_digest(hint.get("trust_snapshot_digest")), "invalid snapshot reference")
            if hint["trust_snapshot_digest"] != report["directory_sha256"]:
                entry.update(verdict="UNVERIFIED", reason="claimed snapshot not supplied; signature not checked")
                report["records"].append(entry)
                continue
            require(kid in keys, "unknown receipt key")
            r = decode(token, RECEIPT, kid, keys[kid])
            fields(r, "schema tx_id sender_id recipient_id operation request_digest response_digest phase outcome observed_at trust_snapshot_digest policy_digest")
            require(r["schema"] == RECEIPT and all(nonempty(r[x]) for x in expected), "invalid receipt schema/identity")
            require(r["sender_id"] != r["recipient_id"] and r["sender_id"] in members and r["recipient_id"] in members, "unknown or non-distinct parties")
            require(r["phase"] in PHASES, "unknown phase")
            role, outcome = PHASES[r["phase"]]
            require(members[r[role]] == kid and r["outcome"] == outcome, "signer/phase/outcome mismatch")
            require(is_digest(r["request_digest"]) and is_digest(r["trust_snapshot_digest"]), "invalid request/trust commitment")
            require(is_digest(r["response_digest"]) if outcome == "response_observed" else r["response_digest"] is None, "invalid response commitment")
            require(is_digest(r["policy_digest"]) if role == "recipient_id" else r["policy_digest"] is None, "invalid policy commitment")
            require(r["trust_snapshot_digest"] == report["directory_sha256"], "snapshot mismatch")
            observed = timestamp(r["observed_at"])
            require(start <= observed < end, "claimed observation outside snapshot validity")
            require(observed <= as_of + timedelta(seconds=5), "receipt observation in the future")
            require(all(r[x] == expected[x] for x in ("tx_id", "sender_id", "recipient_id")), "unexpected transaction")
            entry.update(verdict="VALID", phase=r["phase"], signer=r[role], request_digest=r["request_digest"], response_digest=r["response_digest"], operation=r["operation"])
            valid.append(r)
        except (ValueError, TypeError, AttributeError, UnsupportedAlgorithm, jwt.PyJWTError) as exc:
            entry.update(verdict="INVALID", reason=str(exc))
        report["records"].append(entry)
    requests = {r["request_digest"] for r in valid}
    responses = {r["response_digest"] for r in valid if r["response_digest"] is not None}
    phases = {r["phase"] for r in valid}
    if len(requests) > 1 or len(responses) > 1 or any(r["operation"] != expected["operation"] for r in valid):
        status = "MISMATCH"
    elif any(r["verdict"] == "INVALID" for r in report["records"]):
        status = "INVALID"
    elif any(r["verdict"] == "UNVERIFIED" for r in report["records"]):
        status = "UNVERIFIED"
    elif {"sender_observed", "recipient_result"} <= phases:
        status = "MATCH"
    else:
        status = "INCOMPLETE"
    return dict(report, classification=status, missing_phases=sorted({"sender_observed", "recipient_result"} - phases))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--issuer-key", type=Path, required=True)
    p.add_argument("--issuer-id", required=True)
    p.add_argument("--issuer-kid", required=True)
    p.add_argument("--expected", type=Path, required=True)
    p.add_argument("directory", type=Path)
    p.add_argument("receipts", type=Path, nargs="*")
    args = p.parse_args()
    try:
        result = verify(args.directory.read_bytes(), public_key(args.issuer_key.read_bytes()),
                        args.issuer_id, args.issuer_kid, strict_json(args.expected.read_bytes()),
                        [path.read_bytes() for path in args.receipts], datetime.now(timezone.utc))
    except (OSError, ValueError, TypeError, UnsupportedAlgorithm, jwt.PyJWTError) as exc:
        result = {"classification": "UNVERIFIED", "error": str(exc)}
    print(json.dumps(result, indent=2))
    return 0 if result["classification"] == "MATCH" else 1


if __name__ == "__main__":
    sys.exit(main())
