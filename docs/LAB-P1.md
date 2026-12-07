# LAB-P1 — Standalone clinical backend

Assignment from Radiant Control, dated 2026-12-05. Investigation and implementation by The Nerd, 2026-12-06. Starting public main: `67a34dd3711310b5cc3dbebe4311c3a22a0057f8` (merged JSON scenario-library decision, PR #2). This is a candidate deployment pending independent Docker qualification, not an accepted runtime result.

## Investigation and evidence

The existing provider checkout is pinned to `HL7-DaVinci/br-provider@b9dcbdc523872a503046930fdae8e159fb68c0f4`. Its [Compose file](https://github.com/HL7-DaVinci/br-provider/blob/b9dcbdc523872a503046930fdae8e159fb68c0f4/docker-compose.yml) co-locates the provider and payer in FAST's network namespace, with a FAST health dependency on the payer. The DIET [isolated override](../deploy/isolated/docker-compose.isolated.yml) removes that namespace sharing but retains the inherited startup dependency and places the payer on its own private and peer networks. The payer inherits **no environment variables or external mounts** from upstream Compose; DIET adds Tomcat access-log settings. The provider, not payer, receives the local IG override and isolated Spring JSON. The [peer experiment](../tests/peer/run_reference.py) uses the actual payer at http://br-payer:8081 and posts a projected prefetch-only body to /cds-services/encounter-start-crd. It historically observed HTTP 200 and cards, with other reference services still alive. That establishes the request path, not standalone dependency elimination.

The selected image is `hlseven/davinci-br-payer@sha256:6074aebc39929a00cf93c1efa28c227eb46aab2418afa208eb293133cb150d8c` in [reference-stack.json](../config/reference-stack.json). The historical [dependency inventory](evidence/P-027-dependency-inventory.csv), C02, records an observed amd64 manifest, config image ID, HAPI 8.8.0 and Java 21.0.11. The OCI revision label points to `09d794e202717b4f6c86823626d05eb8667f4010` in br-payer; the source-to-binary link is corroborated, not attested. Source findings below use that revision, not a newer tag.

- [Dockerfile](https://github.com/HL7-DaVinci/br-payer/blob/09d794e202717b4f6c86823626d05eb8667f4010/Dockerfile): Bun and Maven are build-stage dependencies. The published runtime is distroless Java 21, nonroot 65532, with the WAR, static frontend/docs, packaged resources and Java agent. No shell or curl assumption.
- [application.yaml](https://github.com/HL7-DaVinci/br-payer/blob/09d794e202717b4f6c86823626d05eb8667f4010/server/src/main/resources/application.yaml): HTTP 8081; HAPI R4, embedded in-memory H2, CDS Hooks enabled, CRD 2.2.1/DTR 2.2.0/PAS 2.2.1/CDex 2.1.0 installed at startup, packaged examples, seed-data and library. VSAC_API_KEY defaults empty (optional terminology; historical limitations remain). No external database. [DataInitializer](https://github.com/HL7-DaVinci/br-payer/blob/09d794e202717b4f6c86823626d05eb8667f4010/server/src/main/java/org/hl7/davinci/datainitializer/DataInitializer.java) loads classpath resources through the local DAO and resolves/compiles CQL libraries. Container readiness alone is insufficient.
- [StarterCdsHooksConfig](https://github.com/HL7-DaVinci/br-payer/blob/09d794e202717b4f6c86823626d05eb8667f4010/server/src/main/java/ca/uhn/fhir/jpa/starter/cdshooks/StarterCdsHooksConfig.java) registers /cds-services/*; GET /cds-services is discovery; POST /cds-services/encounter-start-crd is the target. [EncounterStartService](https://github.com/HL7-DaVinci/br-payer/blob/09d794e202717b4f6c86823626d05eb8667f4010/server/src/main/java/org/hl7/davinci/cdshooks/services/EncounterStartService.java) requires patient, coverage and encounter prefetch, with optional user, practitionerRoles, conditions and questionnaireResponses. Context requires userId, patientId and encounterId. [CdsServiceBase](https://github.com/HL7-DaVinci/br-payer/blob/09d794e202717b4f6c86823626d05eb8667f4010/server/src/main/java/org/hl7/davinci/cdshooks/shared/CdsServiceBase.java) rejects missing/multiple coverage and unhandled/missing payer identifiers. [ResourceResolver](https://github.com/HL7-DaVinci/br-payer/blob/09d794e202717b4f6c86823626d05eb8667f4010/server/src/main/java/org/hl7/davinci/common/ResourceResolver.java) searches supplied prefetch, then remote FHIR if configured, and local DAO when provided. Seed and prefetch resources matter; no extra initialization service is indicated.
- [run-clinical.sh](../scripts/run-clinical.sh) uses Compose up --wait followed by bounded GET /fhir/metadata polling (HTTP 200 and CapabilityStatement). It also uses browser tests, packet-header diagnostics and collects evidence before tearing down. The new check uses the payer metadata predicate plus actual CDS discovery and POST, and never invokes those integrated runners.

| Component | LAB-P1 disposition | Evidence and remaining qualification |
| --- | --- | --- |
| Da Vinci reference payer | Retain | Selected digest, service code, historical payer HTTP observed; standalone unexecuted. |
| Da Vinci reference provider | Omit from candidate | Supplies browser fixture/prefetch and proxy in v0.1; no payer mount or provider endpoint in projected request. Actual absence must be tested with POST. |
| FAST security reference implementation | Omit from candidate | Namespace and startup dependency in upstream Compose; removed namespace sharing in DIET; not a clinical dependency established by payer source. Verify actual standalone operation. |
| FHIR Candle | Omit from candidate | Upstream e2e-only external synthetic EHR; no fhirServer in this fixture. |
| Caddy | Omit from candidate | DIET test-only TLS terminator for FAST OAuth redirects; no browser or OAuth flow here. |
| Implementation guide packages | Retain all four selected top-level packages | Payer default installs them at startup; may affect CQL/validation. Reuse verified archives and local package URLs; no evidence authorizes eliminating any. Transitive packages and registry/cache behavior remain unqualified. |
| Bun | Omit from host/runtime candidate | Builds static SPA in payer image; installs provider/browser dependencies in v0.1 bootstrap. |
| Playwright | Omit from candidate | Browser test harness supplies the original projected fixture; JSON submission replaces it, not its clinical behavior. |
| Chromium | Omit from candidate | Browser execution only. |
| H2 / Java / HAPI / seed-data / CQL | Retain unchanged inside image | In-memory H2 and packaged resources are existing upstream runtime, not a new database/service. |
| Internet access | Retain ordinary bridge egress for initial qualification | Top-level IGs are locally pinned; transitive package fetches may still be required. Do not claim air-gapped operation. VSAC not configured. |

All omissions are source-derived **hypotheses**, not empirically eliminated dependencies. No attempt has been made to turn off IG installation, clinical reasoning, validation, seed loading or change payer code to achieve a response.

## Candidate topology and decisions

Host loopback diagnostic client -> 127.0.0.1:18081 -> br-payer:8081 on the project-owned backend bridge. Only the payer service, no fixed container name, no shared/external network, no Docker socket, no authority material, no peer, no custom service manager. Compose generates its container and network names; the backend alias and advertised FHIR base can be configured. The default host port avoids v0.1's 8081. The bridge permits normal egress for unresolved transitive dependencies. No additional ports or host-wide bind. Synthetic data only. Direct diagnostic calls are neither authenticated DIET exchange nor clinical conformance. The published loopback port is retained for P1 diagnostic qualification only. When authenticated participant exchange is introduced, direct backend access must become an explicit deployment option rather than an always-published bypass of participant authentication and authorization; the normal exchange path must not rely on it. That deployment change is deferred and is not implemented in P1.

The image pin is a literal in Compose so ambient environment cannot silently substitute a mutable tag. Offline test compares it with the canonical JSON pin; change both deliberately if a future approved selection changes. Only the selected top-level packages are hydrated using existing bootstrap_ig_packages.py and clinical-config.py; no provider clone, Bun, Playwright, Chromium or full bootstrap. Local packageUrl configuration is supported by upstream [configuration documentation](https://github.com/HL7-DaVinci/br-payer/blob/09d794e202717b4f6c86823626d05eb8667f4010/docs/configuration.md); its effect in this payer image is not yet verified. The alternative of allowing the payer to download all packages using upstream defaults would be closer to v0.1 but less controlled at the top-level archive byte boundary. The alternative of disabling package installation is rejected. The existing advertised FHIR base is configurable deployment metadata, not a change to clinical logic.

The payer retains its existing in-memory H2 behavior. Persistence means a long-lived service across requests, not preservation of payer H2 content across JVM restart. Do not infer durable clinical state or introduce a file database; upstream reloads packaged resources at startup. Runtime/config/qualification outputs use ignored .local/lab-p1 and evidence/runs/lab-p1-* paths. v0.1 paths, images, contracts, tests, historical evidence and runner remain unchanged.

## Scenario provenance

The public offline example's request.json is a DIET descriptor with a body commitment, not the original clinical JSON; its raw body was not published. Do not reconstruct exact bytes from a digest or import the historical archive. [P-019 projection code](../tests/d2b/isolated-crd.spec.ts) selects browser context/prefetch, adds a fresh hookInstance and requested CRD version, retains optional client configuration if present, drops fhirServer, fhirAuthorization, headers and cookies. The browser logs in as pra1234 and starts pat013. [Provider encounter constructor](https://github.com/HL7-DaVinci/br-provider/blob/b9dcbdc523872a503046930fdae8e159fb68c0f4/frontend/src/hooks/use-create-encounter.ts) creates an in-progress ambulatory encounter with check-up code 185349003 and runtime timestamp/id; use stable synthetic encounter ID/time instead. [Provider prefetch](https://github.com/HL7-DaVinci/br-provider/blob/b9dcbdc523872a503046930fdae8e159fb68c0f4/frontend/src/hooks/use-cds-hooks.ts) resolves discovery templates and filters to one coverage.

The candidate baseline is a source-derived reconstruction, **not the historic request or exact replay**. The source for pat013/cov013, org1234 and cond013a-d is the pinned provider [seed-data directory](https://github.com/HL7-DaVinci/br-provider/tree/b9dcbdc523872a503046930fdae8e159fb68c0f4/server/src/main/resources/seed-data): o2john_01__patient.json, o2john_02__coverage.json, 2. organization.json, o2john_03__condition{,B,C,D}.json; 1. practitioner.json and 6. practitioner-role.json establish the synthetic user and role IDs. The fixture preserves relevant patient age/gender, coverage status/class/beneficiary/payor, payer identifier, encounter type and condition code/reference relationships. It omits seed names, addresses, phone/email, provider NPI, subscriber identifier and unnecessary terminology displays; uses an obviously synthetic subscriber identifier and practitioner name; reduces role to practitioner reference; explicitly includes the payer organization in the coverage bundle, uses reserved example.invalid fullUrls, and declares an empty questionnaireResponses bundle rather than requiring an EHR fetch. No external FHIR server/authentication. The seven prefetch keys follow payer discovery source. The provider's actual runtime IDs, optional configuration and exact prefetched resources were not available. The fixed example UUID is a required CDS hookInstance, not a DIET transaction ID; subsequent qualification requests materialize new hook IDs and retain exact submitted bytes. The historical projection's requestedVersion scalar is retained; the identified source's CdsHooksRequest ignores extension during deserialization, so no assertion that the requested version is honored. The source association is not a clinical oracle.

No clinical expectations or observed results are embedded in the current manifest. Offline validation checks unique scenario IDs, nonblank entry fields, relative existing JSON request paths within the library, parseable request bodies and the required baseline; it deliberately does not impose clinical validity on future scenarios. Baseline-specific reference and prefetch assertions remain separate. The HTTP/application shape check in the qualification test is a separate technical acceptance predicate, not clinical correctness. Retain existing third-party attribution/limitations; no copied terminology expansion, credential, actual provider NPI or real patient information.

## Owner operation (Linux/WSL2)

From the repository root on the LAB-P1 branch, install Docker Engine + Compose v2, Git, Python 3.12/3.13 and curl, with access to the pinned image registry and selected HL7 package URLs. No full bootstrap or Bun needed for this candidate. Ensure host diagnostic port free; no need to start any v0.1 service.

```bash
# Optional, before preparation: choose a DNS alias and/or diagnostic port.
# export DIET_LAB_PAYER_HOST=lab-payer
# export DIET_LAB_PAYER_PORT=18081
# export DIET_LAB_PAYER_FHIR_URL=http://lab-payer:8081/fhir
bash scripts/prepare-lab-backend.sh
docker compose -p diet-lab-p1 -f deploy/lab/compose.yaml config --quiet
docker compose -p diet-lab-p1 -f deploy/lab/compose.yaml pull
docker compose -p diet-lab-p1 -f deploy/lab/compose.yaml up -d
docker compose -p diet-lab-p1 -f deploy/lab/compose.yaml ps
docker compose -p diet-lab-p1 -f deploy/lab/compose.yaml logs -f br-payer
```

The advertised FHIR base defaults to the service alias at port 8081; change DIET_LAB_PAYER_FHIR_URL and rerun preparation if host-facing links are desired. Keep alias/port environment consistent across Compose commands. Preparation re-verifies existing package bytes or downloads the four pins; rerun after configuration selection changes. Never add secrets to payer.env. No healthcheck assumes a shell inside distroless. Startup may take minutes; exit log-follow with Ctrl+C (does not stop service). Probe until both return HTTP 200, valid CapabilityStatement and a service entry with id encounter-start-crd and hook encounter-start. Default port shown:

```bash
BASE="http://127.0.0.1:${DIET_LAB_PAYER_PORT:-18081}"
curl --noproxy '*' -fsS -H 'Accept: application/fhir+json' "$BASE/fhir/metadata" > /tmp/diet-lab-metadata.json
curl --noproxy '*' -fsS "$BASE/cds-services"
curl --noproxy '*' -sS -w '\nHTTP %{http_code}\n' -H 'Content-Type: application/json' \
  --data-binary @config/scenarios/crd/baseline.json "$BASE/cds-services/encounter-start-crd"
docker compose -p diet-lab-p1 -f deploy/lab/compose.yaml stop br-payer
docker compose -p diet-lab-p1 -f deploy/lab/compose.yaml start br-payer
# Wait for both readiness probes again before submitting.
docker compose -p diet-lab-p1 -f deploy/lab/compose.yaml down
```

Use separate projects only with distinct free host ports. Do not run qualification concurrently with the normal lab on the same port. The lab has no v0.1 fixed names, network or published port by default, but simultaneous resource pressure and arbitrary port overrides are not qualified.

### Reproducible qualification and regressions

The existing operator CI job runs the offline scenario tests only; Docker qualification is not part of unittest discovery. The qualification test uses a **different** Compose project (diet-lab-p1-check), refuses pre-existing containers in that project, uses the same Compose definition, records subprocess exit codes/stdout/stderr, metadata and discovery responses, exact requests and responses, image IDs/RepoDigests/labels, effective config, topology, Java version, package provenance, startup, two requests on the same running JVM container, ordinary stop/start and a post-restart request. It requires HTTP 200 with a JSON cards array, allows zero cards, and does not infer clinical correctness. It leaves the project for inspection even on failure. A nonzero exit or missing exit record is not a pass. Review raw synthetic evidence for sensitive content and host-specific paths before public release. Do not upload unreviewed runtime logs.

```bash
git rev-parse HEAD
git status --short
bash scripts/prepare-lab-backend.sh
python3 -W error::ResourceWarning -m unittest discover -s tests/lab -v
python3 tests/lab/qualify_backend.py
# Inspect evidence/runs/lab-p1-*/exit-status.json and per-command records.
docker compose -p diet-lab-p1-check -f deploy/lab/compose.yaml ps -a
docker compose -p diet-lab-p1-check -f deploy/lab/compose.yaml logs br-payer
docker compose -p diet-lab-p1-check -f deploy/lab/compose.yaml down

# Existing v0.1 offline regressions; separate environment if necessary.
python3 -m pip install -r deploy/peer/requirements.txt
bash scripts/test-ledger.sh
bash scripts/test-peer.sh
PYTHONPATH=src python3 -W error::ResourceWarning -m unittest discover -s tests/verify -v
python3 -W error::ResourceWarning -m unittest discover -s tests/operator -v
python3 -W error::ResourceWarning -m unittest discover -s tests/clinical -p test_package_pins.py -v
# Separately, following existing RUNBOOK.md, not a prerequisite for lab operation:
# bash scripts/bootstrap.sh
# bash scripts/run-authenticated.sh
```

If qualification fails, preserve evidence; diagnose the actual failure before adding components or changing config. Specifically examine package fetch/merge and seed-load errors, discovery template requirements, payer identifier resolution and application response. Do not change clinical code, weaken assertions, assume a healthy container proves readiness, or reinterpret failure as a passing scenario.

## Gate and work log (2026-12-06)

| Gate | Status in this implementation |
| --- | --- |
| Source investigation / candidate composition | Source inspected; implementation proposed |
| Independent Docker startup, readiness | BLOCKED in author environment (Docker executable absent) |
| Baseline HTTP response, repeated operation, stop/start | PENDING owner execution; no observed standalone response |
| Minimal dependency set | Source-derived candidate only; PENDING execution |
| JSON scenario library | Added raw synthetic request and manifest; exact historical body unavailable |
| Regression preservation | No modifications to original runtime, clinical test assertions or evidence; full executable regression result pending |
| Reproducibility | Commands and qualification harness provided; Docker execution pending |

Author environment: Python 3.13.5, Git 2.47.3; command -v docker produced no path. Direct git ls-remote for public main failed DNS (exit 128). GitHub connector retrieved canonical starting SHA and source, including upstream references. No container/image/registry access or clinical observations were obtained in that environment. Existing workflow runs are distinct from standalone qualification and must be reviewed at the tested SHA. No tests are represented as passing without execution.

Changes for LAB-P1 only:
- deploy/lab/compose.yaml: single pinned payer, private project-owned bridge and loopback diagnostic port.
- scripts/prepare-lab-backend.sh: reuse selected archive validation and Spring mapping without provider checkout or browser setup.
- config/scenarios/crd/manifest.json and baseline.json: initial reusable request and manifest.
- tests/lab/test_scenarios.py: offline scenario consistency and image pin tests.
- tests/lab/qualify_backend.py: explicit owner qualification and evidence collection.
- docs/LAB-P1.md: this investigation, limits, dated work log and runbook; README.md and docs/RUNBOOK.md: links.
- No LAB-P2, no trust/receipt/ledger changes, no historical evidence edits, no archive import.

Open questions: actual standalone startup and CQL/IG dependency resolution, whether all four top-level packages are necessary, whether the reconstructed prefetch yields an accepted application response, whether external egress is needed after startup, and whether a fresh host with no caches can reproduce. A local package mount is not proof of an offline-capable deployment. The gate remains open until observed owner evidence and independent review.

## LAB-P1-R1 — Independent review remediation (2026-12-07)

Reviewed commit: `13956062d8dbe907c54f5689b207f8a539cfba41`. Red Star findings addressed: extend the existing operator job with offline lab tests; remove the single-scenario cardinality restriction while preserving baseline checks; correct the diagnostic BASE shell expansion and review the other command examples; explicitly defer making direct diagnostic access an opt-in deployment option until authenticated exchange is introduced. The new temporary-directory tests exercise additional and negative scenario definitions and invalid manifest references without adding clinical scenarios. Only this runbook, the lab offline tests and the existing offline workflow change. Docker Compose, qualification harness, baseline/manifest data, v0.1 code, tests and evidence remain unchanged. Runtime qualification remains pending; evaluate executable CI against the revised commit, not the previous review SHA.
