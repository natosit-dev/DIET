#!/usr/bin/env python3
"""Create a fail-closed, disposable compatibility overlay of pinned upstream setup."""
import difflib
import sys
from pathlib import Path

frontend, evidence = map(Path, sys.argv[1:])
source = frontend / "e2e/global-setup.ts"
original = source.read_text()
old = '    const code = (err as { cause?: { code?: string } })?.cause?.code;'
new = '''    const error = err as { code?: string; cause?: { code?: string } };
    const code = error?.cause?.code ?? error?.code;'''
if original.count(old) != 1:
    raise SystemExit("Pinned upstream readiness expression changed; review P-017 overlay")
patched = original.replace(old, new, 1)
setup = frontend / "e2e/diet-global-setup.ts"
config = frontend / "diet-playwright.config.ts"
config_text = '''import config from "./playwright.config";
export default { ...config, globalSetup: "./e2e/diet-global-setup.ts" };
'''
# Preserve the exact runtime deviation with the run, not the tracked upstream tree.
(evidence / "readiness-compatibility.diff").write_text("".join(
    difflib.unified_diff(original.splitlines(True), patched.splitlines(True),
                         fromfile="upstream/e2e/global-setup.ts",
                         tofile="e2e/diet-global-setup.ts")))
(evidence / "readiness-playwright-config.ts").write_text(config_text)
setup.write_text(patched)
config.write_text(config_text)
