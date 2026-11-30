"""Local, Linux-only operator plumbing. No DIET transaction semantics."""
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import stat
import tempfile
import threading
from datetime import datetime, timezone
import uuid
import zipfile

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "evidence/runs"
LOCK = ROOT / ".local/operator.lock"
MAX_EXPORT = 32 * 1024 * 1024


def utc():
    return datetime.now(timezone.utc).isoformat()


def write_json(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, indent=2) + "\n")
    tmp.replace(path)


def commands():
    return json.loads((ROOT / "config/operator-commands.json").read_text())


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def active_run():
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    with LOCK.open("a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            lock.seek(0)
            return lock.read().strip() or "starting"
        return None


def launch(key):
    command = commands()[key]
    RUNS.mkdir(parents=True, exist_ok=True)
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    with LOCK.open("a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("Another UI execution is active") from None
        name = command["prefix"] + "-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:12]
        run = RUNS / name
        run.mkdir(mode=0o700)
        write_json(run / "operator-run.json", {
            "command": key, "argv": command["argv"], "started_at": utc(),
            "git_sha": git("rev-parse", "HEAD"),
            "git_dirty": bool(git("status", "--porcelain")),
        })
        lock.seek(0)
        lock.truncate()
        lock.write(name)
        lock.flush()
        try:
            with (run / "operator.log").open("ab", buffering=0) as log:
                child = subprocess.Popen(
                    [sys.executable, str(Path(__file__).resolve()), key, name, str(lock.fileno())],
                    cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log,
                    stderr=subprocess.STDOUT, start_new_session=True,
                    pass_fds=(lock.fileno(),),
                )
                threading.Thread(target=child.wait, daemon=True).start()
        except OSError as exc:
            write_json(run / "operator-exit.json", {"exit_code": None, "error": str(exc), "finished_at": utc()})
            raise
        # Closing our FD does not release the lock while the worker/child holds it.
        return name


def worker(key, name, fd):
    run = RUNS / name
    code = None
    error = None
    try:
        manifest = json.loads((run / "operator-run.json").read_text())
        argv = commands()[key]["argv"]
        if manifest["argv"] != argv or manifest["git_sha"] != git("rev-parse", "HEAD"):
            raise RuntimeError("Command or checkout changed before execution")
        env = os.environ.copy()
        env["EVIDENCE_DIR"] = str(run)
        env["DIET_EVIDENCE_DIR"] = str(run)
        code = subprocess.run(argv, cwd=ROOT, env=env, stdin=subprocess.DEVNULL, pass_fds=(fd,)).returncode
    except Exception as exc:
        error = str(exc)
        print(error, flush=True)
    finally:
        write_json(run / "operator-exit.json", {"exit_code": code, "error": error, "finished_at": utc()})
        os.close(fd)


def runs():
    if not RUNS.is_dir():
        return []
    return sorted((p for p in RUNS.iterdir() if p.is_dir() and not p.is_symlink()),
                  key=lambda p: p.stat().st_mtime, reverse=True)


def files(run):
    """List only regular, non-symlink artifacts; nested experiment evidence is allowed."""
    if run.is_symlink() or not run.is_dir():
        return []
    result = []
    for root, dirs, names in os.walk(run, followlinks=False):
        parent = Path(root)
        dirs[:] = [d for d in dirs if not (parent / d).is_symlink()
                   and d not in {"state", ".local", "authority", "__pycache__"}]
        for name in names:
            p = parent / name
            if not p.is_symlink() and p.is_file() and not name.endswith((".key", ".sqlite", ".sqlite-wal", ".sqlite-shm")):
                result.append(p.relative_to(run).as_posix())
    return sorted(result)


def read_artifact(run, name, limit, tail=False):
    """Open relative to a non-symlink run directory, refusing symlink components."""
    parts = name.split("/")
    if any(p in {"", ".", ".."} for p in parts) or name not in files(run):
        raise ValueError("Select existing regular files")
    fd = os.open(run, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in parts[:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        with os.fdopen(os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd), "rb") as f:
            info = os.fstat(f.fileno())
            if not stat.S_ISREG(info.st_mode):
                raise ValueError("Artifact must be a regular file")
            if tail and info.st_size > limit:
                f.seek(-limit, os.SEEK_END)
            return f.read(limit), info.st_size
    finally:
        os.close(fd)


def preview(path, limit=24000, tail=False):
    # Resolve the selected run relative to the known evidence root, never state/.
    relative = path.relative_to(RUNS)
    run = RUNS / relative.parts[0]
    data, size = read_artifact(run, "/".join(relative.parts[1:]), limit, tail)
    return data.decode("utf-8", errors="replace"), size > limit


def verify_run(run, issuer, directory, receipts, expected, issuer_sha256):
    """Invoke the existing CLI on copied public artifacts, without a shell."""
    if active_run():
        raise RuntimeError("Finish the active UI run before verification")
    if set(expected) != {"tx_id", "sender_id", "recipient_id", "operation"} or not all(
            isinstance(v, str) and v.strip() for v in expected.values()):
        raise ValueError("Supply all four independent expected transaction fields")
    if not receipts or len(set(receipts)) != len(receipts):
        raise ValueError("Select distinct receipt files")
    if not issuer.endswith(".pem") or not directory.endswith(".jws") or any(not r.endswith(".jws") for r in receipts):
        raise ValueError("Select public issuer PEM and compact JWS artifacts")
    if not isinstance(issuer_sha256, str) or len(issuer_sha256) != 64 or any(c not in "0123456789abcdef" for c in issuer_sha256):
        raise ValueError("Supply an independently established issuer PEM SHA-256 pin")
    names = [issuer, directory, *receipts]
    if len(set(names)) != len(names):
        raise ValueError("Select distinct verification inputs")
    hashes = []
    total = 0
    with tempfile.TemporaryDirectory(prefix="diet-verify-") as tmp:
        root = Path(tmp)
        paths = []
        for i, name in enumerate(names):
            raw, size = read_artifact(run, name, MAX_EXPORT - total + 1)
            total += len(raw)
            if total > MAX_EXPORT or len(raw) != size:
                raise ValueError("Verification input too large or changed while reading")
            # Do not knowingly pass a PEM containing private key material.
            if b"PRIVATE KEY" in raw:
                raise ValueError("Private key material is not a verification input")
            if i == 0 and hashlib.sha256(raw).hexdigest() != issuer_sha256:
                raise ValueError("Issuer PEM does not match the independent pin")
            path = root / str(i)
            path.write_bytes(raw)
            paths.append(str(path))
            hashes.append({"path": name, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()})
        expected_path = root / "expected.json"
        write_json(expected_path, expected)
        sha, dirty = git("rev-parse", "HEAD"), bool(git("status", "--porcelain"))
        env = os.environ.copy()
        env["PYTHONPATH"] = str(ROOT / "src")
        result = subprocess.run([sys.executable, "-m", "diet_verify.verify",
                                 "--issuer-key", paths[0], "--issuer-id", "diet-test-directory",
                                 "--issuer-kid", "diet-test-directory", "--expected", str(expected_path),
                                 *paths[1:]], cwd=ROOT, env=env, capture_output=True, timeout=30)
        try:
            report = json.loads(result.stdout)
        except ValueError as exc:
            raise RuntimeError("Verifier did not produce JSON: " + result.stderr.decode(errors="replace")[:2000]) from exc
        classification = report.get("classification")
        if classification not in {"MATCH", "MISMATCH", "INVALID", "INCOMPLETE", "UNVERIFIED"} or result.returncode != (0 if classification == "MATCH" else 1):
            raise RuntimeError("Unexpected verifier result or exit code")
        return {"run": run.name, "verified_at": utc(), "verifier_git_sha": sha,
                "verifier_git_dirty": dirty, "inputs": hashes, "expected": expected,
                "issuer_pem_sha256_pin": issuer_sha256, "exit_code": result.returncode, "report": report}


def export(run, names):
    allowed = set(files(run))
    if not names or not set(names) <= allowed:
        raise ValueError("Select existing regular files")
    buffer = io.BytesIO()
    entries = []
    total = 0
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(set(names)):
            data, size = read_artifact(run, name, MAX_EXPORT - total + 1)
            if size <= MAX_EXPORT - total and len(data) != size:
                raise ValueError("Artifact changed while reading")
            total += len(data)
            if total > MAX_EXPORT:
                raise ValueError("Selected evidence exceeds 32 MiB; use CLI archive for larger runs")
            entries.append({"path": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
            archive.writestr("artifacts/" + name, data)
        archive.writestr("manifest.json", json.dumps({
            "run": run.name, "exported_at": utc(), "files": entries,
            "scope": "Selected local files; hashes of exported bytes, not acceptance or completeness"
        }, indent=2) + "\n")
    data = buffer.getvalue()
    return data, hashlib.sha256(data).hexdigest()


if __name__ == "__main__":
    worker(sys.argv[1], sys.argv[2], int(sys.argv[3]))
