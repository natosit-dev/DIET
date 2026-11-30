"""Real subprocess kill points; dispatch counter is a separately fsynced stub log."""
import os
import sys
from pathlib import Path

from diet_ledger import Ledger


def stub_dispatch(counter):
    with open(counter, "ab", buffering=0) as output:
        output.write(b"DISPATCH\n")
        os.fsync(output.fileno())
    return 201, b'{"synthetic":"stub-response"}'


def main():
    db, anchor, counter, stage = sys.argv[1:]
    ledger = Ledger(db, "recipient-B", anchor)
    state, result = ledger.reserve("authenticated-A", "crash-tx", b"POST /synthetic\\nrequest")
    if state == "NEW":
        if stage == "after_reservation":
            os._exit(71)
        result = stub_dispatch(counter)
        if stage == "after_backend":
            os._exit(72)
        ledger.record_result("authenticated-A", "crash-tx", *result)
        if stage == "after_commit":
            os._exit(73)
    print(state, flush=True)


if __name__ == "__main__":
    main()
