# Architecture

DIET separates the functions of governance, trust bootstrap, participant-local clinical exchange and independent evidence verification. It tests whether a mandatory central transaction relay is necessary for the bounded operation.

```text
        Test issuer / signed directory
          | provision       | provision
          v                 v
  Sender edge <--- mTLS ---> Recipient edge ---> existing payer
  local SQLite               local SQLite
          |                 |
          +-- signed evidence --+
                      |
               offline verifier
```

Each participant has its own credentials, signed directory, policy and authoritative local SQLite ledger. Test bootstrap establishes the trust material and is absent from individual transactions. Directory and governance functions are not eliminated; their publication and distribution can occur outside the exchange path.

The sender resolves the recipient from the signed snapshot, records intent and connects directly using mTLS. Both parties bind verified transport certificates to directory membership. The recipient applies local operation-specific policy before dispatch and release, reserves transaction identity and request commitment durably, invokes the reference clinical backend, commits result and signs its receipt. The sender validates the returned evidence and response bytes, persists them, and signs a distinct observation. Authorized exact replay uses committed result bytes, not a second dispatch. The standalone verifier compares exported commitments under independently selected trust and expectation material; it is not a mandatory runtime service.

The clinical control separately exercises isolated provider/payer reference components, outage and restoration. The authenticated experiment projects one CRD encounter-start request through DIET edges to the reference payer; it is not a complete browser-to-DIET workflow. Existing reference software performs clinical processing, not DIET.

| Component | Responsibility |
|---|---|
| src/diet_peer | Test provisioning, participant identity/transport, local authorization, exchange and export |
| src/diet_ledger | Participant-local durable reservation, result and observation storage |
| src/diet_verify | Independent file-based signature and commitment classification |
| config, deploy, scripts | Declarative selections, reference stack and execution |
| tests | Ledger, peer, verifier, operator and clinical controls |
| ui | Optional local Runbook UI; no new network service in exchange path |

See the implemented [peer](../contracts/peer-v1.md) and [evidence](../contracts/evidence-v1.md) profiles and [limitations](LIMITATIONS.md). The directory is static and signed; this does not demonstrate general-purpose discovery, production revocation, independent institutional administration or a live UDAP deployment.
