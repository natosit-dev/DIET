# Implemented evidence profile — experimental v1

Inputs: independently selected issuer P-256 PEM public key, expected issuer ID and kid, one exact signed directory, independently supplied expected tx_id/sender_id/recipient_id/operation and zero or more compact JWS receipts. No participant private keys, network service or database required.

Exact ASCII compact JWS without trailing newline; protected header exactly alg, kid, typ. Directory uses ES256 and diet-directory+jws; receipts use Ed25519 and diet.receipt.v1. Explicit key/algorithm constraints, duplicate and unknown JSON members rejected, lowercase SHA-256 of exact bytes, UTC timestamps. Receipt maximum 16,384 bytes inclusive; directory maximum 32 KiB.

Directory schema diet-directory-v1, issuer diet-test-directory, generation 1 through 2^63-1, valid_from, exclusive valid_until, members. Interval at most 24 hours. Member fields: participant_id, endpoint (explicit HTTPS host:port), certificate_sha256, receipt_public_key (canonical unpadded base64url DER Ed25519 SPKI), operation crd-encounter-start-v1. Receipt kid is SHA-256 of SPKI bytes. Unique members, keys, endpoints and fingerprints.

Receipt schema diet.receipt.v1, tx_id, sender_id, recipient_id, operation, request_digest, response_digest, phase, outcome, observed_at, trust_snapshot_digest, policy_digest. Distinct parties; protected kid maps to claimed role. Recipient policy digest is SHA-256, sender null. Directory digest commits exact signed bytes.

| Phase | Signer | Outcome | Response digest |
|---|---|---|---|
| sender_observed | sender | response_observed | exact descriptor hash |
| recipient_result | recipient | response_observed | exact descriptor hash |
| sender_unknown | sender | outcome_unknown | null |
| recipient_unknown | recipient | outcome_unknown | null |

Response descriptor diet-response-v1 binds request_digest, actual HTTP integer status (200–599), content_type (single actual value or null), identity content_encoding and body_sha256. The participant validates actual bytes and framing; standalone verifier compares signed commitments, not raw bodies. Backend metadata is a recipient assertion.

Claimed observation must lie within the directory interval and be no more than five seconds after evaluation, inclusive. Historical snapshot may be expired at evaluation. No extension of admission or certificate validity, no actual signing time established. Preserve original result receipt and referenced directory/policy; replay may require distinct snapshots, which the current one-snapshot verifier cannot jointly classify MATCH.

Recipient commits result and evidence together; sender persists validated recipient evidence and exact response bytes before own signing, then commits observed result. Failures after possible dispatch preserve uncertainty or evidence-failure distinctions where storage permits; no fabricated durable evidence. Export uses an allowlist of descriptors, JWS, policy, public issuer key and manifest; excludes raw clinical body, private keys and databases.

Record classifications VALID, INVALID, UNVERIFIED. Valid conflicting expected-transaction commitments or inconsistent expected operation produce MISMATCH; otherwise invalid records take precedence, then unavailable verification material, then MATCH for distinct verified matching result phases, otherwise INCOMPLETE. Duplicate receipt copies do not satisfy both roles. No accepted deadline. CLI exits 0 for MATCH, 1 for other reported outcomes, 2 for usage errors. Directory current-validity and operation advertisement flags are separate from classification.

Current uncertainty coexistence behavior is characterized, not ratified as a complete chronology policy. MATCH establishes signed agreement under the supplied trust/expectation, not clinical truth, policy enforcement or complete evidence. The verifier uses pinned PyJWT and cryptography, registering the existing OKP implementation under Ed25519 with explicit key type checks; no custom signature algorithm.
