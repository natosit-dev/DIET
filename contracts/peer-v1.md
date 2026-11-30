# Implemented peer profile — experimental v1

This describes the bounded implementation, not a ratified interoperability standard. Runtime source and regression tests are authoritative for exact behavior.

Two participant-local edges use mTLS and verified server hostname/CA checks, bind TLS leaf DER SHA-256 fingerprints to signed-directory members, and use registered HTTPS endpoints. Local trust verifies a pinned issuer and durably tracks accepted snapshot generation/digest; rollback, same-generation substitution and invalid or expired snapshots are rejected. Offline use is bounded by the accepted snapshot validity.

The operation is crd-encounter-start-v1. A request descriptor is exact JSON bytes with schema diet-request-v1, sender_id, recipient_id, tx_id, operation, method, target, content_type, body_sha256 and admit_until. The peer sends the descriptor using X-DIET-Descriptor and validates actual operation and body. Commitments hash original descriptor bytes, not reserialized JSON.

Recipient policy (diet-policy-v1) is local, default deny and operation-specific. Recheck before dispatch and release/replay. Established rejection yields 403/denied; inability to establish authorization yields 502/unknown and stage-specific local evidence where persistence permits. No clinical result disclosure in either control response. A release denial may occur after backend commitment.

Record sender intent before dispatch. Recipient atomically reserves authenticated sender/transaction identity bound to request digest. Only the reservation creator dispatches. Persist complete response and recipient receipt before release. Exact replay returns committed bytes subject to current authorization; different digest collides. Pending/interrupted reservation is not automatically redispatched. Failed persistence before dispatch stops dispatch; possible processing without a durable result remains uncertain. Current wire outcomes include recorded, pending, unknown, denied, collision, invalid. No universal exactly-once claim.

Recorded peer results bind actual backend status and body to the original response descriptor, recipient receipt and archived signed directory (X-DIET-Response-Descriptor, X-DIET-Receipt, X-DIET-Directory; X-DIET-Body-SHA256). Sender validates evidence, persists exact observed bytes before signing, and commits its separate observation before returning recorded success. Historical recipient receipt validation does not reinstall old directory state. Unknown or evidence failure is recorded honestly where storage permits.

See [evidence profile](evidence-v1.md) for signed fields and verification. This profile preserves current behavior; it does not ratify deferred uncertainty interpretation, storage changes or production policy.
