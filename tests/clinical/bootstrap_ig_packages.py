#!/usr/bin/env python3
"""Pin HL7 FHIR IG archives by name, version and selected SHA-256.

Only the exact releases declared by the pinned upstream provider are accepted.
No extracted archive members are written: inspect package/package.json in memory.
"""
from __future__ import annotations

import hashlib
import io
import json
import pathlib
import re
import sys
import tarfile
import time
import urllib.error
import urllib.request

MAX_BYTES = 40 * 1024 * 1024


def archive_metadata(data: bytes) -> dict:
    if not data.startswith(b"\x1f\x8b"):
        raise ValueError("response is not a gzip archive")
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        member = tar.getmember("package/package.json")
        if member.size > 1_000_000:
            raise ValueError("package metadata is unexpectedly large")
        with tar.extractfile(member) as f:
            if f is None:
                raise ValueError("missing package metadata file")
            return json.load(f)


def download_and_verify(name: str, version: str, published_path: str, expected_sha256: str, dest: pathlib.Path) -> dict:
    if not re.fullmatch(r"[0-9a-f]{64}", expected_sha256):
        raise ValueError("expected pinned SHA-256")
    urls = [
        f"https://hl7.org/fhir/us/{published_path}/package.tgz",
        f"https://packages.fhir.org/{name}/{version}",
        f"https://packages2.fhir.org/packages/{name}/{version}",
    ]
    errors: list[str] = []
    for url in urls:
        for trial in range(2):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "DIET-MVP-OSS-Baseline/0.1"})
                with urllib.request.urlopen(req, timeout=35) as response:
                    body = response.read(MAX_BYTES + 1)
                    final_url = response.url
                    if len(body) > MAX_BYTES:
                        raise ValueError("archive exceeds configured 40 MiB limit")
                observed_sha256 = hashlib.sha256(body).hexdigest()
                if observed_sha256 != expected_sha256:
                    raise ValueError(f"SHA-256 mismatch: expected {expected_sha256}, found {observed_sha256}")
                package = archive_metadata(body)
                observed_name, observed_version = package.get("name"), package.get("version")
                if (observed_name, observed_version) != (name, version):
                    raise ValueError(
                        f"identity mismatch: expected {name}#{version}, "
                        f"found {observed_name}#{observed_version}"
                    )
                filename = f"{name}-{version}.tgz"
                (dest / filename).write_bytes(body)
                result = {
                    "name": name, "version": version, "filename": filename,
                    "source_url": url, "resolved_url": final_url,
                    "sha256": observed_sha256, "bytes": len(body),
                    "package_dependencies": package.get("dependencies", {}),
                }
                print(f"VERIFIED {name}#{version} bytes={len(body)} sha256={result['sha256']}", flush=True)
                return result
            except Exception as exc:
                detail = f"{url} trial={trial+1}: {type(exc).__name__}: {exc}"
                print(f"UNAVAILABLE {detail}", file=sys.stderr, flush=True)
                errors.append(detail)
                if trial == 0:
                    time.sleep(2)
    raise RuntimeError(f"All sources failed for {name}#{version}\n" + "\n".join(errors))


def main() -> None:
    if len(sys.argv) != 4:
        sys.exit("usage: bootstrap_ig_packages.py OUTPUT_DIR EVIDENCE_DIR VALIDATED_SELECTION_JSON")
    selected = json.loads(pathlib.Path(sys.argv[3]).read_text(encoding="utf-8"))
    packages = [(p["name"], p["version"], p["published_path"], p["sha256"]) for p in selected["implementation_guides"]]
    target = pathlib.Path(sys.argv[1]).resolve()
    evidence = pathlib.Path(sys.argv[2]).resolve()
    target.mkdir(parents=True, exist_ok=True)
    evidence.mkdir(parents=True, exist_ok=True)
    outcomes = []
    for name, version, published_path, expected_sha256 in packages:
        outcomes.append(download_and_verify(name, version, published_path, expected_sha256, target))
    out = evidence / "ig-package-provenance.json"
    out.write_text(json.dumps(outcomes, indent=2, sort_keys=True) + "\n")
    print(f"VERIFIED {len(outcomes)} exact HL7 published packages; provenance={out}", flush=True)


if __name__ == "__main__":
    main()
