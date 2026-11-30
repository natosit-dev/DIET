"""P-018: force a real writer commit between the two lookup SELECTs."""
import concurrent.futures
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from diet_ledger import Ledger
from diet_ledger.ledger import digest


class ReadConsistencyTests(unittest.TestCase):
    def test_result_commit_between_lookup_reads(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path, pin = root / "recipient.sqlite", root / "recipient.pin"
            reader = Ledger.initialize(path, "recipient-B", pin)
            writer = Ledger(path, "recipient-B", pin)
            sender, tx = "sender-A", "tx-snapshot"
            descriptor = b"synthetic-request"
            response = b"synthetic-backend-response"
            self.assertEqual(("NEW", None), reader.reserve(sender, tx, descriptor))
            original_connect = reader._connect
            order = []
            case = self

            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                @contextmanager
                def interleaved_connect():
                    with original_connect() as db:
                        class InterleavedConnection:
                            def __enter__(self):
                                db.__enter__()
                                return self

                            def __exit__(self, *exc):
                                return db.__exit__(*exc)

                            def execute(self, sql, parameters=()):
                                if sql.startswith("SELECT kind,details FROM observations"):
                                    # get() has already fetched the transaction row.
                                    # Do not start the history SELECT until the separate
                                    # writer thread/connection has committed, or failed.
                                    case.assertEqual(["row_select"], order)
                                    pool.submit(writer.record_result, sender, tx, 200,
                                                response).result(timeout=5)
                                    order.append("writer_committed")
                                    cursor = db.execute(sql, parameters)
                                    order.append("history_select")
                                    return cursor
                                cursor = db.execute(sql, parameters)
                                if sql.startswith("SELECT descriptor,digest,result_status,result_bytes FROM recipient_transactions"):
                                    order.append("row_select")
                                return cursor

                        yield InterleavedConnection()

                # Only the reader's connection is instrumented; both SELECTs and
                # the writer's ordinary ledger transaction execute against SQLite.
                with patch.object(reader, "_connect", interleaved_connect):
                    first = reader.get(sender, tx)

            subsequent = reader.get(sender, tx)
            print(f"READ_INTERLEAVING order={order} first={first!r} subsequent={subsequent!r}", flush=True)
            self.assertEqual(["row_select", "writer_committed", "history_select"], order)
            self.assertEqual({"descriptor": descriptor, "digest": digest(descriptor),
                              "state": "RESULT_RECORDED", "result": (200, response),
                              "observations": [("RESERVED", b""),
                                               ("RESULT_RECORDED", digest(response).encode())]},
                             subsequent)
            self.assertEqual({"descriptor": descriptor, "digest": digest(descriptor),
                              "state": "PENDING_OR_UNKNOWN", "result": None,
                              "observations": [("RESERVED", b"")]}, first)

    def test_missing_lookup_preserves_interface_and_releases_snapshot(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path, pin = root / "recipient.sqlite", root / "recipient.pin"
            reader = Ledger.initialize(path, "recipient-B", pin)
            self.assertIsNone(reader.get("sender-A", "missing"))
            writer = Ledger(path, "recipient-B", pin)
            self.assertEqual(("NEW", None), writer.reserve("sender-A", "missing", b"request"))
            self.assertEqual("PENDING_OR_UNKNOWN", reader.get("sender-A", "missing")["state"])
