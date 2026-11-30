#!/bin/sh
# Preserve the D2b runner and its cleanup; opt in to P-019 after the control.
set -eu
repo_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
if [ "$#" -ne 0 ]; then
    echo 'usage: bash scripts/run-authenticated.sh' >&2
    exit 2
fi
export DIET_P019=1
exec bash "$repo_dir/scripts/run-clinical.sh" --mode isolated --compare-control
