#!/bin/sh
# Run the participant-local ledger tests from any working directory.
set -eu

repo_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
export PYTHONPATH="$repo_dir/src${PYTHONPATH:+:$PYTHONPATH}"
exec python3 -m unittest discover -s "$repo_dir/tests/ledger" -p 'test_*.py' -v
