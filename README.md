# DIET — Direct Independent Exchange and Trust

*It's What You Eat.*

DIET is an open-source architectural experiment investigating which functions of trusted healthcare exchange require centralized infrastructure and which can be performed independently by participating organizations.

The reference implementation demonstrates authenticated direct exchange, participant-local authorization, durable transaction records and independently verifiable bilateral evidence without a mandatory central transaction relay.

The scope is one synthetic projected CRD encounter-start operation, separate participant containers and a reference payer on one Docker host. DIET is not a production network, a full ePA implementation, or a claim of clinical conformance.

## Start here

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

**Release candidate:** clean-clone validation of this transferred repository, fixture and attribution review, A11 disposition and owner acceptance are pending. Historical results are not results of executing this repository.

DIET-authored source: Apache-2.0; third-party materials retain their licenses. See [LICENSE](LICENSE) and [THIRD_PARTY.md](THIRD_PARTY.md).
