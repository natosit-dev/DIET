"""Acquire bytes as data; never execute downloaded content."""
from pathlib import Path, PurePosixPath
import os
import re
import shutil
import stat
import tarfile
import tempfile
import zipfile
from urllib.parse import urlsplit, unquote
import requests
from .library import read_json, sha256

MAX_BYTES = 4 * 1024**3
MAX_FILES = 100_000
PACKAGE_REGISTRY = "https://packages.fhir.org"
PACKAGE_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,199}\Z")
VERSION = re.compile(r"[0-9][a-zA-Z0-9.+_-]{0,99}\Z")

class Cancelled(Exception):
    pass

def check_cancel(cancel):
    if cancel():
        raise Cancelled("Operation cancelled")

def package_url(package, version):
    if not PACKAGE_ID.fullmatch(package) or not VERSION.fullmatch(version):
        raise ValueError("Expected an exact package identifier and version")
    return f"{PACKAGE_REGISTRY}/{package}/{version}"

def safe_name(name):
    if "\\" in name or name.startswith("/") or "\x00" in name:
        raise ValueError("Unsafe archive name: " + repr(name))
    parts = name.rstrip("/").split("/")
    for part in parts:
        if (not part or part in (".", "..") or part.endswith((".", " "))
                or re.search(r'[<>:"|?*\x00-\x1f]', part)
                or part.split(".")[0].upper() in {
                    "CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$",
                    *("COM" + str(i) for i in range(1, 10)),
                    *("LPT" + str(i) for i in range(1, 10)), "COM¹", "COM²",
                    "COM³", "LPT¹", "LPT²", "LPT³"}):
            raise ValueError("Unsafe archive name: " + repr(name))
    return PurePosixPath(*parts)

def copy_limited(source, target, limit, cancel):
    count = 0
    with target.open("xb") as f:
        while True:
            check_cancel(cancel)
            chunk = source.read(1024 * 1024)
            if not chunk:
                break
            count += len(chunk)
            if count > limit:
                raise ValueError("File exceeds declared or configured size")
            f.write(chunk)
    return count

def extract_archive(source, dest, cancel=lambda: False):
    """Extract only regular files and directories, with case-insensitive path checks."""
    seen = {}
    explicit = set()
    total = 0
    count = 0
    def entry(name, directory, size, opener):
        nonlocal total, count
        check_cancel(cancel)
        rel = safe_name(name)
        count += 1
        total += size
        if count > MAX_FILES or size < 0 or total > MAX_BYTES:
            raise ValueError("Archive extraction limit exceeded")
        for i in range(1, len(rel.parts) + 1):
            sub = "/".join(rel.parts[:i])
            key = sub.casefold()
            kind = "directory" if i < len(rel.parts) or directory else "file"
            old = seen.setdefault(key, (sub, kind))
            if old != (sub, kind):
                raise ValueError("Archive path collision: " + sub)
        key = rel.as_posix().casefold()
        if key in explicit:
            raise ValueError("Duplicate archive member: " + str(rel))
        explicit.add(key)
        target = dest.joinpath(*rel.parts)
        if directory:
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            with opener() as f:
                if copy_limited(f, target, size, cancel) != size:
                    raise ValueError("Incorrect archive member size")
    if zipfile.is_zipfile(source):
        with zipfile.ZipFile(source) as z:
            for info in z.infolist():
                mode = stat.S_IFMT(info.external_attr >> 16)
                if mode not in (0, stat.S_IFREG, stat.S_IFDIR) or info.flag_bits & 1:
                    raise ValueError("Unsupported ZIP entry")
                entry(info.filename, info.is_dir(), info.file_size, lambda: z.open(info))
    elif tarfile.is_tarfile(source):
        with tarfile.open(source, "r:*") as t:
            for info in t:
                if not (info.isfile() or info.isdir()) or info.issparse():
                    raise ValueError("Unsupported TAR entry: " + info.name)
                entry(info.name, info.isdir(), info.size, lambda: t.extractfile(info))
    else:
        raise ValueError("Not a supported ZIP or TAR archive")

def package_metadata(directory):
    for path in (directory / "package" / "package.json", directory / "package.json"):
        if path.is_file():
            value = read_json(path)
            if isinstance(value, dict) and value.get("name") and value.get("version"):
                return value
    return None

def materialize(lib, m, cancel=lambda: False, repair=False):
    digest = m["sha256"]
    source = lib.blob(digest)
    dest = lib.extracted(digest)
    if sha256(source) != digest:
        raise ValueError("Original hash mismatch: " + digest)
    if dest.is_dir() and m.get("extraction") == "ok" and not repair:
        return m
    with tempfile.TemporaryDirectory(dir=lib.root / "tmp") as temp:
        stage = Path(temp) / "content"
        stage.mkdir()
        try:
            obs = m["observations"][0]
            filename = obs["original_filename"]
            if (obs.get("archive") or filename.lower().endswith((".zip", ".tgz", ".tar.gz", ".tar"))
                    or zipfile.is_zipfile(source) or tarfile.is_tarfile(source)):
                extract_archive(source, stage, cancel)
            else:
                name = safe_name(filename)
                if len(name.parts) != 1:
                    raise ValueError("Expected a single filename")
                with source.open("rb") as f:
                    copy_limited(f, stage / filename, MAX_BYTES, cancel)
            meta = package_metadata(stage)
            if dest.exists():
                shutil.rmtree(dest)
            os.replace(stage, dest)
            m["extraction"] = "ok"
            m["package"] = meta
            m.pop("extraction_error", None)
        except Exception as e:
            m["extraction"] = "failed"
            m["extraction_error"] = str(e)
            lib.save_manifest(m)
            raise
    lib.save_manifest(m)
    return m

def validated(m, expected):
    if not expected:
        return True
    meta = m.get("package") or {}
    return (meta.get("name"), meta.get("version")) == (expected["package_id"], expected["version"])

def acquire_file(lib, item, cancel=lambda: False, progress=lambda x: None, refresh=False):
    url = item["url"]
    expected = item.get("expected")
    previous = []
    for m in lib.manifests():
        if any(o.get("source_url") == url and o.get("status") == "ok"
               and o.get("release") == item.get("release") and o.get("expected") == expected
               for o in m["observations"]):
            previous.append(m)
            if not refresh and lib.blob(m["sha256"]).is_file() and sha256(lib.blob(m["sha256"])) == m["sha256"]:
                materialize(lib, m, cancel)
                if validated(m, expected):
                    return {"status": "present", "sha256": m["sha256"], "url": url}
    if urlsplit(url).scheme not in ("https", "http"):
        raise ValueError("Only HTTP(S) downloads supported")
    check_cancel(cancel)
    with tempfile.TemporaryDirectory(dir=lib.root / "tmp") as temp:
        path = Path(temp) / "download"
        # requests verifies TLS; HTTP-only publisher links remain explicitly recorded.
        with requests.get(url, stream=True, timeout=(10, 30), headers={"User-Agent": "Alexandria/0.1"}) as r:
            r.raise_for_status()
            if urlsplit(r.url).scheme not in ("http", "https"):
                raise ValueError("Unsupported redirect")
            if urlsplit(url).scheme == "https" and urlsplit(r.url).scheme != "https":
                raise ValueError("HTTPS downgrade")
            final = r.url
            length = r.headers.get("Content-Length")
            if length and int(length) > MAX_BYTES:
                raise ValueError("Download too large")
            if item.get("archive") and "text/html" in r.headers.get("Content-Type", "").lower():
                raise ValueError("Archive URL returned HTML")
            count = 0
            with path.open("wb") as f:
                for chunk in r.iter_content(1024 * 1024):
                    check_cancel(cancel)
                    count += len(chunk)
                    if count > MAX_BYTES:
                        raise ValueError("Download too large")
                    f.write(chunk)
                    progress(f"{item['filename']}: {count:,} bytes")
            if length and not r.headers.get("Content-Encoding") and count != int(length):
                raise ValueError("Incomplete download")
            obs = {"source_url": url, "final_url": final, "original_filename": item["filename"],
                   "artifact_type": item["kind"], "archive": item.get("archive", False),
                   "release": item.get("release"), "expected": expected, "status": "pending",
                   "publisher_checksum": None, "license": None}
        m = lib.preserve(path, obs)
        try:
            materialize(lib, m, cancel)
            if not validated(m, expected):
                raise ValueError("Package identity does not match request")
            m["observations"][-1]["status"] = "ok"
        except Exception as e:
            m["observations"][-1].update(status="failed", error=str(e))
            lib.save_manifest(m)
            raise
        lib.save_manifest(m)
    changed = any(p["sha256"] != m["sha256"] for p in previous)
    return {"status": "changed" if changed else "acquired", "sha256": m["sha256"], "url": url}

def import_local(lib, path, cancel=lambda: False):
    path = Path(path).resolve()
    if path == lib.root or lib.root in path.parents or path in lib.root.parents:
        raise ValueError("Import from outside the library")
    with tempfile.TemporaryDirectory(dir=lib.root / "tmp") as temp:
        if path.is_dir():
            source = Path(temp) / "snapshot.zip"
            total = count = 0
            with zipfile.ZipFile(source, "w", zipfile.ZIP_DEFLATED) as z:
                for f in sorted(path.rglob("*")):
                    check_cancel(cancel)
                    if f.is_symlink() or (hasattr(f, "is_junction") and f.is_junction()):
                        raise ValueError("Linked path in local import")
                    if f.is_file():
                        count += 1
                        total += f.stat().st_size
                        if count > MAX_FILES or total > MAX_BYTES:
                            raise ValueError("Import limit exceeded")
                        name = safe_name(f.relative_to(path).as_posix()).as_posix()
                        info = zipfile.ZipInfo(name)
                        info.compress_type = zipfile.ZIP_DEFLATED
                        with f.open("rb") as inp, z.open(info, "w") as out:
                            shutil.copyfileobj(inp, out, 1024 * 1024)
            filename, kind = path.name + ".zip", "local-directory-snapshot"
        elif path.is_file():
            source, filename, kind = path, path.name, "local-file"
            if path.stat().st_size > MAX_BYTES:
                raise ValueError("Import limit exceeded")
        else:
            raise ValueError("Import path not found")
        m = lib.preserve(source, {"source_url": path.as_uri(), "original_filename": filename,
                                  "artifact_type": kind, "status": "pending", "release": None,
                                  "archive": kind == "local-directory-snapshot"})
        try:
            materialize(lib, m, cancel)
            m["observations"][-1]["status"] = "ok"
        except Exception as e:
            m["observations"][-1].update(status="failed", error=str(e))
            lib.save_manifest(m)
            raise
        lib.save_manifest(m)
        lib.event("import", sha256=m["sha256"], source=path.as_uri())
        return m

def execute_plan(lib, plan, cancel=lambda: False, progress=lambda x: None, refresh=False):
    outcomes = []
    for item in plan["items"]:
        if cancel():
            outcomes.append({"status": "cancelled", "url": item["url"]})
            break
        try:
            result = acquire_file(lib, item, cancel, progress, refresh)
        except Cancelled:
            result = {"status": "cancelled", "url": item["url"]}
        except Exception as e:
            result = {"status": "failed", "url": item["url"], "error": str(e)}
        outcomes.append(result)
        lib.event("acquire", **result)
        if result["status"] == "cancelled":
            break
    return lib.snapshot(plan, outcomes)
