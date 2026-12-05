# DIET v0.2 — Persistent Exchange Lab

Version: 0.2 | Date: 2026-12-05 | Status: initial plan merged in PR #1; JSON scenario-library decision added for review
Baseline: public main at `b425f3b7d7345474eb56375f7c52caec8b281828` (v0.1.0 ref resolved to the same commit at setup).

## Purpose

Turn the bounded v0.1 experiment into a persistent laboratory for studying direct authenticated healthcare exchange. A lab is a deployment of DIET, not a separate exchange implementation. Separate provisioning, service operation, transaction initiation, evidence verification and experimental orchestration. Keep the existing isolated/authenticated experiment and its evidence intact.

MVP: one Docker host, two configured synthetic participants, existing pinned Da Vinci payer, repeated prefetch-only CRD encounter-start requests, local participant ledgers, signed bilateral evidence. Future independently operated labs should be possible without requiring their interconnection now.

## Existing assets and constraints

- [Peer runtime](../src/diet_peer/__main__.py): serve, freeze, send, export. Reuse these; serve already runs a persistent listener.
- [Peer contract](../contracts/peer-v1.md) and [evidence contract](../contracts/evidence-v1.md): preserve exact-byte commitments, authenticated endpoint/identity binding, current local authorization, durable reservation/result, replay and unknown-outcome semantics.
- [Provisioning](../src/diet_peer/provision.py): current lab CA and transport certificates last two days; signed directory lasts one hour. Directory validation caps snapshot validity at 24 hours and persists generation/digest rollback protection. Provisioning refuses existing state. Do not silently bypass these controls.
- [Pinned reference configuration](../config/reference-stack.json), [peer configuration](../config/peer-experiment.json), [peer image](../deploy/peer/Dockerfile), [clinical runner](../scripts/run-clinical.sh), [reference experiment](../tests/peer/run_reference.py). Reuse pinned images and clinical dependencies; determine the minimum payer dependency set by execution.
- Current recipient dispatch and descriptor validation are intentionally restricted to CRD encounter-start. Variations of request content are in scope; additional hooks and operation dispatch generalization are not.
- Current server is sequential. No throughput or concurrency claims. Existing sender CLI can submit independently of a receiving listener; do not add inbound authority to the sender merely for symmetry.

## Target deployment

```text
Offline lab authority
   | provision / explicitly renew signed directory
   v
Peer A (own credentials, policy, SQLite) <-- mTLS --> Peer B (own credentials, policy, SQLite)
   ^                                                     |
   | existing CLI                                        v
Synthetic CRD request source                       Pinned reference payer
   |
   +-- export transaction artifacts --> independent offline verifier
```

Compose owns service lifecycle. Stable, configurable DNS names must agree with certificate SANs and signed endpoint bindings. Peer network and private backend network are separate; only the receiving edge needs access to the payer. No central relay, public ingress, Docker socket mounts or authority private keys inside peer services. Use least privilege, separate writable participant state, ignored local runtime artifacts, and narrow build contexts. No PHI or live clinical traffic.

## Build sequence

### P1 — Deployment
Create a standalone Compose profile using the existing peer image and pinned reference payer. Determine minimum backend requirements experimentally; avoid provider frontend, browser, Bun and Playwright dependencies unless needed for actual service operation. Use a distinct Compose project, names, ports and state root. Guard against conflicts with v0.1 runner, which uses fixed container names; do not assume simultaneous runs work. Separate runtime lifecycle from experiment collection and cleanup.

Gate: standalone backend starts, known baseline request produces an observed response, selected image/config/dependency provenance recorded; topology documented. Direct backend diagnostic calls are not evidence of authenticated DIET exchange.

### P2 — Provisioning and trust lifecycle
Keep v0.1 defaults and regression behavior. Add an explicit lab initialization path with configurable participant identifiers/endpoints, appropriate synthetic CA and leaf validity, and persistent keys/ledger pins. Retain offline authority material outside runtime mounts. Initialization must refuse an existing or partial state root; provide explicit recovery instructions. Add signed directory renewal with strictly increasing generations, unchanged member identity/receipt keys for renewal, and atomic replacement of each participant's snapshot. Reject rollback, same-generation substitution, invalid/expired snapshots; test interrupted distribution and recover without reverting generation. Preserve original archived snapshots for historical verification. Report expiration and renewal needs; retain the 24-hour snapshot bound. A manual renewal path suffices for attended MVP; unattended continuous operation needs an explicitly configured external renewal schedule with protected signing authority or a separately approved trust model. Never silently extend validity, disable checks or regenerate ledgers. Document certificate expiry and explicit recovery; full credential rotation is deferred.

Gate: renewal and participant restart retain identity, ledger history and trust watermark; expired material fails closed, new valid snapshot restores exchange. No authority private material mounted in runtime.

### P3 — Persistent exchange
Use existing serve/freeze/send/export commands. Compose stop/start and restart must not reprovision. Expose readiness and trust status without weakening mTLS or adding a control-plane API. Prefer explicit startup/readiness checks over inventing an unauthenticated health endpoint. Use persistent mounts and per-transaction output directories. Ensure sender cannot directly access payer on the private backend network. Record failures and distinguish service availability from trust validity.

Gate: multiple distinct authenticated transactions execute without restarting or reprovisioning; stop/start preserves state and exact replay semantics.

### P4 — CRD variations
Use the existing projected synthetic request as the baseline. The scenario library is version-controlled JSON data, not executable scenario scripts or hard-coded Python branches. Keep a reusable scenario manifest and individual raw CDS Hooks request fixtures under config/scenarios/crd/. Each manifest entry identifies a stable scenario ID, description, relative request-file path and optional evidence-backed expectations; keep execution settings and results outside the scenario definition. The request fixture is a standalone JSON request body, not an envelope containing test metadata. Use a generic runner that accepts any supported request file and creates unique transaction identifiers per new execution. Preserve exact submitted request and frozen descriptor bytes, and retain outputs even on failure. If runtime fields are materialized, retain both source fixture identity and exact materialized bytes. Do not silently modify requests during replay. Thin CLI wrapper around existing commands; exact replay must reuse the original descriptor and body, not re-freeze. New transactions use fresh IDs. Include synthetic patient, coverage, practitioner, encounter and prefetch variations; no real-provider impersonation. Separate peer/transport rejection, authenticated recorded result, backend HTTP response and clinical correctness. Set clinical assertions only where an expected outcome is justified by the fixture/backend; otherwise record observations.

Gate: operator can initiate and inspect multiple different supported request bodies without changing or rebuilding DIET.

### P5 — Inspection and evidence
Use Compose logs, structured summaries and read-only ledger inspection (no direct mutation). Preserve request/response artifacts, descriptors, outcomes, source/image/config identity and per-transaction evidence. Export using existing tooling; independently pin issuer and expected transaction fields, verify archived receipts even after restart/renewal. Keep private keys and local ledgers out of public exports; review synthetic evidence before publication. No automatic redispatch after ambiguous outcomes.

Gate: independently verify a historical transaction after restart and directory renewal; verification works without live services.

### P6 — Validation and release
Run existing unit/CI and integrated v0.1 regressions with appropriate isolation from lab resources. Add a persistent-lab test suite. Record exact revision, environment, commands, expected/observed outcomes, exits and evidence. Owner performs local fresh-checkout run; independent reviewer checks actual artifacts and scoped claims. Document install, operation, renewal, recovery, evidence export and limitations. Release only after owner review; no claims of production readiness, general clinical conformance or cross-host interoperability.

## Acceptance matrix

| ID | Exercise | Required observation |
| --- | --- | --- |
| LAB-01 | Initialize, start, inspect | Stable services and distinct participant state; authority excluded from runtime |
| LAB-02 | Repeat initialization | Refuses existing state without mutation |
| LAB-03 | Multiple unique CRD requests | Independent transaction histories, no reprovision/restart |
| LAB-04 | Exact replay | Byte-identical committed response, no second backend dispatch |
| LAB-05 | Same transaction ID, changed valid descriptor/body | Collision, no dispatch |
| LAB-06 | Local policy withdrawal | Established denial; no result disclosure |
| LAB-07 | Backend unavailable and restored | Accurate failure/unknown outcome; fresh transaction works after recovery |
| LAB-08 | Restart and stop/start | Keys, pins, trust watermark and history retained |
| LAB-09 | Directory expiry, renewal, rollback | Fail closed; higher valid generation restores service; old generation rejected |
| LAB-10 | Historical export after renewal/restart | Independent receipt verification with independently selected trust and expectations |
| LAB-11 | Malformed CRD request | Scoped rejection recorded; no false clinical success |
| LAB-12 | Original regression | Original claims and historical artifacts unchanged |

Clinical observations: baseline; variations in synthetic patient, coverage, practitioner, encounter, missing prefetch resource. Expected cards/clinical outcomes must be established before interpreting them as conformance tests.

## Proposed operator interface (not yet implemented)

```bash
bash scripts/lab-init.sh
docker compose up -d --wait
bash scripts/lab-send.sh --sender sender-A --recipient recipient-B --request path/to/synthetic.json
docker compose ps
docker compose logs -f
bash scripts/lab-renew.sh
docker compose stop
docker compose start
```

Proposed additions: root compose.yaml or explicitly selected deploy/lab/compose.yaml, narrow .dockerignore/build context, config/lab.example.json, config/scenarios/crd/ (JSON manifest and JSON request fixtures), scripts/lab-{init,renew,send}.sh, tests/lab/, docs/LAB-{ARCHITECTURE,RUNBOOK}.md. Runtime state under ignored state/labs/ and evidence/labs/. Paths and CLI details are provisional; choose the simplest standard arrangement after reviewing actual dependencies. Do not scaffold unused frameworks.

## Deferred

Medilacra Workbench integration after standalone operation; NPD/NDH discovery and reconciliation (not a substitute for signed trust); multi-host connectivity; additional CRD hooks, DTR/PAS; dynamic enrollment; production credential rotation; UDAP expansion; concurrency/load; public ingress; real clinical data. No new database, custom service manager, central transaction manager or elaborate dashboard.

## Development and review

Public repository is the active development home. Preserve original archive and v0.1 ref, evidence and claims. Start subsequent task branches from updated main after each merge; use small reviewable commits and PRs, track decisions and work in public project documentation without importing unrelated private history. Owner controls scope and merge/release; implementation and independent review remain separate. No agent may weaken an invariant to obtain a passing test. First implementation task: P1 dependency and deployment investigation, with actual evidence and a minimal proposed Compose configuration. Stop at gate failure and document it rather than changing clinical or trust semantics.

Unresolved: minimum payer runtime dependencies; baseline fixture extraction without browser runtime; service/health check design; lab certificate lifetimes; scheduled renewal operational tradeoff. None of the persistent-lab behavior is established by this planning document.