# LAB-P1 — Standalone clinical backend

Assignment from Radiant Control, dated 2026-12-05. Investigation and implementation by The Nerd, 2026-12-06. Starting public main: `67a34dd3711310b5cc3dbebe4311c3a22a0057f8` (merged JSON scenario-library decision, PR #2). Owner runtime qualification succeeded on 2026-12-07 at the R1 revision; independent archive inspection is recorded in LAB-P1-R2 below. This establishes the bounded standalone synthetic HTTP experiment, not clinical correctness or independent fresh-host reproduction.

## Investigation and evidence

The existing provider checkout is pinned to `HL7-DaVinci/br-provider@b9dcbdc523872a503046930fdae8e159fb68c0f4`. Its [Compose file](https://github.com/HL7-DaVinci/br-provider/blob/b9dcbdc523872a503046930fdae8e159fb68c0f4/docker-compose.yml) co-locates the provider and payer in FAST's network namespace, with a FAST health dependency on the payer. The DIET [isolated override](../deploy/isolated/docker-compose.isolated.yml) removes that namespace sharing but retains the inherited startup dependency and places the payer on its own private and peer networks. The payer inherits **no environment variables or external mounts** from upstream Compose; DIET adds Tomcat access-log settings. The provider, not payer, receives the local IG override and isolated Spring JSON. The [peer experiment](../tests/peer/run_reference.py) uses the actual payer at http://br-payer:8081 and posts a projected prefetch-only body to /cds-services/encounter-start-crd. It historically observed HTTP 200 and cards, with other reference services still alive. That establishes the request path, not standalone dependency elimination.

The selected image is `hlseven/davinci-br-payer@sha256:6074aebc39929a00cf93c1efa28c227eb46aab2418afa208eb293133cb150d8c` in [reference-stack.json](../config/reference-stack.json). The historical [dependency inventory](evidence/P-027-dependency-inventory.csv), C02, records an observed amd64 manifest, config image ID, HAPI 8.8.0 and Java 21.0.11. The OCI revision label points to `09d794e202717b4f6c86823626d05eb8667f4010` in br-payer; the source-to-binary link is corroborated, not attested. Source findings below use that revision, not a newer tag.

- [Dockerfile](https://github.com/HL7-DaVinci/br-payer/blob/09d794e202717b4f6c86823626d05eb8667f4010/Dockerfile): Bun and Maven are build-stage dependencies. The published runtime is distroless Java 21, nonroot 65532, with the WAR, static frontend/docs, packaged resources and Java agent. No shell or curl assumption.
- [application.yaml](https://github.com/HL7-DaVinci/br-payer/blob/09d794e202717b4f6c86823626d05eb8667f4010/server/src/main/resources/application.yaml): HTTP 8081; HAPI R4, embedded in-memory H2, CDS Hooks enabled, CRD 2.2.1/DTR 2.2.0/PAS 2.2.1/CDex 2.1.0 installed at startup, packaged examples, seed-data and library. VSAC_API_KEY defaults empty (optional terminology; historical limitations remain). No external database. [DataInitializer](https://github.com/HL7-DaVinci/br-payer/blob/09d794e202717b4f6c86823626d05eb8667f4010/server/src/main/java/org/hl7/davinci/datainitializer/DataInitializer.java) loads classpath resources through the local DAO and resolves/compiles CQL libraries. Container readiness alone is insufficient.
- [StarterCdsHooksConfig](https://github.com/HL7-DaVinci/br-payer/blob/09d794e202717b4f6c86823626d05eb8667f4010/server/src/main/java/ca/uhn/fhir/jpa/starter/cdshooks/StarterCdsHooksConfig.java) registers /cds-services/*; GET /cds-services is discovery; POST /cds-services/encounter-start-crd is the target. [EncounterStartService](https://github.com/HL7-DaVinci/br-payer/blob/09d794e202717b4f6c86823626d05eb8667f4010/server/src/main/java/org/hl7/davinci/cdshooks/services/EncounterStartService.java) requires patient, coverage and encounter prefetch, with optional user, practitionerRoles, conditions and questionnaireResponses. Context requires userId, patientId and encounterId. [CdsServiceBase](https://github.com/HL7-DaVinci/br-payer/blob/09d794e202717b4f6c86823626d05eb8667f4010/server/src/main/java/org/hl7/davinci/cdshooks/shared/CdsServiceBase.java) rejects missing/multiple coverage and unhandled/missing payer identifiers. [ResourceResolver](https://github.com/HL7-DaVinci/br-payer/blob/09d794e202717b4f6c86823626d05eb8667f4010/server/src/main/java/org/hl7/davinci/common/ResourceResolver.java) searches supplied prefetch, then remote FHIR if configured, and local DAO when provided. Seed and prefetch resources matter; no extra initialization service is indicated.
- [run-clinical.sh](../scripts/run-clinical.sh) uses Compose up --wait followed by bounded GET /fhir/metadata polling (HTTP 200 and CapabilityStatement). It also uses browser tests, packet-header diagnostics and collects evidence before tearing down. The new check uses the payer metadata predicate plus actual CDS discovery and POST, and never invokes those integrated runners.

| Component | LAB-P1 disposition at owner qualification | Evidence and remaining qualification |
| --- | --- | --- |
| Da Vinci reference payer | Retained; executed | Single Compose service, pinned digest observed, readiness and three direct CRD POSTs succeeded. |
| Da Vinci reference provider | Empirically omitted for this scenario | No service in qualification topology, no provider clone/build invoked by lab preparation, prefetch-only request. |
| FAST security reference implementation | Empirically omitted for this scenario | No service in qualification project; direct payer request does not use OAuth or UDAP. |
| FHIR Candle | Empirically omitted for this scenario | No EHR service in qualification topology and no fhirServer in requests. |
| Caddy | Empirically omitted for this scenario | No proxy service or OAuth redirect in the lab deployment. |
| Implementation guide packages | Retained; installation attempted, not complete | Four selected package identities/hashes in provenance match tested source; verification command exited 0; local read-only package mount and all four installation attempts observed at both startups. Eight resource validation/upload failures per startup. Individual package necessity not isolated. |
| Bun | Omitted from executed lab procedure | Pinned payer image already built; no Bun invocation in preparation/qualification path. Host absence not established. |
| Playwright | Omitted from executed lab procedure | No browser workflow invoked; raw JSON submitted with curl. Host absence not established. |
| Chromium | Omitted from executed lab procedure | No browser workflow invoked. Host absence not established. |
| H2 / Java / HAPI / seed-data / CQL | Retained inside image | Java and HAPI versions observed, jdbc:h2:mem:test_mem logged on both starts; packaged rules and seeds not disabled. Seed/parser warnings retained. No new database. |
| Docker Engine / Compose / Python / curl | Retained operator dependencies | Docker/Compose versions and curl command outcomes observed; Python 3.13.18 owner-reported. |
| Internet egress / transitive packages / terminology / cache | Unresolved | Ordinary bridge egress enabled; no egress isolation, transitive-package byte verification, fresh-host or cache-depletion experiment. VSAC not configured. |

The prior source-derived omissions are now supported by a successful single-payer Compose run for the specific prefetch-only baseline. This is not proof that these components are universally unnecessary for all hooks, nor a host-wide inventory or network trace. No claim of absolute dependency minimality is made. No attempt has been made to turn off IG installation, clinical reasoning, validation, seed loading or change payer code to achieve a response.

## Qualified topology and decisions

Host loopback diagnostic client -> 127.0.0.1:18081 -> br-payer:8081 on the project-owned backend bridge. Only the payer service, no fixed container name, no shared/external network, no Docker socket, no authority material, no peer, no custom service manager. Compose generates its container and network names; the backend alias and advertised FHIR base can be configured. The default host port avoids v0.1's 8081. The bridge permits normal egress for unresolved transitive dependencies. No additional ports or host-wide bind. Synthetic data only. Direct diagnostic calls are neither authenticated DIET exchange nor clinical conformance. The published loopback port is retained for P1 diagnostic qualification only. When authenticated participant exchange is introduced, direct backend access must become an explicit deployment option rather than an always-published bypass of participant authentication and authorization; the normal exchange path must not rely on it. That deployment change is deferred and is not implemented in P1.

The image pin is a literal in Compose so ambient environment cannot silently substitute a mutable tag. Offline test compares it with the canonical JSON pin; change both deliberately if a future approved selection changes. Only the selected top-level packages are hydrated using existing bootstrap_ig_packages.py and clinical-config.py; no provider clone, Bun, Playwright, Chromium or full bootstrap. Local packageUrl configuration is supported by upstream [configuration documentation](https://github.com/HL7-DaVinci/br-payer/blob/09d794e202717b4f6c86823626d05eb8667f4010/docs/configuration.md); the effective configuration and package installation attempts were observed in the owner run, with installation failures documented below. The archive does not contain the package tarballs for independent rehash. The alternative of allowing the payer to download all packages using upstream defaults would be closer to v0.1 but less controlled at the top-level archive byte boundary. The alternative of disabling package installation is rejected. The existing advertised FHIR base is configurable deployment metadata, not a change to clinical logic.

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

## Initial gate and work log (2026-12-06; historical, superseded by R2)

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

Open questions: actual standalone startup and CQL/IG dependency resolution, whether all four top-level packages are necessary, whether the reconstructed prefetch yields an accepted application response, whether external egress is needed after startup, and whether a fresh host with no caches can reproduce. A local package mount is not proof of an offline-capable deployment. These were the initial open questions before owner execution; R2 below records the observed resolution and residual limitations.

## LAB-P1-R1 — Independent review remediation (2026-12-07)

Reviewed commit: `13956062d8dbe907c54f5689b207f8a539cfba41`. Red Star findings addressed: extend the existing operator job with offline lab tests; remove the single-scenario cardinality restriction while preserving baseline checks; correct the diagnostic BASE shell expansion and review the other command examples; explicitly defer making direct diagnostic access an opt-in deployment option until authenticated exchange is introduced. The new temporary-directory tests exercise additional and negative scenario definitions and invalid manifest references without adding clinical scenarios. Only this runbook, the lab offline tests and the existing offline workflow change. Docker Compose, qualification harness, baseline/manifest data, v0.1 code, tests and evidence remain unchanged. At R1 handoff runtime qualification remained pending. The R1 offline and D2b workflow results have since completed successfully; see R2.

## LAB-P1-R2 — Owner qualification and closeout (2026-12-07)

**Disposition: PASS for the bounded standalone clinical backend technical qualification; documentation/evidence closeout submitted for Red Star review.** The owner executed the unmodified R1 runtime at `f2b885968c868a28803816c46357fa9cc29a5914`, clean working tree, original base `67a34dd3711310b5cc3dbebe4311c3a22a0057f8`. This is independent review of supplied artifacts, not an independent Docker rerun. The original archive `lab-p1-20261207T175818Z-2386080.zip` (343,981 bytes; SHA-256 `d3477f3022e3ff28f67688636a5ef22b4912b45df79ee0de891f1eb0cec9f8d2`) was inspected directly; archive CRC checks succeeded. Retain the original privately with the owner; the full archive, raw logs, host paths, private client addresses and redundant metadata are not published. See the [public selection manifest](../evidence/lab-p1/20261207/MANIFEST.json) and [qualification summary](../evidence/lab-p1/20261207/qualification-summary.json).

### Observations established

- Environment: owner reports Windows/WSL2, Python 3.13.18 and six passing offline scenario tests (the archive does not contain the Python version or unittest transcript). Captured Docker Desktop 4.94.0 (241994), Engine 29.8.2, Compose v5.5.1, linux/amd64, Temurin OpenJDK 21.0.11+10-LTS, HAPI FHIR 8.8.0, FHIR R4 4.0.1. The selected and observed image RepoDigest match; the inspect-reported ID in this run is also the selected digest. Record it as returned by Docker, not as proof of manifest-to-config equivalence with the older inventory. OCI revision label `09d794e202717b4f6c86823626d05eb8667f4010` corroborates the source selection but is not an attestation.
- Effective Compose config, startup/final ps and inspect: project diet-lab-p1-check, one br-payer service and project backend bridge; only 127.0.0.1:18081 -> 8081/tcp; read-only IG package mount, configured local package URLs and access logging. Preflight found no existing project containers. The package verification command exited 0; all four provenance entries match the selected reference. The archived selected-reference.json matches the tested Git blob exactly. Package archives themselves were not supplied for independent rehash.
- Initial startup: 12 connection-reset probes (curl 56, HTTP 000), then HTTP 200 FHIR CapabilityStatement and HTTP 200 CDS discovery at attempt 13. Restart: 13 such probes, then both readiness checks at attempt 14. Discovery advertises encounter-start-crd / encounter-start on both occasions. Spring startup logs report 35.607 and 35.91 seconds respectively. Readiness does not establish complete initialization.
- The first request's Git blob SHA matches config/scenarios/crd/baseline.json at the tested revision (`8cb39be254e33142fdecf40bb2a85b099727b0e8`); exact request SHA-256 `7c8c37de6f7bfd94e8c41a1b801c4d36400dc80a98a449e8b0f7087bd5ddc7a5`. The other two request JSON values differ only in hookInstance. All ten recorded HTTP request/response artifact SHA-256 values recomputed successfully against the original archive. Each POST returned 200, 3,712 bytes, two cards and one systemAction. Response JSON values were identical except for card UUIDs; these are three invocations, not exact DIET replay. Card summaries: Care management program available for Diabetes, COPD; Outpatient encounter eligibility verified. The systemAction proposes an Encounter coverage-information update. These are application observations, not independently validated clinical determinations or evidence that an EHR applied the update.
- The same container ID and process PID/StartedAt were observed before/after the first two requests (PID 2326). Compose stop exited 0, container state exited with PID 0 and exit 143; Compose start exited 0, same container ID with new PID 2608 and StartedAt. Third request succeeded on that process. Access logs corroborate two POSTs before stop and three cumulative after restart, each HTTP 200 and 3,712 bytes. Metadata/discovery access-log byte counts (2,156,920 and 9,295) differ from captured bodies (1,962,485 and 9,275); cause not determined. POST lengths agree. Both H2 connection initializations log jdbc:h2:mem:test_mem; persistent JVM service operation is not durable database state.
- 62 command records: 37 exit 0; the other 25 are the recorded readiness connection resets, exit 56. Qualification exit 0; collection exit 0. No down command captured (final payer running); operator cleanup is separate. The normal service lifecycle has been exercised with stop/start, not a fresh-host down/recreate run.

| Acceptance criterion | R2 disposition |
| --- | --- |
| Independent Compose deployment / readiness | PASS on owner WSL2 host, observed |
| Minimal dependency investigation | PASS bounded omission demonstration; further minimization and absolute minimality unresolved |
| Baseline CRD application response | PASS, three HTTP 200 responses and inspectable synthetic cards |
| Persistent requests / standard stop-start | PASS on owner host, same container/new process after restart |
| JSON scenario library | PASS unchanged fixture and manifest; first exact bytes verified |
| v0.1 regression preservation | PASS scoped CI on tested R1 SHA: [offline workflow](https://github.com/natosit-dev/DIET/actions/runs/47873239924) and [isolated D2b](https://github.com/natosit-dev/DIET/actions/runs/47873239915) completed successfully; not a fresh authenticated integrated run |
| Reproducibility | PASS owner execution using documented procedure; independent fresh-host/cache-depleted reproduction unresolved |

### Upstream initialization warnings — both startups

Package installer logged eight distinct validation failures (resource status not accepted value), each followed by upload failure, per startup: ValueSet/coverageDetail; StructureDefinition/CRDAppointmentBookContext, CRDOrderDispatchContext, CRDOrderSelectContext, CRDOrderSignContext; CodeSystem/PASTempCodes; ValueSet/MetricDataSource; StructureDefinition/PASMetricData. DataInitializer could not load CommunicationRequest-example.json after three passes at each startup. Lenient parser reported unknown element `organization ` (trailing space, once), unknown `intent` (twice), and incorrect type for `interpretation` (expected ARRAY, found OBJECT, once) per startup. Other upstream warnings remain in the private log. No repairs, disabled validations or changes to clinical behavior were made. An HTTP success cannot establish complete IG installation, clinical conformance, air-gapped operation, authenticated DIET exchange, durable payer clinical state or a universal minimum dependency set.

### Disclosure-reviewed public evidence and repository boundary

The public selection includes one exact synthetic response, exact HTTP observation ledger with all ten commitments and failed readiness probes, and a derived summary with scoped effective configuration, observed version/image identity, lifecycle states, package provenance, access rows excluding client IP, warning counts and exit outcomes. The first request is already present at the tested Git revision; avoid duplicating it. Raw remaining responses, metadata/discovery bodies, command argv, full logs and raw archive are retained privately, not part of this public selection. SHA-256 manifest distinguishes exact artifacts from derived summary; it is a consistency check, not external custody or independent attestation. Reviewed public contents for synthetic data and obvious secret/host path exposure; no comprehensive license or secret clearance claimed. Historical P-027 and v0.1 evidence are unchanged.

Repository state at closeout: PR #3 was already merged at 2026-12-07T18:15:53Z into `b5242c065b1a66b50130297a414e5267a6923bb9`, before this remediation; the merge tree matches the tested R1 tree. Closeout is documentation/evidence only on the existing feature branch, based on that merge, with no new merge or change to main. A merged PR cannot be marked ready for review again. Red Star must review this closeout commit separately; owner controls any follow-up PR/merge. No LAB-P2, scenario expansion, runtime change or historical evidence modification.
