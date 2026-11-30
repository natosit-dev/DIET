#!/usr/bin/env python3
"""Small explicit adapter for the reference stack's selected JSON inputs."""
import json
import pathlib
import re
import sys
import hashlib

def unique(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ValueError("duplicate key: " + k)
        result[k] = v
    return result

def reject(value):
    raise ValueError("nonstandard JSON number: " + value)

def load(path):
    return json.loads(pathlib.Path(path).read_text(encoding="utf-8"),
                      object_pairs_hook=unique, parse_constant=reject)

def selection(path):
    c = load(path)
    if c["schema_version"] != "1.0":
        raise ValueError("unknown selection version")
    if not c["provider"]["repository"].startswith("https://github.com/"):
        raise ValueError("expected public HTTPS GitHub source")
    if not re.fullmatch("[0-9a-f]{40}", c["provider"]["commit"]):
        raise ValueError("expected pinned source SHA")
    for key in ("payer", "fast_security", "synthetic_ehr", "test_tls_proxy"):
        if not re.fullmatch(r"[^\s]+@sha256:[0-9a-f]{64}", c["images"][key]):
            raise ValueError("expected immutable image: " + key)
    if not re.fullmatch(r"[^\s]+@sha256:[0-9a-f]{64}", c["diagnostics"]["base_image"]):
        raise ValueError("expected immutable diagnostic base image")
    if not re.fullmatch(r"\d+\.\d+\.\d+", c["toolchain"]["bun"]):
        raise ValueError("expected explicit Bun version")
    names, keys = set(), set()
    for p in c["implementation_guides"]:
        if not re.fullmatch(r"[a-z0-9.-]+", p["name"]) or not re.fullmatch(r"\d+\.\d+\.\d+", p["version"]):
            raise ValueError("invalid package identity")
        if not re.fullmatch(r"[A-Za-z0-9._/-]+", p["published_path"]) or ".." in p["published_path"]:
            raise ValueError("invalid publication path")
        if not re.fullmatch(r"[0-9a-f]{64}", p["sha256"]):
            raise ValueError("expected pinned IG SHA-256: " + p["name"])
        if p["name"] in names or p["spring_key"] in keys:
            raise ValueError("duplicate package or Spring key")
        names.add(p["name"])
        keys.add(p["spring_key"])
    if not names:
        raise ValueError("no IG packages")
    return c

mode = sys.argv[1]
c = selection(sys.argv[2])
if mode == "validate":
    print(json.dumps(c, indent=2))
elif mode == "spring":
    s = load(sys.argv[3])
    if "hapi" in s:
        raise ValueError("IG configuration is owned by package selections")
    s["hapi"] = {"fhir": {"implementationguides": {
        p["spring_key"]: {"packageUrl": "file:/opt/ig-packages/" + p["name"] + "-" + p["version"] + ".tgz"}
        for p in c["implementation_guides"]}}}
    print(json.dumps(s, separators=(",", ":")))
elif mode == "verify-packages":
    root = pathlib.Path(sys.argv[3])
    recorded = load(sys.argv[4])
    expected = {(p["name"], p["version"]): p["sha256"] for p in c["implementation_guides"]}
    if len(recorded) != len(expected) or {(p["name"], p["version"]) for p in recorded} != set(expected):
        raise ValueError("prepared IG selection mismatch; run bootstrap")
    for p in recorded:
        filename = p["name"] + "-" + p["version"] + ".tgz"
        pinned = expected[(p["name"], p["version"])]
        if p["filename"] != filename or p["sha256"] != pinned or hashlib.sha256((root / filename).read_bytes()).hexdigest() != pinned:
            raise ValueError("prepared IG bytes mismatch against selected SHA-256: " + filename)
else:
    raise ValueError("unknown operation")
