#!/usr/bin/env bash
# Called by the clinical runner with its effective environment and absolute output.
set -uo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT/.local/upstream"
status=0
python3 "$ROOT/tests/clinical/udap_diagnostics.py" || status=1
docker compose --profile e2e ps -a > "$EVIDENCE_DIR/compose-ps.txt" 2>&1 || status=1
docker compose --profile e2e images > "$EVIDENCE_DIR/compose-images.txt" 2>&1 || status=1
for service in fast-security br-payer br-provider fhir-candle diet-dev-tls; do
  container_id=$(docker compose --profile e2e ps -a -q "$service" 2>/dev/null | head -n 1)
  if [[ -z "$container_id" ]]; then status=1; continue; fi
  docker inspect --format '{{.Name}} {{.Image}}' "$container_id" >> "$EVIDENCE_DIR/container-image-ids.txt" || status=1
  image_id=$(docker inspect --format '{{.Image}}' "$container_id") || status=1
  if [[ -n "$image_id" ]]; then
    docker image inspect --format '{{json .RepoDigests}}' "$image_id" >> "$EVIDENCE_DIR/container-repodigests.txt" || status=1
  else status=1; fi
done
docker compose --profile e2e down || status=1
exit "$status"
