#!/usr/bin/env python3
"""Safe, read-only diagnostics for synthetic UDAP/FAST test stack.

Collects response status and redacted redirect, and only filtered security log lines.
Never serializes cookies, auth headers, software statements, certs, or bearer tokens.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

OUTPUT = Path(os.environ.get("EVIDENCE_DIR", "evidence/d1-clinical"))
OUTPUT.mkdir(parents=True, exist_ok=True)

def probe(name: str, url: str, allow_insecure: bool = False) -> dict:
    # The test-only FAST reference server uses a self-signed certificate.
    # This does NOT change browser/provider TLS behavior; it checks availability.
    import ssl
    context = ssl._create_unverified_context() if allow_insecure else None
    try:
        opener = urllib.request.build_opener(NoRedirect, urllib.request.HTTPSHandler(context=context))
        res = opener.open(urllib.request.Request(url, headers={"Accept": "application/json"}), timeout=12)
    except urllib.error.HTTPError as e:
        res = e
    except Exception as e:
        return {"url": urllib.parse.urlsplit(url).path, "connection_error": str(e)[:180]}

    with res:
        location = res.headers.get("Location") or ""
        u = urllib.parse.urlsplit(location)
        fields = urllib.parse.parse_qs(u.query)
        result = {
            "url": urllib.parse.urlsplit(url).path,
            "http_status": res.status,
            "location_origin": f"{u.scheme}://{u.netloc}" if u.netloc else None,
            "location_path": u.path if location else None,
            "location_error": fields.get("error", [""])[0][:80],
            "location_query_keys": sorted(fields.keys()),
        }
        # Discovery metadata are public, but only return the endpoint identities.
        if name.endswith("discovery") and res.status == 200:
            try:
                body = json.load(res)
                for k in ("issuer", "authorization_endpoint", "registration_endpoint", "token_endpoint"):
                    result[k] = body.get(k)
            except Exception as e:
                result["metadata_parse_error"] = type(e).__name__
        return result

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def logs() -> str:
    cp = subprocess.run(
        ["docker", "compose", "--profile", "e2e", "logs", "--no-color", "--tail", "1800",
         "br-provider", "fast-security"],
        capture_output=True, text=True, timeout=35, check=False,
    )
    lines = []
    for line in (cp.stdout + cp.stderr).splitlines():
        if not re.search(
            r"UDAP|registration|register|certificate|fetch|discovery|authorization server|"
            r"Login initiation|auth/login|software statement|software_statement|trust|DCR|issuer|"
            r"SSRF|HTTP [45]\d\d|error|exception", line, re.I
        ):
            continue
        # Restrict to diagnostic summaries, not tokens or software statements.
        if re.search(r"Bearer |eyJ[A-Za-z0-9_.-]{40,}|password|access_token|refresh_token", line, re.I):
            line = re.sub(r"eyJ[A-Za-z0-9_.-]{30,}", "[JWT_REDACTED]", line)
            line = re.sub(r"(?i)(Bearer\s+)\S+", r"\1[REDACTED]", line)
            line = re.sub(r"(?i)(password|access_token|refresh_token)\s*[:=]\s*\S+", r"\1=[REDACTED]", line)
        lines.append(line[:550])
    return "\n".join(lines[-220:]) + "\n"

def main():
    probes = {
        "provider_login": probe("provider_login", "http://localhost:8080/auth/login"),
        "fast_discovery": probe("fast_discovery", "https://localhost:5001/.well-known/udap", True),
        "provider_idp_discovery": probe("provider_idp_discovery", "http://localhost:8080/.well-known/udap"),
        "https_callback_probe": probe("https_callback_probe", "https://localhost:8443/.well-known/udap", True),
    }
    (OUTPUT / "udap-probes.json").write_text(json.dumps(probes, indent=2) + "\n")
    (OUTPUT / "udap-service-log-extract.txt").write_text(logs())
    print("UDAP diagnostic probes (no tokens / cookies):")
    print(json.dumps(probes, indent=2))
    print("UDAP service log extract:")
    print((OUTPUT / "udap-service-log-extract.txt").read_text()[-11000:])

if __name__ == "__main__":
    main()
