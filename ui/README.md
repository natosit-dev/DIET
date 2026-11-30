# DIET Runbook UI

Optional Linux/WSL2 local client; not part of the participant runtime. From the repository root:

```bash
python -m pip install -r ui/requirements.txt
python -m streamlit run ui/app.py --server.address 127.0.0.1
```

Open http://localhost:8501. Execute fixed CLI commands, Inspect current/historical runs, Export selected synthetic evidence, and Verify with independently selected issuer pin and expected transaction fields. Contextual help describes controls and artifacts. Install peer/verifier dependencies and CLI prerequisites separately.

UI jobs use a local advisory lock; it cannot serialize manual CLI or other worktree jobs. Do not edit/switch the checkout during execution. Missing exit record means unknown. Forced termination can prevent cleanup. Bootstrap skips privileged browser OS dependency installation; use CLI bootstrap if prerequisites are missing.

Exports are selected allowlisted files (32 MiB source limit), not complete evidence or automatic redaction. Review before disclosure. Verify records input hashes, expectation, verifier revision/dirty flag and CLI output without altering source evidence. MATCH is agreement under the supplied trust anchor, not clinical truth or external identity. See [runbook](../docs/RUNBOOK.md).
