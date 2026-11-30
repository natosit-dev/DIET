"""Portable operator entry point. Explicit descriptor creation and replay."""
import argparse
import sys
from pathlib import Path

from diet_ledger.ledger import digest
from .peer import Peer, descriptor, json_bytes, member, endpoint, parse
from .export import export_public


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("serve")
    freeze = sub.add_parser("freeze")
    freeze.add_argument("recipient")
    freeze.add_argument("tx")
    freeze.add_argument("body", type=Path)
    freeze.add_argument("descriptor", type=Path)
    send = sub.add_parser("send")
    send.add_argument("recipient")
    send.add_argument("body", type=Path)
    send.add_argument("descriptor", type=Path)
    send.add_argument("result", type=Path)
    export = sub.add_parser("export")
    export.add_argument("role", choices=["sender", "recipient"])
    export.add_argument("peer")
    export.add_argument("tx")
    export.add_argument("destination", type=Path)
    args = p.parse_args()
    if args.command == "export":
        export_public(args.root, args.role, args.peer, args.tx, args.destination)
        return 0
    peer = Peer(args.root)
    if args.command == "serve":
        directory, _ = peer.trust()
        _, port = endpoint(member(directory, peer.id)["endpoint"])
        with peer.server(("0.0.0.0", port)) as server:
            print("READY", flush=True)
            server.serve_forever()
    elif args.command == "freeze":
        with args.descriptor.open("xb") as f:
            f.write(descriptor(peer.id, args.recipient, args.tx, args.body.read_bytes()))
    else:
        raw = args.descriptor.read_bytes()
        status, outcome, body = peer.send(args.recipient, raw, args.body.read_bytes())
        with args.result.open("xb") as f:
            f.write(body)
        print(json_bytes({"status": status, "outcome": outcome, "tx_id": parse(raw)["tx_id"],
                          "request_sha256": digest(raw), "response_sha256": digest(body), "response_bytes": len(body)}).decode(), end="")
        return 0 if outcome == "recorded" else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
