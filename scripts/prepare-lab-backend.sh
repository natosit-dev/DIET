#!/usr/bin/env bash
# Prepare only the selected payer IG archives and non-secret Spring configuration.
# No upstream clone, browser installation, Docker commands or v0.1 runtime state.
set -euo pipefail
[[ $# == 0 ]] || { echo "usage: $0" >&2; exit 2; }
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
work="$ROOT/.local/lab-p1"
mkdir -p "$work"
selected="$work/selected.json"
packages="$work/ig-packages"
provenance="$work/ig-package-provenance.json"
python3 "$ROOT/scripts/clinical-config.py" validate "$ROOT/config/reference-stack.json" > "$selected"
if [[ ! -f "$provenance" ]] || ! python3 "$ROOT/scripts/clinical-config.py" verify-packages "$selected" "$packages" "$provenance"; then
  python3 "$ROOT/tests/clinical/bootstrap_ig_packages.py" "$packages" "$work" "$selected"
fi
python3 "$ROOT/scripts/clinical-config.py" verify-packages "$selected" "$packages" "$provenance"
printf '{}\n' > "$work/payer-base.json"
python3 "$ROOT/scripts/clinical-config.py" spring "$selected" "$work/payer-base.json" > "$work/payer-ig-spring.json"
# Set only the advertised FHIR base, not clinical rule or package-install behavior.
# Compose's single-quoted env_file value is literal and contains no secrets.
python3 - "$work" <<'PY'
import json
import os
import pathlib
import re
import sys

work = pathlib.Path(sys.argv[1])
host = os.environ.get("DIET_LAB_PAYER_HOST", "br-payer")
if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]*", host):
    raise SystemExit("invalid payer DNS alias")
url = os.environ.get("DIET_LAB_PAYER_FHIR_URL", f"http://{host}:8081/fhir")
if not re.fullmatch(r"http://[a-zA-Z0-9][a-zA-Z0-9.-]*(:[0-9]{1,5})?/fhir/?", url):
    raise SystemExit("expected a non-secret HTTP FHIR base URL")
spring = json.loads((work / "payer-ig-spring.json").read_text())
spring["hapi"]["fhir"]["server_address"] = url
tmp = work / "payer.env.tmp"
tmp.write_text("SPRING_APPLICATION_JSON='" + json.dumps(spring, separators=(",", ":")) + "'\n", encoding="utf-8")
tmp.replace(work / "payer.env")
print("Prepared pinned payer packages and configuration in", work)
PY
