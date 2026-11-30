"""Native mTLS, static JWS trust, local policy, and the existing SQLite ledger."""
import base64
import http.client
import json
import math
import re
import ssl
import sys
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import jwt
from jwt.algorithms import OKPAlgorithm
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519
from diet_ledger import Ledger, CollisionError, ContinuityError
from diet_ledger.ledger import digest

OP = "crd-encounter-start-v1"
TARGET = "/cds-services/encounter-start-crd"
HEADER = {"alg": "ES256", "kid": "diet-test-directory", "typ": "diet-directory+jws"}
MAX_BODY = 2 * 1024 * 1024
MAX_RESPONSE = 4 * 1024 * 1024


class Reject(ValueError):
    pass


class AuthorizationDenied(Reject):
    """An established rejection using usable authorization state."""


def utc():
    return datetime.now(timezone.utc).replace(microsecond=0)


def stamp(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def instant(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", value):
        raise Reject("invalid UTC timestamp")
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode("utf-8")


def _pairs(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise Reject("duplicate JSON member")
        obj[key] = value
    return obj


def _number(value):
    number = float(value)
    if not math.isfinite(number):
        raise Reject("nonfinite JSON number")
    return number


def parse(raw):
    return json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs,
                      parse_float=_number, parse_constant=_number)


def fields(obj, names):
    if not isinstance(obj, dict) or set(obj) != set(names.split()):
        raise Reject("unexpected object fields")


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", value):
        raise Reject("invalid identifier")
    return value


def hex_digest(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise Reject("invalid SHA-256")
    return value


def b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def unb64(text):
    if not isinstance(text, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", text):
        raise Reject("invalid base64url")
    raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    if b64(raw) != text:
        raise Reject("noncanonical base64url")
    return raw


def endpoint(value, scheme="https"):
    if not isinstance(value, str):
        raise Reject("invalid endpoint")
    u = urlsplit(value)
    if (u.scheme != scheme or not u.hostname or not u.port or u.username or u.password
            or u.path or u.query or u.fragment or not re.fullmatch(r"[a-z0-9][a-z0-9.-]*", u.hostname)
            or value != f"{scheme}://{u.hostname}:{u.port}"):
        raise Reject("endpoint must be explicit host and port only")
    return u.hostname, u.port


def cert_fingerprint(der):
    cert = x509.load_der_x509_certificate(der)
    now = utc()
    if not cert.not_valid_before_utc <= now < cert.not_valid_after_utc:
        raise AuthorizationDenied("certificate outside validity")
    return digest(der)


def local_der(path):
    return x509.load_pem_x509_certificate(path.read_bytes()).public_bytes(serialization.Encoding.DER)


def verify_directory(raw, key_bytes, *, at=None):
    if len(raw) > 32768:
        raise Reject("directory too large")
    parts = raw.decode("ascii").split(".")
    if len(parts) != 3 or parse(unb64(parts[0])) != HEADER:
        raise Reject("unexpected JWS header")
    for part in parts:
        unb64(part)
    key = serialization.load_pem_public_key(key_bytes)
    if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP256R1):
        raise Reject("expected independent P-256 directory key")
    obj = parse(jwt.api_jws.decode_complete(raw, key=key, algorithms=["ES256"])["payload"])
    fields(obj, "schema issuer generation valid_from valid_until members")
    if obj["schema"] != "diet-directory-v1" or obj["issuer"] != "diet-test-directory":
        raise Reject("directory schema or issuer")
    if type(obj["generation"]) is not int or not 1 <= obj["generation"] < 2**63:
        raise Reject("invalid generation")
    start, end = instant(obj["valid_from"]), instant(obj["valid_until"])
    if not start <= (utc() if at is None else at) < end or end - start > timedelta(hours=24):
        raise Reject("directory validity")
    if not isinstance(obj["members"], list):
        raise Reject("invalid membership")
    seen = [set(), set(), set(), set()]
    for m in obj["members"]:
        fields(m, "participant_id endpoint certificate_sha256 receipt_public_key operation")
        identifier(m["participant_id"])
        ep = endpoint(m["endpoint"])
        fingerprint = hex_digest(m["certificate_sha256"])
        receipt = unb64(m["receipt_public_key"])
        key = serialization.load_der_public_key(receipt)
        if (not isinstance(key, ed25519.Ed25519PublicKey)
                or key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo) != receipt):
            raise Reject("invalid reserved receipt key")
        if m["operation"] != OP:
            raise Reject("unsupported operation")
        for values, value in zip(seen, (m["participant_id"], ep, fingerprint, receipt)):
            if value in values:
                raise Reject("ambiguous directory binding")
            values.add(value)
    return obj


def member(directory, participant_id):
    for m in directory["members"]:
        if m["participant_id"] == participant_id:
            return m
    raise Reject("participant not in directory")


def bind(directory, der, expected=None):
    fingerprint = cert_fingerprint(der)
    for m in directory["members"]:
        if m["certificate_sha256"] == fingerprint:
            if expected is not None and m["participant_id"] != expected:
                raise AuthorizationDenied("certificate is not intended participant")
            return m["participant_id"]
    raise AuthorizationDenied("certificate not bound by directory")


def validate_body(body):
    if not 0 < len(body) <= MAX_BODY:
        raise Reject("invalid body length")
    obj = parse(body)
    if not isinstance(obj, dict) or not set(obj) <= {"hook", "hookInstance", "context", "prefetch", "extension"}:
        raise Reject("only prefetch-only synthetic CRD profile supported")
    if (obj.get("hook") != "encounter-start" or not isinstance(obj.get("hookInstance"), str)
            or not isinstance(obj.get("context"), dict) or not isinstance(obj.get("prefetch"), dict)):
        raise Reject("unexpected hook shape")


def descriptor(sender, recipient, tx, body):
    return json_bytes({"schema": "diet-request-v1", "sender_id": sender, "recipient_id": recipient,
                       "tx_id": tx, "operation": OP, "method": "POST", "target": TARGET,
                       "content_type": "application/json", "body_sha256": digest(body),
                       "admit_until": stamp(utc() + timedelta(minutes=15))})


def validate_descriptor(raw, sender, recipient, body=None):
    if len(raw) > 4096:
        raise Reject("descriptor too large")
    d = parse(raw)
    fields(d, "schema sender_id recipient_id tx_id operation method target content_type body_sha256 admit_until")
    if (d["schema"], d["sender_id"], d["recipient_id"], d["operation"], d["method"], d["target"], d["content_type"]) != (
            "diet-request-v1", sender, recipient, OP, "POST", TARGET, "application/json"):
        raise Reject("descriptor does not match authenticated operation")
    identifier(d["tx_id"])
    instant(d["admit_until"])  # Syntax only; admission is not a replay deadline.
    hex_digest(d["body_sha256"])
    if body is not None:
        validate_body(body)
        if digest(body) != d["body_sha256"]:
            raise Reject("body hash mismatch")
    return d


def admission_open(d):
    now = utc()
    return now < instant(d["admit_until"]) <= now + timedelta(minutes=15)


# The receipt profile is the reconciled P-022 contract. The verifier remains
# independent; no participant path imports its implementation.
RECEIPT_SCHEMA = "diet.receipt.v1"
RECEIPT_ALG = "Ed25519"
RESULT_SCHEMA = "diet-result-evidence-v1"
PHASES = {"recipient_result": ("recipient_id", "response_observed"),
          "sender_observed": ("sender_id", "response_observed"),
          "recipient_unknown": ("recipient_id", "outcome_unknown"),
          "sender_unknown": ("sender_id", "outcome_unknown")}


def receipt_engine():
    engine = jwt.PyJWS(algorithms=[])
    engine.register_algorithm(RECEIPT_ALG, OKPAlgorithm())
    return engine


def receipt_time(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?Z", value):
        raise Reject("invalid receipt observation time")
    return datetime.fromisoformat(value[:-1] + "+00:00")


def receipt_key(directory, participant):
    der = unb64(member(directory, participant)["receipt_public_key"])
    key = serialization.load_der_public_key(der)
    if not isinstance(key, ed25519.Ed25519PublicKey):
        raise Reject("receipt key must be Ed25519")
    return digest(der), key


def response_descriptor(request, status, body, content_type):
    raw = json_bytes({"schema": "diet-response-v1", "request_digest": digest(request),
                      "status": status, "content_type": content_type,
                      "content_encoding": "identity", "body_sha256": digest(body)})
    validate_response_descriptor(raw, request, status, body)
    return raw


def validate_response_descriptor(raw, request, status, body):
    if len(raw) > 4096:
        raise Reject("response descriptor too large")
    d = parse(raw)
    fields(d, "schema request_digest status content_type content_encoding body_sha256")
    ct = d["content_type"]
    if (d["schema"] != "diet-response-v1" or d["request_digest"] != digest(request)
            or type(d["status"]) is not int or not 200 <= d["status"] <= 599
            or d["status"] != status or d["content_encoding"] != "identity"
            or d["body_sha256"] != digest(body)
            or (ct is not None and (not isinstance(ct, str) or not ct or len(ct) > 1024
                                    or any(ord(c) < 32 or ord(c) == 127 for c in ct)))):
        raise Reject("response commitment mismatch")
    return d


def receipt_claim(request, response, phase, observed, snapshot, policy):
    d = parse(request)
    role, outcome = PHASES[phase]
    if (response is None) != (outcome == "outcome_unknown"):
        raise Reject("receipt phase and response disagree")
    if (policy is None) != (role == "sender_id"):
        raise Reject("receipt policy does not match signer role")
    return {"schema": RECEIPT_SCHEMA, "tx_id": d["tx_id"], "sender_id": d["sender_id"],
            "recipient_id": d["recipient_id"], "operation": d["operation"],
            "request_digest": digest(request), "response_digest": None if response is None else digest(response),
            "phase": phase, "outcome": outcome, "observed_at": stamp(observed),
            "trust_snapshot_digest": digest(snapshot), "policy_digest": None if policy is None else digest(policy)}


def receipt_evaluation_time():
    return datetime.now(timezone.utc)


def verify_receipt(token, snapshot, issuer_key, request, response, phase, policy=None):
    """Validate exact historical assertion; never accept it as current trust."""
    if len(token) > 16384:
        raise Reject("receipt too large")
    parts = token.decode("ascii").split(".")
    if len(parts) != 3:
        raise Reject("compact receipt required")
    header, payload, _ = [unb64(part) for part in parts]
    h = parse(header)
    hint = parse(payload)
    fields(h, "alg kid typ")
    fields(hint, "schema tx_id sender_id recipient_id operation request_digest response_digest phase outcome observed_at trust_snapshot_digest policy_digest")
    observed = receipt_time(hint["observed_at"])
    if observed > receipt_evaluation_time() + timedelta(seconds=5):
        raise Reject("receipt observation in the future")
    directory = verify_directory(snapshot, issuer_key, at=observed)
    d = parse(request)
    role, outcome = PHASES[phase]
    if d["sender_id"] == d["recipient_id"] or any(member(directory, d[r])["operation"] != d["operation"] for r in ("sender_id", "recipient_id")):
        raise Reject("receipt participant/operation mismatch")
    kid, key = receipt_key(directory, d[role])
    if h != {"alg": RECEIPT_ALG, "kid": kid, "typ": RECEIPT_SCHEMA}:
        raise Reject("receipt protected header mismatch")
    claim = parse(receipt_engine().decode_complete(token, key=key, algorithms=[RECEIPT_ALG])["payload"])
    expected = {"schema": RECEIPT_SCHEMA, "tx_id": d["tx_id"], "sender_id": d["sender_id"],
                "recipient_id": d["recipient_id"], "operation": d["operation"],
                "request_digest": digest(request), "response_digest": None if response is None else digest(response),
                "phase": phase, "outcome": outcome, "trust_snapshot_digest": digest(snapshot)}
    if any(claim[k] != v for k, v in expected.items()) or (response is None) != (outcome == "outcome_unknown"):
        raise Reject("receipt claim mismatch")
    if role == "sender_id":
        if claim["policy_digest"] is not None:
            raise Reject("sender receipt must not claim recipient policy")
    else:
        hex_digest(claim["policy_digest"])
        if policy is not None and claim["policy_digest"] != digest(policy):
            raise Reject("receipt policy artifact mismatch")
    return claim


def result_evidence(raw_response, receipt, snapshot, policy=None):
    evidence = {"schema": RESULT_SCHEMA, "response_descriptor": b64(raw_response),
                "receipt": receipt.decode("ascii"), "directory": snapshot.decode("ascii")}
    if policy is not None:
        evidence["policy_base64url"] = b64(policy)
    return evidence


def validate_result_evidence(evidence, issuer_key, request, status, body, *, recipient=False):
    fields(evidence, "schema response_descriptor receipt directory" + (" policy_base64url" if recipient else ""))
    if evidence["schema"] != RESULT_SCHEMA:
        raise Reject("missing signed result evidence")
    raw_response = unb64(evidence["response_descriptor"])
    validate_response_descriptor(raw_response, request, status, body)
    policy = unb64(evidence["policy_base64url"]) if recipient else None
    verify_receipt(evidence["receipt"].encode("ascii"), evidence["directory"].encode("ascii"),
                   issuer_key, request, raw_response, "recipient_result", policy)
    return raw_response


def required_header(response, name):
    values = response.headers.get_all(name, [])
    if len(values) != 1 or not values[0]:
        raise Reject("missing or ambiguous receipt evidence header")
    return values[0]


class Peer:
    def __init__(self, root, *, provision=False):
        self.root = Path(root)
        cfg = parse((self.root / "participant.json").read_bytes())
        fields(cfg, "participant_id backend")
        self.id = identifier(cfg["participant_id"])
        self.backend = None if cfg["backend"] is None else endpoint(cfg["backend"], "http")
        self.key = (self.root / "directory.pub.pem").read_bytes()
        self.der = local_der(self.root / "transport.crt")
        db, pin = self.root / "ledger.sqlite", self.root / "ledger.pin"
        if provision:
            raw = (self.root / "directory.jws").read_bytes()
            directory = verify_directory(raw, self.key)
            bind(directory, self.der, self.id)
            self.ledger = Ledger.initialize(db, self.id, pin)
            with self.ledger._write() as conn:
                conn.execute("CREATE TABLE peer_trust (slot INTEGER PRIMARY KEY CHECK(slot=1), generation INTEGER NOT NULL, digest TEXT NOT NULL, signed BLOB NOT NULL)")
                conn.execute("INSERT INTO peer_trust VALUES (1,?,?,?)", (directory["generation"], digest(raw), raw))
        else:
            self.ledger = Ledger(db, self.id, pin)
        self.trust()

    def trust(self):
        directory, raw = self.trust_material()
        return directory, digest(raw)

    def trust_material(self):
        raw = (self.root / "directory.jws").read_bytes()
        directory = verify_directory(raw, self.key)
        h, generation = digest(raw), directory["generation"]
        # Reuse the ledger's continuity-checked short write transaction. No I/O
        # across the transaction; never create trust state on a normal restart.
        with self.ledger._write() as conn:
            prior = conn.execute("SELECT generation,digest,signed FROM peer_trust WHERE slot=1").fetchone()
            if not prior or digest(prior[2]) != prior[1]:
                raise ContinuityError("trust watermark missing or corrupt")
            if generation < prior[0] or (generation == prior[0] and h != prior[1]):
                raise Reject("directory rollback or same-generation substitution")
            if generation > prior[0]:
                conn.execute("UPDATE peer_trust SET generation=?,digest=?,signed=? WHERE slot=1", (generation, h, raw))
        # A newer signed snapshot can withdraw this participant itself. Persist
        # the watermark first so restoring the older file cannot undo withdrawal.
        bind(directory, self.der, self.id)
        return directory, raw

    def authorize(self, der, expected=None):
        directory, snapshot = self.trust_material()
        sender = bind(directory, der, expected)
        raw = (self.root / "policy.json").read_bytes()
        p = parse(raw)
        fields(p, "schema recipient_id allow")
        if (p["schema"] != "diet-policy-v1" or p["recipient_id"] != self.id
                or not isinstance(p["allow"], list) or any(not isinstance(x, str) for x in p["allow"])):
            raise Reject("invalid local policy")
        if sender == self.id or sender not in p["allow"]:
            raise AuthorizationDenied("operation denied")
        return sender, {"trust_sha256": digest(snapshot), "policy_sha256": digest(raw),
                        "directory": snapshot.decode("ascii"), "policy_base64url": b64(raw)}

    def sign_receipt(self, request, response, phase, snapshot, policy=None):
        observed = utc()
        directory = verify_directory(snapshot, self.key, at=observed)
        claim = receipt_claim(request, response, phase, observed, snapshot, policy)
        role, _ = PHASES[phase]
        if claim[role] != self.id or claim["sender_id"] == claim["recipient_id"]:
            raise Reject("cannot sign for another participant")
        for party in ("sender_id", "recipient_id"):
            if member(directory, claim[party])["operation"] != claim["operation"]:
                raise Reject("receipt operation is not advertised")
        kid, key = receipt_key(directory, self.id)
        private = serialization.load_pem_private_key((self.root / "receipt.key").read_bytes(), password=None)
        if not isinstance(private, ed25519.Ed25519PrivateKey) or private.public_key().public_bytes_raw() != key.public_bytes_raw():
            raise Reject("local receipt key does not match signed directory")
        token = receipt_engine().encode(json_bytes(claim), private, algorithm=RECEIPT_ALG,
                                        headers={"alg": RECEIPT_ALG, "kid": kid, "typ": RECEIPT_SCHEMA}).encode("ascii")
        verify_receipt(token, snapshot, self.key, request, response, phase, policy)
        return token

    def record_unknown(self, role, request, details, refs=None):
        """Record uncertainty even if the signing key or trust is unavailable."""
        d = parse(request)
        details = dict(details)
        try:
            if role == "recipient":
                snapshot = refs["directory"].encode("ascii")
                policy = unb64(refs["policy_base64url"])
            else:
                _, snapshot = self.trust_material()
                policy = None
            token = self.sign_receipt(request, None, role + "_unknown", snapshot, policy)
            details.update(receipt=token.decode("ascii"), directory=snapshot.decode("ascii"))
            if policy is not None:
                details["policy_base64url"] = b64(policy)
        except Exception as exc:
            details["receipt_error"] = type(exc).__name__
        self.ledger.observe(role, d["sender_id"], d["tx_id"], "OUTCOME_UNKNOWN", json_bytes(details))

    def record_local_failure(self, stage, exc, sender=None, request=None):
        """Record a local failure, not a policy decision or backend observation.

        Before an authenticated descriptor and matching reservation exist there
        is no transaction to attach evidence to. Never create one for logging.
        """
        observation = "not_applicable"
        if sender is not None and request is not None:
            try:
                tx = parse(request)["tx_id"]
                row = self.ledger.get(sender, tx)
                if row is not None and row["descriptor"] == request and row["digest"] == digest(request):
                    details = {"stage": stage, "error_type": type(exc).__name__,
                               "result_committed": row["result"] is not None}
                    self.ledger.observe("recipient", sender, tx, "LOCAL_FAILURE", json_bytes(details))
                    observation = "persisted"
            except Exception as record_error:
                observation = "unavailable"
                print(f"recipient_observation_failure={type(record_error).__name__}", file=sys.stderr, flush=True)
        print(f"recipient_local_failure stage={stage} error={type(exc).__name__} observation={observation}",
              file=sys.stderr, flush=True)

    def recorded_evidence(self, sender, tx, request, result):
        row = self.ledger.get(sender, tx)
        if row is None or row["descriptor"] != request or row["digest"] != digest(request) or row["result"] != result:
            raise ContinuityError("inconsistent durable result")
        records = [raw for kind, raw in row["observations"] if kind == "RESULT_RECORDED"]
        if len(records) != 1:
            raise ContinuityError("missing or ambiguous durable receipt")
        evidence = parse(records[0])
        validate_result_evidence(evidence, self.key, request, *result, recipient=True)
        return evidence

    def tls(self, server=False):
        if local_der(self.root / "transport.crt") != self.der:
            raise Reject("transport certificate changed; restart required")
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER if server else ssl.PROTOCOL_TLS_CLIENT)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.verify_mode = ssl.CERT_REQUIRED
        ctx.load_verify_locations(cafile=str(self.root / "ca.crt"))
        ctx.load_cert_chain(str(self.root / "transport.crt"), str(self.root / "transport.key"))
        if not server:
            ctx.check_hostname = True
        return ctx

    def send(self, recipient, raw, body):
        directory, h = self.trust()
        intended = member(directory, recipient)
        if recipient == self.id:
            raise Reject("self exchange unsupported")
        d = validate_descriptor(raw, self.id, recipient, body)
        tx = d["tx_id"]
        self.ledger.record_sender_intent(tx, recipient, raw)
        host, port = endpoint(intended["endpoint"])
        conn = None
        validated_durable = False
        try:
            conn = http.client.HTTPSConnection(host, port, context=self.tls(), timeout=40)
            conn.connect()  # Normal CA/hostname checks before any HTTP bytes.
            directory, h = self.trust()
            if member(directory, recipient)["endpoint"] != intended["endpoint"]:
                raise Reject("recipient endpoint changed before send")
            peer_der = conn.sock.getpeercert(binary_form=True)
            bind(directory, peer_der, recipient)
            conn.request("POST", TARGET, body, {"Content-Type": "application/json", "Connection": "close",
                         "X-DIET-Descriptor": b64(raw)})
            response = conn.getresponse()
            outcome = response.getheader("X-DIET-Outcome")
            lengths = response.headers.get_all("Content-Length", [])
            if (len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,7}", lengths[0])
                    or int(lengths[0]) > MAX_RESPONSE or response.getheader("Transfer-Encoding") is not None
                    or response.headers.get_all("X-DIET-Outcome", []) != [outcome]
                    or response.getheader("Content-Type") != "application/octet-stream"
                    or response.getheader("Content-Encoding", "identity").lower() != "identity"):
                raise Reject("unexpected peer response framing")
            data = response.read(MAX_RESPONSE + 1)
            if (len(data) != int(lengths[0]) or response.length != 0
                    or outcome not in {"recorded", "pending", "unknown", "denied", "collision", "invalid"}):
                raise Reject("unrecognized or incomplete peer response")
            details = {"status": response.status, "outcome": outcome, "request_sha256": digest(raw),
                       "trust_sha256": h, "response_sha256": digest(data)}
            if outcome == "recorded":
                if response.headers.get_all("X-DIET-Body-SHA256", []) != [digest(data)]:
                    raise Reject("peer body digest mismatch")
                evidence = result_evidence(
                    unb64(required_header(response, "X-DIET-Response-Descriptor")),
                    required_header(response, "X-DIET-Receipt").encode("ascii"),
                    required_header(response, "X-DIET-Directory").encode("ascii"))
                raw_response = validate_result_evidence(evidence, self.key, raw, response.status, data)
                details["body_base64url"] = b64(data)
                # This commit must succeed before using the sender signing key.
                self.ledger.observe("sender", self.id, tx, "RECIPIENT_RECEIPT_VALIDATED",
                                    json_bytes(dict(details, evidence=evidence)))
                validated_durable = True
                current, snapshot = self.trust_material()
                bind(current, peer_der, recipient)
                token = self.sign_receipt(raw, raw_response, "sender_observed", snapshot)
                details.update(receipt=token.decode("ascii"), directory=snapshot.decode("ascii"),
                               trust_sha256=digest(snapshot), response_descriptor=evidence["response_descriptor"],
                               recipient_receipt_sha256=digest(evidence["receipt"].encode("ascii")))
                self.ledger.observe("sender", self.id, tx, "RESULT_OBSERVED", json_bytes(details))
            else:
                if data or any(response.headers.get_all(name) for name in ("X-DIET-Receipt", "X-DIET-Directory", "X-DIET-Response-Descriptor")):
                    raise Reject("non-result response carried result evidence")
                if outcome in {"pending", "unknown"}:
                    self.record_unknown("sender", raw, details)
                else:
                    self.ledger.observe("sender", self.id, tx, "PEER_REJECTION", json_bytes(details))
            return response.status, outcome, data
        except Exception as exc:
            try:
                failure = {"request_sha256": digest(raw), "error_type": type(exc).__name__}
                if validated_durable:
                    self.ledger.observe("sender", self.id, tx, "EVIDENCE_FAILURE", json_bytes(failure))
                else:
                    self.record_unknown("sender", raw, failure)
            except Exception as record_error:
                print(f"sender_observation_failure={type(record_error).__name__}", file=sys.stderr, flush=True)
            raise
        finally:
            if conn is not None:
                conn.close()

    def dispatch(self, body):
        if self.backend is None:
            raise Reject("no recipient backend configured")
        conn = http.client.HTTPConnection(*self.backend, timeout=30)
        try:
            conn.request("POST", TARGET, body, {"Content-Type": "application/json", "Accept": "application/json", "Connection": "close"})
            response = conn.getresponse()
            # A close-delimited response cannot establish completion after a
            # connection failure. Require explicit length or chunked framing.
            length = response.length
            lengths = response.headers.get_all("Content-Length", [])
            if lengths and (len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,7}", lengths[0])):
                raise Reject("invalid backend content length")
            if not response.chunked and (length is None or length > MAX_RESPONSE):
                raise Reject("backend response must have bounded explicit framing")
            if response.chunked and response.getheader("Content-Length") is not None:
                raise Reject("ambiguous backend response framing")
            data = response.read(MAX_RESPONSE + 1)
            if (len(data) > MAX_RESPONSE or response.length not in (None, 0)
                    or (length is not None and len(data) != length)
                    or response.getheader("Content-Encoding", "identity").lower() != "identity"
                    or not 200 <= response.status <= 599):
                raise Reject("unsupported or incomplete backend response")
            if len(response.headers.get_all("Content-Type", [])) > 1 or len(response.headers.get_all("Content-Encoding", [])) > 1:
                raise Reject("ambiguous backend content metadata")
            return response.status, data, response.getheader("Content-Type")
        finally:
            conn.close()

    def server(self, address):
        return PeerServer(address, self)


class PeerServer(HTTPServer):
    def __init__(self, address, peer):
        self.peer = peer
        self.context = peer.tls(server=True)
        super().__init__(address, Handler)

    def handle_error(self, request, client_address):
        print(f"peer_handler_error={type(sys.exc_info()[1]).__name__}", file=sys.stderr, flush=True)

    def get_request(self):
        raw, address = super().get_request()
        raw.settimeout(10)
        try:
            return self.context.wrap_socket(raw, server_side=True), address
        except BaseException:
            raw.close()
            raise


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"  # Never reuse a TLS connection for another operation.

    def log_message(self, *_):
        pass  # Never log headers, credentials, or clinical bytes.

    def reply(self, status, outcome, body=b"", evidence=None):
        self.close_connection = True
        self.send_response(status)
        self.send_header("Connection", "close")
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-DIET-Outcome", outcome)
        self.send_header("X-DIET-Body-SHA256", digest(body))
        if evidence is not None:
            self.send_header("X-DIET-Response-Descriptor", evidence["response_descriptor"])
            self.send_header("X-DIET-Receipt", evidence["receipt"])
            self.send_header("X-DIET-Directory", evidence["directory"])
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        peer = self.server.peer
        der = self.connection.getpeercert(binary_form=True)
        try:
            sender, refs = peer.authorize(der)
        except AuthorizationDenied:
            self.reply(403, "denied")
            return
        except Exception as exc:
            peer.record_local_failure("initial_authorization", exc)
            self.reply(502, "unknown")
            return
        try:
            allowed = {"host", "accept-encoding", "connection", "content-type", "content-length", "x-diet-descriptor"}
            if (self.path != TARGET or any(k.lower() not in allowed for k in self.headers)
                    or any(len(self.headers.get_all(k)) != 1 for k in self.headers)
                    or self.headers.get("Content-Type") != "application/json"
                    or self.headers.get("Accept-Encoding", "identity") != "identity"):
                raise Reject("unsupported HTTP profile")
            length = self.headers.get("Content-Length", "")
            if not re.fullmatch(r"[0-9]{1,7}", length) or not 0 < int(length) <= MAX_BODY:
                raise Reject("invalid content length")
            raw = unb64(self.headers.get("X-DIET-Descriptor"))
            d = validate_descriptor(raw, sender, peer.id)
            body = self.rfile.read(int(length))
            if len(body) != int(length):
                raise Reject("incomplete request")
            validate_descriptor(raw, sender, peer.id, body)
        except Exception:
            self.reply(400, "invalid")
            return
        tx = d["tx_id"]
        try:
            sender, refs = peer.authorize(der, sender)
        except AuthorizationDenied:
            self.reply(403, "denied")
            return
        except Exception as exc:
            peer.record_local_failure("post_validation_authorization", exc, sender, raw)
            self.reply(502, "unknown")
            return
        state = None
        stage = "reservation"
        dispatch_attempted = False
        try:
            # The recipient ledger is authoritative for new work vs retrieval.
            # Evaluate the window after acquiring the reservation write lock,
            # and only for an absent transaction; exact prior rows still apply.
            state, result = peer.ledger.reserve(sender, tx, raw, admit_new=lambda: admission_open(d))
            if state == "NOT_ADMITTED":
                self.reply(400, "invalid")
                return
            if state == "PENDING_OR_UNKNOWN":
                self.reply(409, "pending")
                return
            if state == "NEW":
                stage = "authorized_observation"
                peer.ledger.observe("recipient", sender, tx, "AUTHORIZED", json_bytes(refs))
                stage = "backend_dispatch"
                dispatch_attempted = True
                status, response, content_type = peer.dispatch(body)
                stage = "backend_metadata"
                peer.ledger.observe("recipient", sender, tx, "BACKEND_METADATA", json_bytes({"content_type": content_type, "content_encoding": "identity"}))
                stage = "receipt_preparation"
                raw_response = response_descriptor(raw, status, response, content_type)
                snapshot = refs["directory"].encode("ascii")
                policy = unb64(refs["policy_base64url"])
                token = peer.sign_receipt(raw, raw_response, "recipient_result", snapshot, policy)
                evidence = result_evidence(raw_response, token, snapshot, policy)
                validate_result_evidence(evidence, peer.key, raw, status, response, recipient=True)
                stage = "result_commit"
                peer.ledger.record_result(sender, tx, status, response, result_details=json_bytes(evidence))
                result = (status, response)
                state = "RECORDED"
            stage = "recorded_evidence"
            evidence = peer.recorded_evidence(sender, tx, raw, result)
        except CollisionError:
            self.reply(409, "collision")
            return
        except Exception as exc:
            print(f"peer_unknown={type(exc).__name__} stage={stage}", file=sys.stderr, flush=True)
            if state == "NEW" and dispatch_attempted:
                try:
                    peer.record_unknown("recipient", raw, {"stage": stage, "error_type": type(exc).__name__}, refs)
                except Exception as record_error:
                    print(f"peer_observation_failure={type(record_error).__name__}", file=sys.stderr, flush=True)
            else:
                peer.record_local_failure(stage, exc, sender, raw)
            self.reply(502, "unknown")
            return
        try:
            peer.authorize(der, sender)  # Including cached results; check again before release.
        except AuthorizationDenied:
            self.reply(403, "denied")
            return
        except Exception as exc:
            peer.record_local_failure("release_authorization", exc, sender, raw)
            self.reply(502, "unknown")
            return
        try:
            self.reply(result[0], "recorded", result[1], evidence)
        except Exception as exc:
            # Authorization succeeded, but delivery can fail after partial
            # transmission. Keep the committed result; do not send a second reply.
            peer.record_local_failure("result_delivery", exc, sender, raw)
            raise
