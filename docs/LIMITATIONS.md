# Limitations

DIET is a source-only, single-host, synthetic architectural experiment. No production deployment, clinical correctness, full CRD/DTR/PAS/ePA conformance, regulatory compliance or multi-host reliability claim.

- Trust bootstrap and directory distribution still exist. The test issuer is not an independent institutional trust authority. Offline use is bounded by snapshot validity and received updates; no instantaneous withdrawal, general rotation or live revocation guarantee. Clocks are assumed suitable for the lab; receipt observation tolerance is five seconds, not a guarantee of trusted signing time.
- One intact authoritative local SQLite ledger per participant is assumed. Suppressing repeat dispatch for tested reservations is not universal exactly-once business processing. Crash uncertainty, storage loss, backup/restore, concurrent distributed operation and independent institutional administration are not resolved.
- Established authorization rejection and unavailable authorization state fail closed differently. Neither certificate identity nor receipt proves patient consent, treatment relationship, purpose or actual policy enforcement.
- MATCH compares signed commitments in supplied evidence. It does not establish clinical truth, honest execution, complete observations, independently established issuer identity or custody. One snapshot per verifier invocation; multi-snapshot verification and a wait deadline are unresolved. Current uncertainty classification is characterized, not a comprehensive chronology/completeness policy.
- Existing redundant durable body storage is retained deliberately. Storage optimization and uncertainty-policy development are deferred; no migration, retention or deletion policy established.
- D2b packet summary had 21,362 kernel drops; not a complete trace and not an authenticated-edge capture. Scoped payer logs are not independently established backend business effects.
- Reference dependency pins and observed digests improve reproducibility but do not establish full build linkage, complete SBOM, bit-identical builds or independent IG tarball rehash. The observed build reused caches. Upstream terminology expansion and issuer metadata warnings occurred.
- The selected dependency inventory and third-party notices are preliminary qualification, not comprehensive license clearance; terminology and fixture redistribution rights require final review. No binary redistribution or production licensing authorization is implied.
- A11 remains partial. An owner-reported fresh checkout and integrated execution succeeded on a prepared host with existing system prerequisites and Docker build caches. Independent fresh-host execution, inspection of the new run's raw evidence, full dependency provenance and final acceptance remain outstanding.

These are deliberate boundaries of the experiment, not an assertion that production engineering is unnecessary.
