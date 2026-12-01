# Reviewed evidence

The historical run and independent review are summarized in [validation](../docs/VALIDATION.md), with fingerprints in [provenance](../PROVENANCE.json).

The [offline verification example](example/README.md) is an exact-byte, deduplicated selection from fresh checkout run d2b-20261201T013748Z-63423. Its manifest records original archive paths, SHA-256 and the independent signature/commitment checks. It is runnable without Docker or participant state. The original archive is retained by the owner, not redistributed wholesale.

Raw clinical bodies, private keys, databases, full logs and ZIP archives are not part of the source distribution. The included public key is a synthetic test anchor, not independently established issuer provenance. The final scoped disclosure review found no obvious blocker to source-only experimental release; comprehensive legal clearance and exhaustive secret scanning are not established.
