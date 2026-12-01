# Offline verification example

Exact-byte deduplicated selection from owner run `d2b-20261201T013748Z-63423`, tested revision `bf0e0a5214ec52cca3c79c01ac872cc7e6464e72`. See MANIFEST.json for original paths, hashes and scope. No raw clinical content, private keys or credentials. This is a test anchor and bundled expectation, not independently established issuer identity or expectation custody.

From repository root:

```bash
python -m pip install -r src/diet_verify/requirements.txt
D=evidence/example
bash scripts/verify-receipts.sh --issuer-key "$D/issuer.pem" --issuer-id diet-test-directory --issuer-kid diet-test-directory --expected "$D/expected.json" "$D/directory.jws" "$D/sender.jws" "$D/recipient.jws"
```

Expected classification MATCH, two VALID distinct signers, no missing phases. Historical verification works after snapshot expiry; current snapshot validity can be false. Original verifier output supplied the sender receipt twice; example command deduplicates it. Compare classification and commitments, not timestamp or entire output bytes. The historical issuer PEM SHA-256 is `11f7174d02a097c74d502a383425619432e910473f06acfd21fb87b679b64919`; it is recorded for consistency, not independent trust. Request/response and policy descriptors are included for separate commitment checking; the CLI does not verify raw clinical bytes.
