"""Explicit offline synthetic provisioning using OpenSSL and the pinned JWS library."""
import argparse
import os
import shutil
import subprocess
import uuid
from datetime import timedelta
from pathlib import Path

import jwt
from cryptography.hazmat.primitives import serialization
from diet_ledger.ledger import digest
from .peer import HEADER, OP, Peer, b64, endpoint, json_bytes, local_der, stamp, utc


def openssl(*args):
    subprocess.run(["openssl", *map(str, args)], check=True, capture_output=True)


def ca(root):
    root.mkdir(mode=0o700)
    openssl("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes",
            "-keyout", root / "ca.key", "-out", root / "ca.crt", "-days", "2", "-subj", "/CN=DIET synthetic test CA",
            "-addext", "basicConstraints=critical,CA:TRUE,pathlen:0", "-addext", "keyUsage=critical,keyCertSign,cRLSign")
    openssl("genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256", "-out", root / "directory.key")
    openssl("pkey", "-in", root / "directory.key", "-pubout", "-out", root / "directory.pub.pem")


def issue_transport(authority, root, participant, hostname):
    root.mkdir(mode=0o700)
    openssl("req", "-new", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes",
            "-keyout", root / "transport.key", "-out", root / "transport.csr", "-subj", f"/CN={participant}")
    ext = root / "transport.ext"
    ext.write_text(f"basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=serverAuth,clientAuth\nsubjectAltName=DNS:{hostname}\n")
    openssl("x509", "-req", "-in", root / "transport.csr", "-CA", authority / "ca.crt", "-CAkey", authority / "ca.key",
            "-set_serial", "0x" + uuid.uuid4().hex, "-days", "2", "-extfile", ext, "-out", root / "transport.crt")
    ext.unlink()
    (root / "transport.csr").unlink()
    shutil.copyfile(authority / "ca.crt", root / "ca.crt")


def sign(authority, directory):
    return jwt.api_jws.encode(json_bytes(directory), (authority / "directory.key").read_bytes(),
                              algorithm="ES256", headers=HEADER).encode("ascii")


def provision(root, sender_endpoint, recipient_endpoint, backend):
    root = Path(root)
    root.mkdir(mode=0o700)  # Refuse existing state rather than re-enroll.
    authority = root / "authority"
    ca(authority)
    members = []
    for pid, ep, target, allow in [("sender-A", sender_endpoint, None, []), ("recipient-B", recipient_endpoint, backend, ["sender-A"])]:
        p = root / pid
        issue_transport(authority, p, pid, endpoint(ep)[0])
        openssl("genpkey", "-algorithm", "ED25519", "-out", p / "receipt.key")
        openssl("pkey", "-in", p / "receipt.key", "-pubout", "-out", p / "receipt.pub.pem")
        receipt = serialization.load_pem_public_key((p / "receipt.pub.pem").read_bytes()).public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        members.append({"participant_id": pid, "endpoint": ep, "certificate_sha256": digest(local_der(p / "transport.crt")),
                        "receipt_public_key": b64(receipt), "operation": OP})
        shutil.copyfile(authority / "directory.pub.pem", p / "directory.pub.pem")
        (p / "participant.json").write_bytes(json_bytes({"participant_id": pid, "backend": target}))
        (p / "policy.json").write_bytes(json_bytes({"schema": "diet-policy-v1", "recipient_id": pid, "allow": allow}))
    now = utc()
    directory = {"schema": "diet-directory-v1", "issuer": "diet-test-directory", "generation": 1,
                 "valid_from": stamp(now), "valid_until": stamp(now + timedelta(hours=1)), "members": members}
    raw = sign(authority, directory)
    for m in members:
        p = root / m["participant_id"]
        (p / "directory.jws").write_bytes(raw)
        Peer(p, provision=True)
    return directory


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("sender_endpoint")
    parser.add_argument("recipient_endpoint")
    parser.add_argument("backend")
    args = parser.parse_args()
    provision(args.root, args.sender_endpoint, args.recipient_endpoint, args.backend)
