#!/bin/sh
# Execute real TLS integration against a labeled counting stub, not the payer.
set -eu
repo_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
export PYTHONPATH="$repo_dir/src${PYTHONPATH:+:$PYTHONPATH}"
exec python3 -m unittest discover -s "$repo_dir/tests/peer" -p 'test_*.py' -v
