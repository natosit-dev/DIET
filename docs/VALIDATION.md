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

The historical archive records are not packaged wholesale here. See PROVENANCE.json for revision anchors and evidence identities. A reviewed minimal verification bundle is pending; the verifier tests generate synthetic keys and artifacts independently of the clinical stack.

## Acceptance crosswalk

Supported means evidence supports the stated bounded property, not formal owner acceptance.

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
| A12 | Documented practice supported; approval pending | Claims scoped; final owner acceptance outstanding |

The original independent review supported the bounded architectural hypothesis and found no material runtime defect invalidating it; no new runtime correction requested. None of these gates is promoted to final owner PASS by publication preparation.

## This repository

Source transfer is distinct from validation. The historical control Git lookups were replaced by verbatim static fixtures. Fresh-clone regression, integrated execution, final content/rights review, and owner authorization remain pending. Results must identify the actual transferred revision. No new clinical run is claimed here.
