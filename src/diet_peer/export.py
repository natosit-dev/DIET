"""Explicit historical public-artifact export; no live trust gate or private keys."""
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from diet_ledger import Ledger, MissingTransaction
from diet_ledger.ledger import digest
from .peer import fields, identifier, json_bytes, parse, unb64


def export_public(root, role, other, tx, destination):
    root, destination = Path(root), Path(destination)
    cfg = parse((root / "participant.json").read_bytes())
    fields(cfg, "participant_id backend")
    own = identifier(cfg["participant_id"])
    identifier(other)
    identifier(tx)
    if role not in {"sender", "recipient"} or own == other:
        raise ValueError("explicit distinct peer and role required")
    ledger = Ledger(root / "ledger.sqlite", own, root / "ledger.pin")
    party = own if role == "sender" else other
    # Export a consistent, participant-local durable observation snapshot.
    with ledger._connect() as db, db:
        db.execute("BEGIN")
        if role == "sender":
            row = db.execute("SELECT descriptor,digest FROM sender_intents WHERE tx_id=? AND recipient_id=?",
                             (tx, other)).fetchone()
        else:
            row = db.execute("SELECT descriptor,digest FROM recipient_transactions WHERE tx_id=? AND sender_id=?",
                             (tx, other)).fetchone()
        if row is None:
            raise MissingTransaction("transaction absent")
        events = db.execute("SELECT id,kind,details FROM observations WHERE role=? AND party_id=? AND tx_id=? ORDER BY id",
                            (role, party, tx)).fetchall()
    request, request_hash = row
    if digest(request) != request_hash:
        raise ValueError("request descriptor digest mismatch")
    issuer = (root / "directory.pub.pem").read_bytes()
    public = serialization.load_pem_public_key(issuer)
    if not isinstance(public, ec.EllipticCurvePublicKey) or not isinstance(public.curve, ec.SECP256R1):
        raise ValueError("pinned P-256 public key required")
    destination.mkdir(mode=0o700)  # Never overwrite an export.
    manifest = {"schema": "diet-public-evidence-v1", "role": role, "participant_id": own,
                "peer_id": other, "tx_id": tx, "artifacts": {}, "observations": [],
                "limits": ["Public verification material only; not independent trust or expectation.",
                           "No clinical bodies, private keys, ledger files or credentials exported."]}

    def artifact(prefix, suffix, data):
        h = digest(data)
        name = prefix + "-" + h + suffix
        if name not in manifest["artifacts"]:
            (destination / name).write_bytes(data)
            manifest["artifacts"][name] = h
        return name

    def compact(value, limit):
        raw = value.encode("ascii")
        if len(raw) > limit or len(raw.split(b".")) != 3:
            raise ValueError("invalid compact artifact")
        for part in value.split("."):
            unb64(part)
        return raw

    def extract(details, entry):
        if "directory" in details:
            entry["directory"] = artifact("directory", ".jws", compact(details["directory"], 32768))
        if "receipt" in details:
            entry["receipt"] = artifact("receipt", ".jws", compact(details["receipt"], 16384))
        if "response_descriptor" in details:
            raw = unb64(details["response_descriptor"])
            fields(parse(raw), "schema request_digest status content_type content_encoding body_sha256")
            entry["response_descriptor"] = artifact("response", ".json", raw)
        if "policy_base64url" in details:
            raw = unb64(details["policy_base64url"])
            fields(parse(raw), "schema recipient_id allow")
            entry["policy"] = artifact("policy", ".json", raw)
        if "receipt_error" in details:
            entry["unsigned_receipt_error"] = details["receipt_error"]

    manifest["request_descriptor"] = artifact("request", ".json", request)
    manifest["issuer_public_key"] = artifact("issuer-public", ".pem", issuer)
    for event_id, kind, raw in events:
        entry = {"id": event_id, "kind": kind}
        if kind in {"AUTHORIZED", "RESULT_RECORDED", "RECIPIENT_RECEIPT_VALIDATED", "RESULT_OBSERVED", "OUTCOME_UNKNOWN"}:
            # Pre-D3 RESULT_RECORDED contains a bare body digest. Preserve it as
            # an unsigned event, never manufacture a historical receipt.
            if kind == "RESULT_RECORDED" and len(raw) == 64:
                entry["legacy_unsigned_result"] = True
            else:
                details = parse(raw)
                extract(details["evidence"] if kind == "RECIPIENT_RECEIPT_VALIDATED" else details, entry)
        manifest["observations"].append(entry)
    (destination / "manifest.json").write_bytes(json_bytes(manifest))
    return manifest
