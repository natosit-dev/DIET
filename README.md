# DIET — Direct Independent Exchange and Trust

*It's What You Eat.*

DIET is an open-source architectural experiment investigating which functions of trusted healthcare exchange require centralized infrastructure and which can be performed independently by participating organizations.

The reference implementation demonstrates authenticated direct exchange, participant-local authorization, durable transaction records and independently verifiable bilateral evidence without a mandatory central transaction relay.

The scope is one synthetic projected CRD encounter-start operation, separate participant containers and a reference payer on one Docker host. DIET is not a production network, a full ePA implementation, or a claim of clinical conformance.

## Start here

- [Persistent lab backend candidate (LAB-P1)](docs/LAB-P1.md): standalone payer investigation, setup and pending qualification.
- [Architecture](docs/ARCHITECTURE.md): boundaries and responsibilities.
- [Runbook](docs/RUNBOOK.md): regression, clinical and optional UI execution.
- [Validation](docs/VALIDATION.md): historical observations, claim-to-evidence matrix and release gates.
- [Limitations](docs/LIMITATIONS.md): what is not established.
- [Peer profile](contracts/peer-v1.md) and [evidence profile](contracts/evidence-v1.md): implemented experimental behavior.
- [Third-party notices](THIRD_PARTY.md) and [provenance](PROVENANCE.json).

## Quick start (Linux / WSL2)

Use Python 3.12 or 3.13 and OpenSSL. From the repository root:

```bash
python -m pip install -r deploy/peer/requirements.txt
bash scripts/test-ledger.sh
bash scripts/test-peer.sh
PYTHONPATH=src python -W error::ResourceWarning -m unittest discover -s tests/verify -v
python -W error::ResourceWarning -m unittest discover -s tests/operator -v
python -W error::ResourceWarning -m unittest discover -s tests/clinical -p test_package_pins.py -v
```

For the Docker clinical experiment, install the prerequisites and follow the runbook. It retrieves third-party reference software; no third-party container images or clinical packages are distributed here.

## Historical integrated observation

The November 30, 2026 run recorded an isolated clinical control (200 → 502 → 200), an authenticated synthetic request returning two CDS cards, byte-identical replay (4,040 bytes), local denial (403), one observed recipient-backend POST across first request/replay/denial, and two distinct valid signatures classified MATCH. Independent audit of supplied evidence passed 193 programmed consistency assertions, not 193 runtime tests. See the validation and limitations before interpreting these observations.

**v0.1.0 — initial experimental release:** an owner-executed fresh checkout at bf0e0a5214ec52cca3c79c01ac872cc7e6464e72 reproduced the bounded integrated result on December 1, 2026 UTC (November 30 local time). All 58 transferred source hashes matched; control configuration hashes matched; run and collection exited 0; authenticated result PASS and independent verifier MATCH were reported. Existing host dependencies and Docker caches were reused. The selected verification export has been independently checked and an exact-byte [offline example](evidence/example/README.md) is included. The owner approved source-only experimental release following final scoped review. A11 remains partial; independent fresh-host execution, raw clinical body/log audit for this run, comprehensive licensing and exhaustive secret scanning are not established. See [validation](docs/VALIDATION.md#fresh-checkout-reproduction).

DIET-authored source: Apache-2.0; third-party materials retain their licenses. See [LICENSE](LICENSE) and [THIRD_PARTY.md](THIRD_PARTY.md).
