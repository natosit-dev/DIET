"""Attended LAB-P1 qualification, not an operating service manager.

Run from a clean checkout after prepare-lab-backend.sh. Uses a separate Compose
project, refuses existing containers in that project, and leaves it for inspection.
Never run with real clinical data. No clinical correctness or DIET trust assertion.
"""
import argparse
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import time
import uuid

ROOT = pathlib.Path(__file__).resolve().parents[2]
WORK = ROOT / ".local/lab-p1"
COMPOSE = ["docker", "compose", "-p", "diet-lab-p1-check", "-f", "deploy/lab/compose.yaml"]
SERVICE = "br-payer"
SCENARIO = ROOT / "config/scenarios/crd/baseline.json"
HOOK = "/cds-services/encounter-start-crd"
INSPECT = ('{"id":{{json .Id}},"name":{{json .Name}},"image":{{json .Image}},'
           '"state":{{json .State}},"restart_count":{{json .RestartCount}},'
           '"networks":{{json .NetworkSettings.Networks}},"ports":{{json .NetworkSettings.Ports}}}')
IMAGE_INSPECT = ('{"id":{{json .Id}},"repo_digests":{{json .RepoDigests}},'
                 '"os":{{json .Os}},"architecture":{{json .Architecture}},'
                 '"labels":{{json .Config.Labels}}}')


def qualify(out, readiness_seconds):
    out.mkdir(parents=True, exist_ok=False)
    owned = False
    status, collection = 1, 0
    observations = []

    def save(name, value):
        (out / name).write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")

    def run(label, args, timeout=120, check=True):
        args = list(map(str, args))
        row = {"label": label, "argv": args, "exit": None}
        stdout, stderr = b"", b""
        try:
            result = subprocess.run(args, cwd=ROOT, capture_output=True, timeout=timeout)
            stdout, stderr = result.stdout, result.stderr
            row["exit"] = result.returncode
        except subprocess.TimeoutExpired as exc:
            stdout, stderr = exc.stdout or b"", exc.stderr or b""
            row["error"] = f"timeout after {timeout}s"
        except OSError as exc:
            row["error"] = str(exc)
        finally:
            (out / (label + ".stdout")).write_bytes(stdout)
            (out / (label + ".stderr")).write_bytes(stderr)
            with (out / "commands.jsonl").open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(row) + "\n")
        if check and row["exit"] != 0:
            raise RuntimeError(f"{label}: command did not succeed; see commands.jsonl")
        return row["exit"], stdout

    def compose(label, *args, **kwargs):
        return run(label, COMPOSE + list(args), **kwargs)[1]

    def state(label):
        ids = compose(label + "-id", "ps", "-a", "-q", SERVICE).decode().split()
        if len(ids) != 1:
            raise RuntimeError("expected exactly one qualification payer container")
        raw = run(label + "-inspect", ["docker", "inspect", "--format", INSPECT, ids[0]])[1]
        return json.loads(raw)

    def http(label, path, request=None):
        body = out / (label + "-body.json")
        args = ["curl", "--noproxy", "*", "--silent", "--show-error", "--connect-timeout", "3",
                "--max-time", "60" if request else "10", "--output", body, "--write-out", "%{http_code}",
                "-H", "Accept: application/fhir+json" if path == "/fhir/metadata" else "Accept: application/json"]
        if request:
            args += ["-H", "Content-Type: application/json", "--data-binary", "@" + str(request)]
        code, raw = run(label + "-curl", args + [base_url + path], timeout=70, check=False)
        http_status = raw.decode("ascii", errors="replace").strip()
        observation = {"label": label, "curl_exit": code, "http_status": http_status}
        if body.exists():
            observation["response_sha256"] = hashlib.sha256(body.read_bytes()).hexdigest()
        if request:
            observation["request_sha256"] = hashlib.sha256(request.read_bytes()).hexdigest()
        observations.append(observation)
        save("http-observations.json", observations)
        try:
            payload = json.loads(body.read_bytes()) if body.exists() else None
        except (ValueError, UnicodeError):
            payload = None
        return code, http_status, payload

    def ready(phase):
        deadline = time.monotonic() + readiness_seconds
        attempt = 0
        while time.monotonic() < deadline:
            attempt += 1
            code, http_status, body = http(f"{phase}-{attempt:03}-metadata", "/fhir/metadata")
            if code == 0 and http_status == "200" and isinstance(body, dict) and body.get("resourceType") == "CapabilityStatement":
                dcode, dstatus, discovery = http(f"{phase}-{attempt:03}-discovery", "/cds-services")
                if (dcode == 0 and dstatus == "200" and isinstance(discovery, dict)
                        and isinstance(discovery.get("services"), list)
                        and any(isinstance(s, dict) and s.get("id") == "encounter-start-crd"
                                and s.get("hook") == "encounter-start" for s in discovery["services"])):
                    save(phase + "-ready.json", {"attempt": attempt, "fhir_software": body.get("software"),
                                                "service_id": "encounter-start-crd"})
                    return
            time.sleep(3)
        raise RuntimeError(phase + ": FHIR metadata/CDS discovery readiness deadline exceeded")

    def post(label, fresh):
        request = out / (label + "-request.json")
        if fresh:
            body = json.loads(SCENARIO.read_bytes())
            body["hookInstance"] = str(uuid.uuid4())
            request.write_text(json.dumps(body, indent=2) + "\n", encoding="utf-8")
        else:
            shutil.copyfile(SCENARIO, request)
        code, http_status, payload = http(label, HOOK, request)
        # This is an application-response shape check only. Empty cards are not
        # a failure of clinical correctness; no clinical oracle is asserted.
        if code != 0 or http_status != "200" or not isinstance(payload, dict) or not isinstance(payload.get("cards"), list):
            raise RuntimeError(label + ": no accepted CDS response with a cards array; inspect raw response")
        save(label + "-summary.json", {"http_status": http_status, "cards_observed": len(payload["cards"])})

    try:
        run("source", ["git", "rev-parse", "HEAD"])
        if run("working-tree", ["git", "status", "--porcelain"])[1].strip():
            raise RuntimeError("qualification requires a clean checkout")
        run("docker-version", ["docker", "version"])
        compose("compose-version", "version")
        selection = json.loads((ROOT / "config/reference-stack.json").read_bytes())
        run("package-verification", [sys.executable, ROOT / "scripts/clinical-config.py", "verify-packages",
                                    ROOT / "config/reference-stack.json", WORK / "ig-packages",
                                    WORK / "ig-package-provenance.json"])
        shutil.copyfile(WORK / "ig-package-provenance.json", out / "ig-package-provenance.json")
        shutil.copyfile(ROOT / "config/reference-stack.json", out / "selected-reference.json")
        save("starting-revision.json", {"lab_p1_base": "67a34dd3711310b5cc3dbebe4311c3a22a0057f8"})
        # Compose configuration contains only the generated non-secret Spring
        # document, access-log settings and local paths. Do not inject credentials.
        config = json.loads(compose("effective-compose", "config", "--format", "json"))
        if config.get("name") != "diet-lab-p1-check" or set(config["services"]) != {SERVICE}:
            raise RuntimeError("unexpected Compose project or service topology")
        service = config["services"][SERVICE]
        ports = service["ports"]
        if (service["image"] != selection["images"]["payer"] or service.get("container_name")
                or len(ports) != 1 or ports[0].get("host_ip") != "127.0.0.1"
                or ports[0].get("target") != 8081):
            raise RuntimeError("unexpected payer image, fixed name or diagnostic port")
        port = int(ports[0]["published"])
        base_url = f"http://127.0.0.1:{port}"
        spring = json.loads(service["environment"]["SPRING_APPLICATION_JSON"])
        expected_igs = {p["spring_key"]: {"packageUrl": "file:/opt/ig-packages/" + p["name"] + "-" + p["version"] + ".tgz"}
                        for p in selection["implementation_guides"]}
        if spring["hapi"]["fhir"]["implementationguides"] != expected_igs:
            raise RuntimeError("effective IG package configuration differs from selection")
        if compose("preflight-existing", "ps", "-a", "-q").strip():
            raise RuntimeError("qualification project already exists; inspect it, then explicitly down it")
        owned = True
        compose("pull", "pull", timeout=900)
        compose("up", "up", "-d", timeout=900)
        compose("startup-ps", "ps", "-a")
        initial = state("initial")
        run("image-identity", ["docker", "image", "inspect", "--format", IMAGE_INSPECT, initial["image"]])
        ready("startup")
        compose("java-version", "exec", "-T", SERVICE, "java", "-version")
        before = state("before-requests")
        post("first", fresh=False)
        post("second", fresh=True)
        after = state("after-requests")
        if (not after["state"]["Running"] or before["id"] != after["id"]
                or before["state"]["StartedAt"] != after["state"]["StartedAt"]
                or before["restart_count"] != after["restart_count"]):
            raise RuntimeError("payer container did not remain running across requests")
        compose("pre-stop-access", "cp", SERVICE + ":/tmp/diet-access/access.log", out / "pre-stop-access.txt")
        compose("stop", "stop", SERVICE)
        stopped = state("stopped")
        if stopped["state"]["Running"] or stopped["id"] != before["id"]:
            raise RuntimeError("ordinary stop did not preserve stopped container")
        compose("start", "start", SERVICE)
        ready("restart")
        restarted = state("restarted")
        if (not restarted["state"]["Running"] or restarted["id"] != before["id"]
                or restarted["state"]["StartedAt"] == before["state"]["StartedAt"]):
            raise RuntimeError("ordinary start did not restart the same container")
        post("after-restart", fresh=True)
        final = state("final")
        if final["id"] != restarted["id"] or final["state"]["StartedAt"] != restarted["state"]["StartedAt"]:
            raise RuntimeError("payer changed during post-restart request")
        status = 0
    except Exception as exc:
        save("failure.json", {"error": f"{type(exc).__name__}: {exc}"})
        print(f"LAB-P1 qualification failed: {exc}", file=sys.stderr)
    finally:
        if owned:
            for label, args in [
                ("final-ps", ["ps", "-a"]),
                ("payer-logs", ["logs", "--no-color", SERVICE]),
                ("final-access", ["cp", SERVICE + ":/tmp/diet-access/access.log", out / "final-access.txt"]),
            ]:
                try:
                    compose(label, *args)
                except Exception as exc:
                    collection = 1
                    print(f"Evidence collection: {exc}", file=sys.stderr)
        save("exit-status.json", {"qualification_exit": status, "collection_exit": collection,
                                 "scope": "direct synthetic payer HTTP only; no clinical correctness or DIET trust claim"})
        print("Evidence:", out)
        if owned:
            print("Qualification project left for inspection; explicitly down diet-lab-p1-check when finished.")
    return status or collection


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--readiness-seconds", type=int, default=900)
    args = parser.parse_args()
    if args.readiness_seconds <= 0:
        parser.error("--readiness-seconds must be positive")
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    out = ROOT / "evidence/runs" / f"lab-p1-{stamp}-{os.getpid()}"
    sys.exit(qualify(out, args.readiness_seconds))
