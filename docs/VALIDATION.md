# Validation and evidence boundaries

## Historical integrated execution

Run authenticated-20261130T012846Z-2291fa2fb776, source 57cded67b7f49a5565cef076addea0d8cddf64e0. Operator/run/collection exits 0/0/0. Launch recorded dirty=true; subsequent owner inspection reported matching HEAD, no tracked diff and only an untracked prior evidence ZIP. This is not a contemporaneous clean-worktree attestation.

| Observation | Result | Qualification |
|---|---|---|
| Isolated clinical control | HTTP 200 / 502 / 200, two / null / two cards | Online, outage, restored |
| Authenticated synthetic request | HTTP 200, two CDS cards | Projected CRD encounter-start |
| Exact replay | 4,040-byte identical body | Raw first/replay bytes checked; not universal exactly-once |
| Local policy denial | HTTP 403, zero bytes | Policy withdrawal; no new observed dispatch |
| Recipient backend POST count | 0 / 1 / 1 / 1 | Independently recounted scoped payer access logs |
| Independent verifier | MATCH, two distinct VALID signers | Supplied test issuer; no external identity/custody established |
| Independent evidence audit | 193/193 consistency assertions | Audit of supplied artifacts, not runtime tests |

The selected ZIP contained 39 manifest entries; all exact sizes and hashes were checked. A supplementary archive added 43 checked entries and 11 matching overlapping artifacts. The 14,571-byte request and 4,040-byte first/replay response matched the signed descriptor commitments. ES256 directory and Ed25519 receipt signatures were independently verified. The independent audit was repeated with a path-only adjustment and byte-identical JSON output. P-036 independently executed 88 repository regression tests and 13 adapted independent tests at 7309c56d7c8e90b568c997b1a9b17a94f267c14b; no runtime delta from that candidate to the historical integrated revision was reported.

The historical archive records are not packaged wholesale here. See PROVENANCE.json for revision anchors and evidence identities. A reviewed minimal verification bundle from the fresh-checkout run is included in evidence/example; the verifier tests generate synthetic keys and artifacts independently of the clinical stack.

## Acceptance crosswalk

Supported describes evidence for the stated bounded property. The owner accepted the bounded release with A11 partial, not a blanket full-gate PASS.

| Gate | Historical assessment | Boundary |
|---|---|---|
| A01 | Supported | Two separately credentialed/networked local participants, one host |
| A02 | Supported | Actual projected synthetic request and response, not full browser path |
| A03 | Supported | Application/topology and scoped backend evidence; no complete authenticated-edge wire trace |
| A04 | Supported | Exercised test trust and negative TLS/binding controls |
| A05 | Supported | Limited local operation policy, not consent |
| A06 | Supported | Cached signed directory with authority unavailable, within validity |
| A07 | Supported | Exact replay and observed dispatch suppression, not universal business effects |
| A08 | Supported | Two signed observations under supplied test issuer, not independent external identity |
| A09 | Supported | Bounded standalone verifier and adversarial vectors |
| A10 | Supported | Exercised fault boundaries, not every failure mode on reference payer |
| A11 | Partial | Independent fresh full clinical execution and full build/dependency provenance not established |
| A12 | Documented practice supported | Claims scoped; owner accepted bounded publication |

The original independent review supported the bounded architectural hypothesis and found no material runtime defect invalidating it; no new runtime correction requested. The owner accepted the experimental release without promoting A11 or every gate to an unqualified PASS.

## This repository

Source transfer is distinct from validation. The historical control Git lookups were replaced by verbatim static fixtures. Hosted regression workflow 46507114050 passed all five jobs on ac0d796a14b648f2abdea74f31050550b6232443. The owner then executed the integrated experiment from a fresh clone at bf0e0a5214ec52cca3c79c01ac872cc7e6464e72.

## Fresh checkout reproduction

Run d2b-20261201T013748Z-63423, 2026-12-01 UTC (November 30 local). Basis: owner-supplied terminal transcript, result and verifier JSON displayed in conversation, and public export path inventory. Not a coordinator-executed clinical run or independently rehashed raw evidence archive.

| Observation | Reported result |
|---|---|
| Fresh checkout | Expected HEAD, initial git status empty; 58/58 source SHA-256 hashes matched |
| Bootstrap | Fresh pinned provider checkout; four selected IG package hashes verified |
| Configuration control | Both normalized hashes e6568d60dd5a1ccb4dac54948d56414f1ff38f8581fa667da9abbc6b7e27cc6e |
| Isolated control | Playwright 1 passed; readiness controls passed; payer stopped and restored |
| Integrated execution | run_exit 0, collection_exit 0, authenticated PASS |
| New transaction | 9826a707fdf44ff980136acdf2cb4084 |
| Authority removed | true before exchange |
| First and replay | 200/recorded, 4040 bytes each, identical reported response SHA-256 |
| Denial | 403/denied, zero bytes |
| Recipient backend | Counts before 0, after first 1, final 1 |
| CDS cards | 2 |
| Independent verifier | MATCH, three VALID input records representing two distinct signers, no missing phases; both context flags true |
| Cleanup | No reported peer cleanup failures; reference containers and networks removed |

The sender receipt appears twice with identical digest; this is not a third independent signer. The reported body and descriptor digests are different commitments. See PROVENANCE.json for the new run's reported fingerprints. No raw body rehash, independent backend log recount or independent issuer/expectation custody is claimed for this run. The supplied verification export has since been independently checked (below).

The fresh checkout reused OS/browser prerequisites and Docker build caches. The same upstream terminology, search initialization and issuer metadata warnings remain. A11 is materially strengthened for fresh-repository portability on a prepared host, but independent fresh-host execution and full dependency/build provenance remain unestablished; A11 stays partial. Final scoped disclosure review found no obvious blocker; owner accepted the source-only release within its disclosed limits. Raw clinical and backend-log artifacts for the new run were not supplied in the verification export.


### Fresh-run selected evidence inspection

Owner-supplied archive SHA-256 c04e6b6df6ef7dfff013797e5186171e80dd6cebeedef6722c1004ba08ce592f matched. Inspected 21 regular files, checked 12/12 participant-manifest artifact references and duplicate bytes, and independently verified the ES256 directory signature and both distinct Ed25519 receipt signatures using cryptography 46.0.4 without importing DIET. Exact request/response descriptor hashes, recipient policy commitment, expected transaction fields, signer roles and claimed observation intervals agree. The bundled verifier report records MATCH. No raw clinical body or payer log is present; reported dispatch counts and body digest equality are not independently recounted/rehashed for this run. The test public key and expected fields are supplied together with the evidence, not independent external provenance.

The [offline example](../evidence/example/README.md) retains 13 exact original files, deduplicated and renamed, with source paths and SHA-256 fingerprints in its manifest. The original participant manifests were checked but are not included in the compact example. No clinical payload, private key, credential or database was identified. This is selected-content review, not comprehensive license clearance or acceptance.

## v0.1.0 release disposition

Final independent publication review covered main `e44cc79a161e7abc5fc90b9c30be7b9e210810a7` and recommended GO for a source-only bounded experiment. Hosted workflow [46563001714](https://github.com/natosit-dev/DIET/actions/runs/46563001714) completed successfully with five successful jobs. The reviewer reported checking all 13 example artifact hashes and byte counts, manifest provenance hash, decoded receipt commitments, public-only PEM, and all 14 existing commit trees for unexpected historical or sensitive filenames. The reviewer did not execute Docker or repeat the cryptographic signature audit. No obvious disclosure blocker was identified; this is not comprehensive legal clearance or an exhaustive secret scan.

Owner disposition: proceed with v0.1.0 within these disclosed boundaries. A11 remains partial. No further integrated execution or runtime change is required for this bounded source-only release; no production, clinical conformance, or full reproducibility claim is authorized. Raw clinical bodies and payer logs from the fresh run remain independently unaudited. The release disposition is distinct from the actual GitHub visibility change and tag creation.
