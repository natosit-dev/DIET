#!/usr/bin/env bash
# Portable D2b runner. Requires Linux, Docker Compose, Python, jq, curl, Bun,
# Chromium dependencies and a Docker daemon; no host namespace access required.
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
UPSTREAM="$ROOT/.local/upstream"
compare=0
[[ "${1:-}" == "--mode" && "${2:-}" == "isolated" ]] || { echo "usage: $0 --mode isolated [--compare-control]" >&2; exit 2; }
shift 2
if [[ "${1:-}" == "--compare-control" ]]; then compare=1; shift; fi
[[ $# == 0 ]] || exit 2
export EVIDENCE_DIR="${EVIDENCE_DIR:-$ROOT/evidence/runs/d2b-$(date -u +%Y%m%dT%H%M%SZ)-$$}"
mkdir -p "$EVIDENCE_DIR"
export EVIDENCE_DIR="$(cd "$EVIDENCE_DIR" && pwd)"
export DIET_EVIDENCE_DIR="$EVIDENCE_DIR"
capture_name=""
started=0
overlay_created=0
finish() {
  local run_status=$? collect_status=0
  trap - EXIT
  if [[ -n "$capture_name" ]]; then
    docker stop --timeout 5 "$capture_name" >> "$EVIDENCE_DIR/packet-capture-lifecycle.txt" 2>&1 || collect_status=1
    docker logs "$capture_name" > "$EVIDENCE_DIR/peer-packet-headers.txt" 2> "$EVIDENCE_DIR/packet-capture-status.txt" || collect_status=1
    docker inspect --format '{{json .State}}' "$capture_name" > "$EVIDENCE_DIR/packet-capture-final-state.json" || collect_status=1
    docker rm -f "$capture_name" >> "$EVIDENCE_DIR/packet-capture-lifecycle.txt" 2>&1 || collect_status=1
  fi
  if (( overlay_created )); then
    rm -f "$UPSTREAM/frontend/e2e/diet-global-setup.ts" \
      "$UPSTREAM/frontend/diet-playwright.config.ts" \
      "$UPSTREAM/frontend/diet-readiness-regression.ts" || collect_status=1
  fi
  if (( started )); then bash "$ROOT/scripts/collect-evidence.sh" || collect_status=1; fi
  printf '{"run_exit":%s,"collection_exit":%s}\n' "$run_status" "$collect_status" > "$EVIDENCE_DIR/exit-status.json"
  if (( run_status != 0 )); then exit "$run_status"; fi
  exit "$collect_status"
}
trap finish EXIT
for tool in git docker jq curl bun python3; do command -v "$tool" >/dev/null; done
python3 "$ROOT/scripts/clinical-config.py" validate "$ROOT/config/reference-stack.json" > "$EVIDENCE_DIR/selected-config.json"
SELECTED="$EVIDENCE_DIR/selected-config.json"
test "$(git -C "$UPSTREAM" rev-parse HEAD)" = "$(jq -er .provider.commit "$SELECTED")"
test "$(git -C "$UPSTREAM" remote get-url origin)" = "$(jq -er .provider.repository "$SELECTED")"
git -C "$UPSTREAM" diff --quiet
git -C "$UPSTREAM" diff --cached --quiet
test "$(bun --version)" = "$(jq -er .toolchain.bun "$SELECTED")"
python3 "$ROOT/scripts/clinical-config.py" verify-packages "$SELECTED" "$UPSTREAM/ig-packages" "$ROOT/.local/ig-package-provenance.json"
cp "$ROOT/.local/ig-package-provenance.json" "$EVIDENCE_DIR/"
cp "$ROOT/config/isolated-spring.json" "$EVIDENCE_DIR/selected-spring.json"
export DIET_SPRING_JSON="$(python3 "$ROOT/scripts/clinical-config.py" spring "$SELECTED" "$EVIDENCE_DIR/selected-spring.json")"
export DIET_PAYER="$(jq -er .images.payer "$SELECTED")"
export DIET_FAST_SECURITY="$(jq -er .images.fast_security "$SELECTED")"
export DIET_SYNTHETIC_EHR="$(jq -er .images.synthetic_ehr "$SELECTED")"
export DIET_TEST_TLS_PROXY="$(jq -er .images.test_tls_proxy "$SELECTED")"
export BASE_URL=http://localhost:8080 E2E_WAIT_TIMEOUT=300 E2E_REQUIRE_CANDLE=1 E2E_STUB_HOST=host.docker.internal
export COMPOSE_FILE=docker-compose.yml:docker-compose.diet-ig.yml:docker-compose.diet-isolated.yml
git -C "$ROOT" rev-parse HEAD > "$EVIDENCE_DIR/diet-source-sha.txt"
git -C "$UPSTREAM" rev-parse HEAD > "$EVIDENCE_DIR/provider-source-sha.txt"
docker version > "$EVIDENCE_DIR/docker-version.txt"
docker compose version >> "$EVIDENCE_DIR/docker-version.txt"
cp "$ROOT/tests/d2b/isolated-crd.spec.ts" "$UPSTREAM/frontend/e2e/diet-isolated.spec.ts"
cp "$ROOT/deploy/isolated/docker-compose.ig-override.yml" "$UPSTREAM/docker-compose.diet-ig.yml"
cp "$ROOT/deploy/isolated/Caddyfile" "$UPSTREAM/diet-Caddyfile"
cp "$ROOT/deploy/isolated/docker-compose.isolated.yml" "$UPSTREAM/docker-compose.diet-isolated.yml"
cd "$UPSTREAM"
docker compose --profile e2e config --quiet
if (( compare )); then
  # Compare against immutable successful control, without saving resolved env secrets.
  CONTROL=a9f07ef935543bbf3de89931ad819b482b07ae25
  cp "$ROOT/tests/d2b/control/docker-compose.ig-override.yml" docker-compose.control-ig.yml
  cp "$ROOT/tests/d2b/control/docker-compose.isolated.yml" docker-compose.control-isolated.yml
  normalize='(.services["br-provider"].environment.SPRING_APPLICATION_JSON |= fromjson)'
  old_hash="$(COMPOSE_FILE=docker-compose.yml:docker-compose.control-ig.yml:docker-compose.control-isolated.yml docker compose --profile e2e config --format json | jq -cS "$normalize" | sha256sum | cut -d' ' -f1)"
  new_hash="$(docker compose --profile e2e config --format json | jq -cS "$normalize" | sha256sum | cut -d' ' -f1)"
  printf '{"control_revision":"%s","control_hash":"%s","refactor_hash":"%s"}\n' "$CONTROL" "$old_hash" "$new_hash" > "$EVIDENCE_DIR/effective-config-comparison.json"
  rm -f docker-compose.control-ig.yml docker-compose.control-isolated.yml
  test "$old_hash" = "$new_hash"
fi
# Build a disposable diagnostic tool image independently of the clinical stack.
# Its base is selected in JSON; installed APK versions and actual image ID are observed.
docker build --build-arg "BASE_IMAGE=$(jq -er .diagnostics.base_image "$SELECTED")" \
  --iidfile "$EVIDENCE_DIR/diagnostic-image-id.txt" "$ROOT/deploy/isolated/diagnostics"
DIET_DIAGNOSTIC_IMAGE_ID="$(cat "$EVIDENCE_DIR/diagnostic-image-id.txt")"
export DIET_DIAGNOSTIC_IMAGE_ID
docker run --rm --pull never --network none --cap-drop ALL \
  --security-opt no-new-privileges "$DIET_DIAGNOSTIC_IMAGE_ID" apk info -vv \
  > "$EVIDENCE_DIR/diagnostic-packages.txt"
started=1
docker compose --profile e2e up -d --wait --build
docker compose --profile e2e ps
mkdir -p "$EVIDENCE_DIR"
: > "$EVIDENCE_DIR/fhir-readiness.log"

probe_fhir() {
  local service="$1" port="$2"
  local uri="http://localhost:${port}/fhir/metadata"
  local result="$EVIDENCE_DIR/${service}-metadata-response.json"
  local body="$EVIDENCE_DIR/${service}-metadata-probe.tmp"
  local err="$EVIDENCE_DIR/${service}-curl-error.tmp"
  local deadline=$((SECONDS + 300))
  local attempt=0 status code stamp

  while (( SECONDS < deadline )); do
    attempt=$((attempt + 1))
    status=0
    code=$(curl --silent --show-error --connect-timeout 3 --max-time 10 \
      --header 'Accept: application/fhir+json' \
      --output "$body" --write-out '%{http_code}' "$uri" 2>"$err") || status=$?
    stamp=$(date -u +%Y-%m-%dT%H:%M:%SZ)

    if (( status == 0 )) && [[ "$code" == "200" ]] \
      && jq -e '.resourceType == "CapabilityStatement"' "$body" >/dev/null 2>&1; then
      mv "$body" "$result"
      printf '%s %s READY attempt=%s http=%s resourceType=CapabilityStatement\n' \
        "$stamp" "$service" "$attempt" "$code" | tee -a "$EVIDENCE_DIR/fhir-readiness.log"
      rm -f "$err"
      return 0
    fi

    printf '%s %s NOT_READY attempt=%s curl_exit=%s http=%s detail=%s\n' \
      "$stamp" "$service" "$attempt" "$status" "${code:-000}" \
      "$(tr '\n' ' ' < "$err" | cut -c1-240)" | tee -a "$EVIDENCE_DIR/fhir-readiness.log"
    sleep 3
  done

  printf '%s %s TIMEOUT after %s probes\n' \
    "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$service" "$attempt" \
    | tee -a "$EVIDENCE_DIR/fhir-readiness.log"
  docker compose --profile e2e ps -a > "$EVIDENCE_DIR/readiness-failure-ps.txt" 2>&1 || true
  docker compose --profile e2e logs --no-color --tail 300 \
    br-provider br-payer fast-security fhir-candle \
    > "$EVIDENCE_DIR/readiness-failure-container-logs.txt" 2>&1 || true
  cat "$EVIDENCE_DIR/readiness-failure-ps.txt"
  tail -n 120 "$EVIDENCE_DIR/readiness-failure-container-logs.txt" || true
  rm -f "$body" "$err"
  return 1
}

probe_fhir provider 8080
probe_fhir payer 8081
rm -f "$EVIDENCE_DIR"/*-metadata-probe.tmp "$EVIDENCE_DIR"/*-curl-error.tmp
# Capture from the provider's namespace, not from the Docker client's host.
# Header summaries only. No raw pcap, payload output, host PID access or privileged container.
# SETUID/SETGID permit tcpdump to drop to nobody after opening its NET_RAW capture.
capture_name="diet-peer-capture-$(date -u +%Y%m%dT%H%M%SZ)-$$"
fast_id="$(docker inspect --format '{{.Id}}' fast-security)"
docker run -d --name "$capture_name" --pull never --network "container:$fast_id" \
  --cap-drop ALL --cap-add NET_RAW --cap-add SETUID --cap-add SETGID --security-opt no-new-privileges \
  "$DIET_DIAGNOSTIC_IMAGE_ID" tcpdump -Z nobody -p -i any -nn -q -l -s 64 "tcp port 8081" \
  > "$EVIDENCE_DIR/packet-capture-id.txt"
# Wait until the observer actually starts; never silently claim a missing capture.
capture_ready=0
for attempt in $(seq 1 15); do
  if docker logs "$capture_name" 2>&1 | grep -F 'listening on' >/dev/null; then capture_ready=1; break; fi
  test "$(docker inspect --format '{{.State.Running}}' "$capture_name")" = true
  sleep 1
done
test "$capture_ready" = 1
docker exec "$capture_name" readlink /proc/self/ns/net > "$EVIDENCE_DIR/packet-capture-netns.txt"
docker run --rm --pull never --network "container:$fast_id" --cap-drop ALL \
  --security-opt no-new-privileges --user 65534:65534 \
  "$DIET_DIAGNOSTIC_IMAGE_ID" readlink /proc/self/ns/net > "$EVIDENCE_DIR/capture-target-netns.txt"
cmp "$EVIDENCE_DIR/packet-capture-netns.txt" "$EVIDENCE_DIR/capture-target-netns.txt"

cd frontend
# P-017: leave tracked upstream files untouched; refuse to overwrite local files.
for path in e2e/diet-global-setup.ts diet-playwright.config.ts diet-readiness-regression.ts; do
  if [[ -e "$path" || -L "$path" ]]; then
    echo "Refusing to overwrite readiness overlay path: $path" >&2
    exit 1
  fi
done
overlay_created=1
python3 "$ROOT/tests/d2b/prepare-readiness.py" "$PWD" "$EVIDENCE_DIR"
cp "$ROOT/tests/d2b/readiness-regression.ts" diet-readiness-regression.ts
E2E_WAIT_TIMEOUT=0 bun diet-readiness-regression.ts | tee "$EVIDENCE_DIR/readiness-regression.log"
bunx playwright test --config diet-playwright.config.ts e2e/diet-isolated.spec.ts --reporter=line

# P-019 is opt-in; preserve the default D2b control and its EXIT trap.
if [[ "${DIET_P019:-0}" == 1 ]]; then
  python3 "$ROOT/tests/peer/run_reference.py" "$EVIDENCE_DIR"
fi
