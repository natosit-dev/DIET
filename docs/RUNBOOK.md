# Runbook

Use a fresh Linux or WSL2 checkout and do not run CLI, UI or other worktree clinical jobs concurrently. Use synthetic data only. Record revision, runtime, exits and evidence; preserve failures rather than changing code to pass.

## Offline regression

Follow the five suites in the [README](../README.md). Python 3.12/3.13, OpenSSL and the selected Python dependencies are needed; the ledger and operator tests use the standard library. CI defines the exact regression and diagnostic commands.

## Persistent lab backend (LAB-P1)

For the separate, synthetic standalone payer candidate, see [LAB-P1](LAB-P1.md) for minimal Compose operation, package preparation, scenario provenance and the independent qualification procedure. This does not run or replace the v0.1 clinical experiment.

## Clinical experiment

Prerequisites: Linux Docker daemon and Compose supporting the override/reset tags, Git, Python 3, jq, curl, Bun at the version in config/reference-stack.json, Chromium system libraries, access to public upstream and image registries. Bootstrap checks the selected upstream source and IG hashes. It may install browser OS prerequisites; use --skip-os-deps only when those prerequisites are already installed.

```bash
git rev-parse HEAD
git status --short
bash scripts/bootstrap.sh
bash scripts/run-authenticated.sh
```

For the isolated control alone:

```bash
bash scripts/run-clinical.sh --mode isolated --compare-control
```

The comparison uses verbatim historical Compose fixtures in tests/d2b/control; the normalized effective configuration hashes must match. The authenticated runner includes the isolated control and then the peer experiment. Inspect evidence/runs for source identity, selected configuration, dependency provenance, readiness, exit status, D2b and p019 results, topology and receipt exports. Preserve all evidence outside the source repository after disclosure review. A missing exit record is not success. Inspect Docker state after a failed/interrupted run; do not indiscriminately delete unrelated containers.

## Optional Runbook UI

```bash
python -m pip install -r ui/requirements.txt
python -m streamlit run ui/app.py --server.address 127.0.0.1
```

Open http://localhost:8501. Execute fixed commands, inspect artifacts, export selected synthetic evidence, and verify with independently supplied expected fields and issuer public-key pin. CLI works independently. UI bootstrap skips privileged OS dependency installation; use the CLI bootstrap above where needed. See [UI notes](../ui/README.md).

## Offline receipt verification

Install src/diet_verify/requirements.txt. Given actual exported artifacts, select the issuer public key independently, compare its SHA-256 to trusted provisioning material, and supply independently determined expected transaction fields:

```bash
bash scripts/verify-receipts.sh --issuer-key issuer.pem --issuer-id diet-test-directory --issuer-kid diet-test-directory --expected expected.json directory.jws sender.jws recipient.jws
```

Files are placeholders for actual export paths; preserve exact bytes. No live clinical stack or participant private state is required. A bundle-supplied key alone does not establish external issuer identity. See [evidence profile](../contracts/evidence-v1.md).

## Reproduction checks

Run all suites and the integrated experiment from a clean clone. Inspect configuration comparison, independent receipt verification, exact replay, backend log counts and cleanup. Record source SHA and raw evidence separately. Do not treat historical PASS or CI alone as fresh integrated execution.
