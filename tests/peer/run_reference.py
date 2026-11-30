"""Opt-in P-019 experiment while the already-tested D2b stack is alive.

No Docker socket or authority private material is mounted in runtime edges.
No bypass of the actual payer's response or backend-side access-log predicate.
"""
import base64
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
PATH = "/cds-services/encounter-start-crd"


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def strict_config(raw):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("duplicate config key")
            result[key] = value
        return result

    def invalid(value):
        raise ValueError("nonstandard config number")

    return json.loads(raw.decode("utf-8"), object_pairs_hook=pairs, parse_constant=invalid)


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n", encoding="utf-8")


def docker(*args, timeout=60, expected=0, output=None):
    result = subprocess.run(["docker", *map(str, args)], capture_output=True, timeout=timeout)
    if output:
        output.write_bytes(result.stdout)
        output.with_suffix(output.suffix + ".stderr.txt").write_bytes(result.stderr)
        save(output.with_suffix(output.suffix + ".exit.json"), {"exit": result.returncode})
    if result.returncode != expected:
        raise RuntimeError(f"docker {args[0]} exit {result.returncode}, expected {expected}; see evidence")
    return result.stdout


def inspect(name):
    return json.loads(docker("inspect", name))[0]


def network_ip(container, network):
    ip = container["NetworkSettings"]["Networks"][network]["IPAddress"]
    if not ip:
        raise RuntimeError("missing observed container address")
    return ip


def access(out, phase, ip):
    path = out / f"payer-{phase}-access.txt"
    docker("cp", "br-payer:/tmp/diet-access/access.log", path, output=out / f"copy-{phase}.log")
    matches = []
    for line in path.read_text().splitlines():
        fields = line.split()
        if len(fields) >= 5 and fields[0] in {ip, "::ffff:" + ip} and fields[1:3] == ["POST", PATH]:
            matches.append(fields)
    return matches


def ledger_summary(path, role):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db, db:
        events = db.execute("SELECT tx_id,kind FROM observations WHERE role=? ORDER BY id", (role,)).fetchall()
        trust = db.execute("SELECT generation,digest FROM peer_trust WHERE slot=1").fetchone()
        if role == "sender":
            rows = db.execute("SELECT tx_id,recipient_id,digest FROM sender_intents ORDER BY tx_id").fetchall()
        else:
            rows = [(tx, sender, request_hash, status, digest(body) if body is not None else None)
                    for tx, sender, request_hash, status, body in db.execute("SELECT tx_id,sender_id,digest,result_status,result_bytes FROM recipient_transactions ORDER BY tx_id")]
    return {"events": events, "trust": trust, "rows": rows}


def run(evidence):
    out = evidence / "p019"
    out.mkdir()
    body = (evidence / "p019-request.json").read_bytes()
    selected = strict_config((ROOT / "config/peer-experiment.json").read_bytes())
    if set(selected) != {"schema_version", "base_image", "sender_endpoint", "recipient_endpoint", "backend"} or type(selected["schema_version"]) is not int or selected["schema_version"] != 1:
        raise ValueError("unexpected peer experiment config")
    if any(not isinstance(selected[k], str) or not selected[k] for k in ("base_image", "sender_endpoint", "recipient_endpoint", "backend")):
        raise ValueError("invalid peer experiment selection")
    if not re.fullmatch(r"[^\s]+@sha256:[0-9a-f]{64}", selected["base_image"]):
        raise ValueError("expected immutable peer base image")
    save(out / "selected-config.json", selected)
    state_root = ROOT / "state"
    state_root.mkdir(exist_ok=True)
    workspace = Path(tempfile.mkdtemp(prefix="p019-", dir=state_root))
    state = workspace / "provisioned"
    suffix = uuid.uuid4().hex[:12]
    net, sender, recipient = (f"diet-p019-{kind}-{suffix}" for kind in ("peer", "a", "b"))
    started, network_created = [], False
    failures = []
    summary = {"status": "FAIL", "scope": "synthetic CRD, direct authenticated DIET edges, bilateral signed observations; no production or clinical conformance claim",
               "request_body_sha256": digest(body)}
    try:
        # Never send ignored runtime state, upstream checkout or credentials as a build context.
        with tempfile.TemporaryDirectory(prefix="diet-peer-build-") as tmp:
            context = Path(tmp)
            for name in ("Dockerfile", "requirements.txt"):
                shutil.copyfile(ROOT / "deploy/peer" / name, context / name)
            for package in ("diet_peer", "diet_ledger", "diet_verify"):
                shutil.copytree(ROOT / "src" / package, context / "src" / package, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            docker("build", "--build-arg", "BASE_IMAGE=" + selected["base_image"], "--iidfile", out / "image-id.txt", context,
                   timeout=900, output=out / "image-build.log")
        image = (out / "image-id.txt").read_text().strip()
        user = f"{os.getuid()}:{os.getgid()}"
        locked = ["--user", user, "--cap-drop", "ALL", "--security-opt", "no-new-privileges"]
        docker("run", "--rm", "--pull", "never", "--network", "none", *locked, image, "python", "-c",
               "import ssl,sqlite3,sys,jwt,cryptography; print(sys.version, sqlite3.sqlite_version, ssl.OPENSSL_VERSION, jwt.__version__, cryptography.__version__)", output=out / "versions.txt")
        docker("run", "--rm", "--pull", "never", "--network", "none", *locked, image, "openssl", "version", output=out / "openssl-version.txt")
        docker("run", "--rm", "--pull", "never", "--network", "none", *locked, image, "python", "-c",
               "from cryptography.hazmat.backends.openssl.backend import backend; print(backend.openssl_version_text())",
               output=out / "cryptography-openssl-version.txt")
        docker("run", "--rm", "--pull", "never", "--network", "none", *locked, image, "python", "-m", "pip", "freeze",
               output=out / "python-packages.txt")
        docker("run", "--rm", "--pull", "never", "--network", "none", *locked,
               "--mount", f"type=bind,source={workspace},target=/experiment", image,
               "python", "-m", "diet_peer.provision", "/experiment/provisioned", selected["sender_endpoint"], selected["recipient_endpoint"], selected["backend"],
               output=out / "provision.log")
        a, b = state / "sender-A", state / "recipient-B"
        public = out / "public"
        public.mkdir()
        # Independently selected pinned public trust material, before the exchange;
        # never bootstrap verifier trust from a receipt or exported directory.
        shutil.copyfile(a / "directory.pub.pem", public / "issuer.pem")
        # Test-only issuer is deliberately unavailable. The local public roots and
        # signed snapshot remain; each runtime mounts only its own participant.
        shutil.rmtree(state / "authority")
        summary["authority_removed_before_exchange"] = not (state / "authority").exists()
        (a / "request.json").write_bytes(body)
        payer = inspect("br-payer")
        private = [n for n in payer["NetworkSettings"]["Networks"] if n.endswith("_payer-private")]
        if len(private) != 1:
            raise RuntimeError("expected existing payer-private network")
        private = private[0]
        docker("network", "create", "--internal", net, output=out / "network-create.log")
        network_created = True
        for name, directory, ep, command in [
                (recipient, b, selected["recipient_endpoint"], ["python", "-m", "diet_peer", "/peer", "serve"]),
                (sender, a, selected["sender_endpoint"], ["python", "-c", "import time; time.sleep(3600)"])]:
            # Register names before run to allow cleanup even if docker returns an error.
            started.append(name)
            docker("run", "-d", "--name", name, "--pull", "never", *locked,
                   "--network", net, "--network-alias", urlsplit(ep).hostname,
                   "--mount", f"type=bind,source={directory},target=/peer", image, *command,
                   output=out / f"start-{directory.name}.log")
        docker("network", "connect", private, recipient, output=out / "connect-payer-private.log")
        for _ in range(30):
            if b"READY" in docker("logs", recipient):
                break
            if not inspect(recipient)["State"]["Running"]:
                raise RuntimeError("recipient stopped before readiness")
            time.sleep(1)
        else:
            raise RuntimeError("recipient readiness timeout")
        ca, cb = inspect(sender), inspect(recipient)
        nsa, nsb = [docker("exec", name, "python", "-c", "import os; print(os.readlink('/proc/self/ns/net'))").decode().strip() for name in (sender, recipient)]
        if nsa == nsb or not nsa.startswith("net:[") or not nsb.startswith("net:["):
            raise RuntimeError("participant namespace separation not observed")
        if set(ca["NetworkSettings"]["Networks"]) != {net} or set(cb["NetworkSettings"]["Networks"]) != {net, private}:
            raise RuntimeError("unexpected peer topology")
        source_ip = network_ip(cb, private)
        save(out / "topology.json", {"sender_container": ca["Id"], "recipient_container": cb["Id"], "sender_namespace": nsa,
             "recipient_namespace": nsb, "sender_peer_ip": network_ip(ca, net), "recipient_peer_ip": network_ip(cb, net),
             "recipient_backend_ip": source_ip, "payer_backend_ip": network_ip(payer, private), "peer_network": net,
             "payer_network": private, "authority_mounted": False})
        before = access(out, "before", source_ip)
        tx = uuid.uuid4().hex
        cli = ["exec", sender, "python", "-m", "diet_peer", "/peer"]
        docker(*cli, "freeze", "recipient-B", tx, "/peer/request.json", "/peer/descriptor.json", output=out / "freeze.log")
        shutil.copyfile(a / "descriptor.json", out / "request-descriptor.json")
        first = json.loads(docker(*cli, "send", "recipient-B", "/peer/request.json", "/peer/descriptor.json", "/peer/first.bin", timeout=60, output=out / "first.json"))
        raw = (a / "first.bin").read_bytes()
        (out / "first-response.bin").write_bytes(raw)
        after = access(out, "first", source_ip)
        summary.update({"first": first, "backend_posts_before": len(before), "backend_posts_after_first": len(after)})
        save(out / "result.json", summary)
        if first["status"] != 200 or first["outcome"] != "recorded" or not isinstance(json.loads(raw).get("cards"), list) or not json.loads(raw)["cards"]:
            raise RuntimeError("actual payer did not produce substantive CRD cards")
        if len(after) != len(before) + 1 or after[-1][3] != "200":
            raise RuntimeError("payer-side invocation not correlated to recipient edge")
        replay = json.loads(docker(*cli, "send", "recipient-B", "/peer/request.json", "/peer/descriptor.json", "/peer/replay.bin", timeout=60, output=out / "replay.json"))
        replay_body = (a / "replay.bin").read_bytes()
        (out / "replay-response.bin").write_bytes(replay_body)
        if replay != first or replay_body != raw or len(access(out, "replay", source_ip)) != len(after):
            raise RuntimeError("replay changed recorded response or dispatched again")
        # Recipient local policy change, no authority or sender change.
        policy = b / "policy.json"
        replacement = b / "policy.next"
        save(replacement, {"schema": "diet-policy-v1", "recipient_id": "recipient-B", "allow": []})
        os.replace(replacement, policy)
        denied = json.loads(docker(*cli, "send", "recipient-B", "/peer/request.json", "/peer/descriptor.json", "/peer/denied.bin", expected=1, timeout=60, output=out / "denied.json"))
        final = access(out, "denied", source_ip)
        if denied["status"] != 403 or denied["outcome"] != "denied" or (a / "denied.bin").read_bytes() or len(final) != len(after):
            raise RuntimeError("current policy did not protect cached response")
        ls, lr = ledger_summary(a / "ledger.sqlite", "sender"), ledger_summary(b / "ledger.sqlite", "recipient")
        save(out / "sender-ledger-summary.json", ls)
        save(out / "recipient-ledger-summary.json", lr)
        if ls["rows"] != [(tx, "recipient-B", first["request_sha256"])] or lr["rows"] != [(tx, "sender-A", first["request_sha256"], 200, digest(raw))]:
            raise RuntimeError("durable transaction state does not match observed exchange")
        if ls["events"] != [(tx, "INTENT"), (tx, "RECIPIENT_RECEIPT_VALIDATED"), (tx, "RESULT_OBSERVED"),
                            (tx, "RECIPIENT_RECEIPT_VALIDATED"), (tx, "RESULT_OBSERVED"), (tx, "PEER_REJECTION")] or lr["events"] != [(tx, "RESERVED"), (tx, "AUTHORIZED"), (tx, "BACKEND_METADATA"), (tx, "RESULT_RECORDED")]:
            raise RuntimeError("unexpected durable observations")
        # Export only allowlisted durable public artifacts, after policy withdrawal.
        # Separate independent verifier process gets no participant state or network.
        manifests = {}
        for container, directory, role, other in [(sender, a, "sender", "recipient-B"), (recipient, b, "recipient", "sender-A")]:
            docker("exec", container, "python", "-m", "diet_peer", "/peer", "export",
                   role, other, tx, "/peer/public-evidence", output=out / f"export-{role}.log")
            dest = public / role
            shutil.copytree(directory / "public-evidence", dest)
            manifest = json.loads((dest / "manifest.json").read_bytes())
            if set(manifest["artifacts"]) | {"manifest.json"} != {p.name for p in dest.iterdir()}:
                raise RuntimeError("unexpected exported artifact")
            for name, h in manifest["artifacts"].items():
                data = (dest / name).read_bytes()
                if digest(data) != h or b"PRIVATE KEY" in data:
                    raise RuntimeError("public evidence digest or key boundary mismatch")
            if (dest / manifest["request_descriptor"]).read_bytes() != (a / "descriptor.json").read_bytes():
                raise RuntimeError("exported request descriptor differs")
            manifests[role] = manifest
        a_validated = [x for x in manifests["sender"]["observations"] if x["kind"] == "RECIPIENT_RECEIPT_VALIDATED"]
        a_signed = [x for x in manifests["sender"]["observations"] if x["kind"] == "RESULT_OBSERVED"]
        b_signed = [x for x in manifests["recipient"]["observations"] if x["kind"] == "RESULT_RECORDED"]
        if len(a_validated) != 2 or len(a_signed) != 2 or len(b_signed) != 1:
            raise RuntimeError("missing bilateral durable receipt observations")
        r = b_signed[0]
        if any(x["receipt"] != r["receipt"] or x["response_descriptor"] != r["response_descriptor"] or x["directory"] != r["directory"]
               for x in a_validated):
            raise RuntimeError("exact recipient evidence replay differs")
        if any(x["response_descriptor"] != r["response_descriptor"] or x["directory"] != r["directory"] for x in a_signed):
            raise RuntimeError("response descriptor or directory commitments differ in same-snapshot experiment")
        response_bytes = (public / "recipient" / r["response_descriptor"]).read_bytes()
        response = strict_config(response_bytes)
        if (response["schema"] != "diet-response-v1" or response["request_digest"] != first["request_sha256"]
                or response["status"] != 200 or response["body_sha256"] != digest(raw)
                or response["content_encoding"] != "identity"):
            raise RuntimeError("actual response commitment mismatch")
        save(public / "expected.json", {"tx_id": tx, "sender_id": "sender-A", "recipient_id": "recipient-B",
                                       "operation": "crd-encounter-start-v1"})
        verified = json.loads(docker("run", "--rm", "--pull", "never", "--network", "none", *locked,
                                     "--mount", f"type=bind,source={public},target=/evidence,readonly", image,
                                     "python", "-m", "diet_verify.verify", "--issuer-key", "/evidence/issuer.pem",
                                     "--issuer-id", "diet-test-directory", "--issuer-kid", "diet-test-directory",
                                     "--expected", "/evidence/expected.json", "/evidence/recipient/" + r["directory"],
                                     "/evidence/recipient/" + r["receipt"],
                                     *["/evidence/sender/" + x["receipt"] for x in a_signed],
                                     output=out / "independent-verifier.json"))
        if verified["classification"] != "MATCH" or not verified["expected_operation_advertised_by_both"]:
            raise RuntimeError("independent verifier did not establish same-snapshot agreement")
        # Verify the exact archived policy against the already verified recipient claim.
        token = (public / "recipient" / r["receipt"]).read_bytes().split(b".")[1]
        claim = strict_config(base64.urlsafe_b64decode(token + b"=" * (-len(token) % 4)))
        if claim["policy_digest"] != digest((public / "recipient" / r["policy"]).read_bytes()):
            raise RuntimeError("archived policy artifact digest mismatch")
        summary.update({"status": "PASS", "replay": replay, "denied": denied, "backend_posts_final": len(final),
                        "cards": len(json.loads(raw)["cards"]), "verification": verified["classification"],
                        "response_descriptor_sha256": digest(response_bytes), "recipient_receipt": r["receipt"]})
    except BaseException as exc:
        summary["failure"] = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        # The parent runner still owns the original reference stack and evidence.
        for name in reversed(started):
            for args, suffix in [( ("logs", name), "logs"), (("rm", "-f", name), "remove")]:
                try:
                    docker(*args, output=out / f"{name}-{suffix}.txt")
                except Exception as exc:
                    failures.append(f"{name}/{suffix}: {exc}")
        if network_created:
            try:
                docker("network", "rm", net, output=out / "network-remove.txt")
            except Exception as exc:
                failures.append(str(exc))
        summary["cleanup_failures"] = failures
        if failures:
            summary["status"] = "FAIL"
        save(out / "result.json", summary)
        if failures and sys.exc_info()[0] is None:
            raise RuntimeError("P-019 cleanup failed; see evidence")


if __name__ == "__main__":
    run(Path(sys.argv[1]).resolve())
