#!/usr/bin/env bash
# Prepare public reference dependencies; no stack startup or runtime exports.
set -euo pipefail
browser_args=(--with-deps)
if [[ $# -eq 1 && "$1" == "--skip-os-deps" ]]; then
  browser_args=()
  echo "Skipping privileged OS dependency installation; existing browser OS prerequisites required."
elif [[ $# -ne 0 ]]; then
  echo "usage: $0 [--skip-os-deps]" >&2
  exit 2
fi
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
UPSTREAM="$ROOT/.local/upstream"
SELECTED="$ROOT/config/reference-stack.json"
mkdir -p "$ROOT/.local"
python3 "$ROOT/scripts/clinical-config.py" validate "$SELECTED" > "$ROOT/.local/reference-selection.json"
SELECTED="$ROOT/.local/reference-selection.json"
PROVIDER_SHA="$(jq -er .provider.commit "$SELECTED")"
REPO="$(jq -er .provider.repository "$SELECTED")"
test "$(bun --version)" = "$(jq -er .toolchain.bun "$SELECTED")"
if [[ ! -d "$UPSTREAM/.git" ]]; then
  git clone "$REPO" "$UPSTREAM"
fi
test "$(git -C "$UPSTREAM" remote get-url origin)" = "$REPO"
git -C "$UPSTREAM" diff --quiet
git -C "$UPSTREAM" diff --cached --quiet
git -C "$UPSTREAM" fetch origin "$PROVIDER_SHA"
git -C "$UPSTREAM" checkout --detach "$PROVIDER_SHA"
test "$(git -C "$UPSTREAM" rev-parse HEAD)" = "$PROVIDER_SHA"
python3 "$ROOT/tests/clinical/bootstrap_ig_packages.py" "$UPSTREAM/ig-packages" "$ROOT/.local" "$SELECTED"
cd "$UPSTREAM"
# The pinned upstream postinstall references frontend/node_modules/lforms;
# Bun workspaces may hoist the pinned package into root node_modules.
# Install without scripts, inspect the actual pinned package location,
# bridge the expected workspace path if required, then run the
# unchanged upstream postinstall explicitly.
bun install --frozen-lockfile --ignore-scripts
if [ -f frontend/node_modules/lforms/dist/lforms/webcomponent/styles.css ]; then
  echo "lforms assets already accessible in frontend workspace"
elif [ -f node_modules/lforms/dist/lforms/webcomponent/styles.css ]; then
  mkdir -p frontend/node_modules
  ln -s ../../node_modules/lforms frontend/node_modules/lforms
  echo "Linking existing lockfile-pinned lforms package into frontend workspace"
else
  echo "Pinned lforms package assets not located at expected root or workspace paths"
  find node_modules frontend/node_modules -maxdepth 7 -path '*lforms*styles.css' -print 2>/dev/null || true
  exit 1
fi
cd frontend
bun run postinstall
bunx playwright install "${browser_args[@]}" chromium
