"""Durable storage. The SQLite index is not authoritative."""
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import hashlib
import json
import os
import re
import shutil
import tempfile
import uuid

def now():
    return datetime.now(timezone.utc).isoformat()

def sha256(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(value, f, indent=2, ensure_ascii=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)

def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))

class Library:
    def __init__(self, root, create=False):
        self.root = Path(root).expanduser().resolve()
        marker = self.root / "library.json"
        if not marker.exists():
            if not create:
                raise ValueError("Not an Alexandria library: " + str(self.root))
            self.root.mkdir(parents=True, exist_ok=True)
            if any(self.root.iterdir()):
                raise ValueError("Choose an empty directory or an existing library.")
            atomic_json(marker, {"format": 1, "created_at": now(), "collections": {}})
        if read_json(marker).get("format") != 1:
            raise ValueError("Unsupported library format.")
        for name in ("artifacts/sha256", "manifests/artifacts", "manifests/snapshots",
                     "sources", "extracted", "logs", "tmp"):
            (self.root / name).mkdir(parents=True, exist_ok=True)

    @contextmanager
    def writer(self):
        # OS releases the advisory lock on process exit; never delete the lock file.
        with (self.root / ".writer.lock").open("a+b") as f:
            if os.name == "nt":
                import msvcrt
                f.seek(0, 2)
                if f.tell() == 0:
                    f.write(b"0")
                    f.flush()
                f.seek(0)
                try:
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                except OSError as e:
                    raise RuntimeError("Library is busy in another operation.") from e
                try:
                    yield
                finally:
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                try:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError as e:
                    raise RuntimeError("Library is busy in another operation.") from e
                try:
                    yield
                finally:
                    fcntl.flock(f, fcntl.LOCK_UN)

    def event(self, action, **data):
        event = {"time": now(), "action": action, **data}
        atomic_json(self.root / "logs" / (uuid.uuid4().hex + ".json"), event)
        return event

    def events(self):
        return sorted((read_json(p) for p in (self.root / "logs").glob("*.json")),
                      key=lambda e: e["time"])

    def blob(self, digest):
        if not re.fullmatch(r"[a-f0-9]{64}", digest):
            raise ValueError("Invalid SHA-256")
        return self.root / "artifacts" / "sha256" / digest

    def manifest_path(self, digest):
        self.blob(digest)
        return self.root / "manifests" / "artifacts" / (digest + ".json")

    def manifests(self):
        return [read_json(p) for p in sorted((self.root / "manifests" / "artifacts").glob("*.json"))]

    def extracted(self, digest):
        self.blob(digest)
        return self.root / "extracted" / digest

    def preserve(self, path, observation):
        """Caller holds writer lock. Keep bytes and each acquisition observation."""
        path = Path(path)
        digest = sha256(path)
        dest = self.blob(digest)
        if dest.exists() and sha256(dest) != digest:
            raise ValueError("Existing blob is corrupt: " + digest)
        if not dest.exists():
            fd, temp = tempfile.mkstemp(dir=dest.parent)
            os.close(fd)
            try:
                shutil.copyfile(path, temp)
                if sha256(temp) != digest:
                    raise ValueError("Source changed during copy")
                os.replace(temp, dest)
            finally:
                Path(temp).unlink(missing_ok=True)
        mp = self.manifest_path(digest)
        m = read_json(mp) if mp.exists() else {
            "sha256": digest, "size_bytes": dest.stat().st_size,
            "local_path": dest.relative_to(self.root).as_posix(),
            "observations": [], "extraction": "pending"}
        m["observations"].append({"retrieved_at": now(), **observation})
        atomic_json(mp, m)
        return m

    def save_manifest(self, m):
        atomic_json(self.manifest_path(m["sha256"]), m)

    def source(self, url, raw, final_url):
        digest = hashlib.sha256(raw).hexdigest()
        path = self.root / "sources" / digest
        if not path.exists():
            fd, temp = tempfile.mkstemp(dir=path.parent)
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(raw)
                os.replace(temp, path)
            finally:
                Path(temp).unlink(missing_ok=True)
        self.event("source", url=url, final_url=final_url, sha256=digest)
        return digest

    def snapshot(self, plan, outcomes):
        record = {"snapshot_id": uuid.uuid4().hex, "created_at": now(),
                  "plan": plan, "outcomes": outcomes}
        atomic_json(self.root / "manifests" / "snapshots" / (record["snapshot_id"] + ".json"), record)
        return record

    def inventory(self):
        return {"format": 1, "artifacts": self.manifests(),
                "snapshots": [read_json(p) for p in sorted((self.root / "manifests" / "snapshots").glob("*.json"))]}

    def verify(self, cancel=lambda: False):
        results = []
        for m in self.manifests():
            if cancel():
                break
            path = self.blob(m["sha256"])
            good = path.is_file() and sha256(path) == m["sha256"]
            results.append({"sha256": m["sha256"], "ok": good})
        return results
