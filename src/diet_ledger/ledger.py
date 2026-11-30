"""P-007: explicit SQLite ledger, no network, trust or clinical semantics.

Only a caller that has independently authenticated/authorized a peer may pass
its authenticated sender identifier to reserve(). Do not use untrusted headers.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import uuid
from contextlib import contextmanager, closing
from pathlib import Path
from typing import Callable


class ContinuityError(RuntimeError):
    """Missing, corrupt, replaced, or incompatible durable ledger."""


class CollisionError(RuntimeError):
    """Same authenticated sender and tx_id with different descriptor bytes."""


class MissingTransaction(RuntimeError):
    """Result or intent refers to an unknown transaction."""


SCHEMA_VERSION = 1


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _pin_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate continuity pin key: {key}")
        obj[key] = value
    return obj


def _reject_pin_constant(value):
    raise ValueError(f"nonstandard JSON numeric value: {value}")


class Ledger:
    """Open an already provisioned participant store, or explicitly initialize one.

    anchor_path is an independent, locally protected continuity pin. It is not
    a trusted third party, backup, or a solution to coordinated DB+anchor rollback.
    """

    def __init__(self, path: str | Path, participant_id: str, anchor_path: str | Path):
        self.path = Path(path)
        self.anchor_path = Path(anchor_path)
        self.participant_id = participant_id
        if not participant_id or not self.path.is_file() or not self.anchor_path.is_file():
            raise ContinuityError("ledger/anchor absent; explicit provisioning required")
        try:
            anchor = json.loads(self.anchor_path.read_bytes().decode("utf-8"),
                                object_pairs_hook=_pin_object,
                                parse_constant=_reject_pin_constant)
            if not isinstance(anchor, dict) or set(anchor) != {"participant_id", "ledger_id", "schema_version"}:
                raise ValueError("invalid continuity pin")
            if type(anchor["schema_version"]) is not int:
                raise ValueError("continuity pin schema_version must be an integer")
            for field in ("participant_id", "ledger_id"):
                if not isinstance(anchor[field], str) or not anchor[field].strip():
                    raise ValueError(f"continuity pin {field} must be a nonempty string")
            uuid.UUID(anchor["ledger_id"])
            if anchor["participant_id"] != participant_id or anchor["schema_version"] != SCHEMA_VERSION:
                raise ValueError("continuity identity/schema mismatch")
            self._ledger_id = anchor["ledger_id"]
            with self._connect() as db:
                if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise ValueError("SQLite quick_check failed")
                if db.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
                    raise ValueError("unknown schema version")
                identity = db.execute("SELECT participant_id, ledger_id FROM ledger_identity").fetchall()
                if identity != [(participant_id, anchor["ledger_id"])]:
                    raise ValueError("ledger continuity pin mismatch")
                for name in ("sender_intents", "recipient_transactions", "observations"):
                    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone():
                        raise ValueError(f"missing {name} table")
        except (sqlite3.Error, OSError, ValueError, KeyError, TypeError) as exc:
            raise ContinuityError(f"ledger verification failed: {exc}") from exc

    @classmethod
    def initialize(cls, path: str | Path, participant_id: str, anchor_path: str | Path) -> "Ledger":
        path, anchor_path = Path(path), Path(anchor_path)
        if not participant_id or not participant_id.strip():
            raise ValueError("participant identity required")
        if path.exists() or anchor_path.exists():
            raise ContinuityError("provisioning refuses existing ledger or anchor")
        if not path.parent.is_dir() or not anchor_path.parent.is_dir():
            raise ContinuityError("parent directory must already exist")
        ledger_id = str(uuid.uuid4())
        # Exclusive create prevents accidental opening/reinitializing an existing DB.
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        try:
            with closing(sqlite3.connect(path, timeout=2, isolation_level=None)) as db:
                cls._configure(db)
                db.execute("BEGIN IMMEDIATE")
                db.executescript("""
                    CREATE TABLE ledger_identity (participant_id TEXT NOT NULL, ledger_id TEXT NOT NULL);
                    CREATE TABLE sender_intents (
                        tx_id TEXT PRIMARY KEY, recipient_id TEXT NOT NULL,
                        descriptor BLOB NOT NULL, digest TEXT NOT NULL,
                        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                    );
                    CREATE TABLE recipient_transactions (
                        sender_id TEXT NOT NULL, tx_id TEXT NOT NULL,
                        descriptor BLOB NOT NULL, digest TEXT NOT NULL,
                        result_status INTEGER, result_bytes BLOB,
                        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        PRIMARY KEY(sender_id, tx_id),
                        CHECK ((result_status IS NULL AND result_bytes IS NULL) OR
                               (result_status BETWEEN 100 AND 599 AND result_bytes IS NOT NULL))
                    );
                    CREATE TABLE observations (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        role TEXT NOT NULL CHECK(role IN ('sender','recipient')),
                        party_id TEXT NOT NULL, tx_id TEXT NOT NULL,
                        kind TEXT NOT NULL, details BLOB NOT NULL,
                        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                    );
                    CREATE TRIGGER observations_no_update BEFORE UPDATE ON observations
                        BEGIN SELECT RAISE(ABORT, 'observations are append only'); END;
                    CREATE TRIGGER observations_no_delete BEFORE DELETE ON observations
                        BEGIN SELECT RAISE(ABORT, 'observations are append only'); END;
                    CREATE TRIGGER immutable_recipient BEFORE UPDATE OF descriptor,digest,sender_id,tx_id
                        ON recipient_transactions BEGIN SELECT RAISE(ABORT, 'immutable recipient request'); END;
                    CREATE TRIGGER immutable_sender BEFORE UPDATE ON sender_intents
                        BEGIN SELECT RAISE(ABORT, 'immutable sender intent'); END;
                    PRAGMA user_version=1;
                """)
                db.execute("INSERT INTO ledger_identity VALUES (?,?)", (participant_id, ledger_id))
                # executescript auto-commits; identity insertion is committed here.
            pin = (json.dumps({"participant_id": participant_id, "ledger_id": ledger_id,
                               "schema_version": SCHEMA_VERSION}, sort_keys=True,
                              ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode("utf-8")
            afd = os.open(anchor_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(afd, "wb") as out:
                out.write(pin)
                out.flush()
                os.fsync(out.fileno())
            return cls(path, participant_id, anchor_path)
        except BaseException:
            # Do not clean up silently: incomplete provisioning requires inspection.
            raise

    @staticmethod
    def _configure(db: sqlite3.Connection) -> None:
        db.execute("PRAGMA busy_timeout=2000")
        db.execute("PRAGMA foreign_keys=ON")
        if db.execute("PRAGMA journal_mode=WAL").fetchone()[0].lower() != "wal":
            raise ContinuityError("WAL unavailable")
        db.execute("PRAGMA synchronous=FULL")

    @contextmanager
    def _connect(self):
        db = None
        try:
            db = sqlite3.connect(self.path.resolve().as_uri() + "?mode=rw", uri=True, timeout=2,
                                 isolation_level=None)
            self._configure(db)
            if getattr(self, "_ledger_id", None) is not None:
                identity = db.execute("SELECT participant_id,ledger_id FROM ledger_identity").fetchall()
                if identity != [(self.participant_id, self._ledger_id)]:
                    raise ContinuityError("ledger identity changed since open")
            yield db
        except sqlite3.DatabaseError as exc:
            raise ContinuityError(f"SQLite failure: {exc}") from exc
        finally:
            if db is not None:
                db.close()

    @contextmanager
    def _write(self):
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
                db.execute("COMMIT")
            except BaseException:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise

    def record_sender_intent(self, tx_id: str, recipient_id: str, descriptor: bytes) -> str:
        """Durably commit sender intent before caller initiates outbound transport."""
        self._validate(tx_id, recipient_id, descriptor)
        h = digest(descriptor)
        with self._write() as db:
            prior = db.execute("SELECT recipient_id,descriptor FROM sender_intents WHERE tx_id=?", (tx_id,)).fetchone()
            if prior:
                if prior != (recipient_id, descriptor):
                    raise CollisionError("sender intent collision")
                return "EXISTS"
            db.execute("INSERT INTO sender_intents(tx_id,recipient_id,descriptor,digest) VALUES (?,?,?,?)",
                       (tx_id, recipient_id, descriptor, h))
            self._observe(db, "sender", self.participant_id, tx_id, "INTENT", b"")
        return "CREATED"

    def reserve(self, sender_id: str, tx_id: str, descriptor: bytes, *,
                admit_new: Callable[[], bool] | None = None) -> tuple[str, tuple[int, bytes] | None]:
        """Atomically reserve. Only NEW permits one backend dispatch after return.

        Returns (NEW|RECORDED|PENDING_OR_UNKNOWN, exact previously saved result).
        Optional admit_new is a short, side-effect-free predicate evaluated only
        for an absent row, inside the reservation transaction. False returns
        (NOT_ADMITTED, None) without creating a reservation or observation.
        Sender ID MUST already be authenticated; policy checks happen before call.
        """
        self._validate(sender_id, tx_id, descriptor)
        h = digest(descriptor)
        with self._write() as db:
            prior = db.execute("SELECT descriptor,digest,result_status,result_bytes FROM recipient_transactions WHERE sender_id=? AND tx_id=?",
                               (sender_id, tx_id)).fetchone()
            if prior:
                if prior[0] != descriptor or prior[1] != h:
                    raise CollisionError("authenticated sender + transaction ID reused with altered request")
                if prior[2] is None:
                    return "PENDING_OR_UNKNOWN", None
                return "RECORDED", (prior[2], prior[3])
            if admit_new is not None and not admit_new():
                return "NOT_ADMITTED", None
            db.execute("INSERT INTO recipient_transactions(sender_id,tx_id,descriptor,digest) VALUES (?,?,?,?)",
                       (sender_id, tx_id, descriptor, h))
            self._observe(db, "recipient", sender_id, tx_id, "RESERVED", b"")
        return "NEW", None

    def record_result(self, sender_id: str, tx_id: str, status: int, response: bytes, *,
                      result_details: bytes | None = None) -> None:
        """Commit exact response and optional opaque evidence in one transaction.

        Legacy callers retain the body digest observation. Evidence-bearing
        callers cannot retrofit or replace a previously recorded observation.
        """
        if not 100 <= status <= 599 or not isinstance(response, bytes):
            raise ValueError("HTTP status and raw response bytes required")
        if result_details is not None and not isinstance(result_details, bytes):
            raise TypeError("immutable result evidence bytes required")
        with self._write() as db:
            row = db.execute("SELECT result_status,result_bytes FROM recipient_transactions WHERE sender_id=? AND tx_id=?",
                             (sender_id, tx_id)).fetchone()
            if row is None:
                raise MissingTransaction("reservation absent")
            if row[0] is not None:
                if row != (status, response):
                    raise CollisionError("recorded result is immutable")
                if result_details is not None:
                    prior = db.execute("SELECT details FROM observations WHERE role='recipient' AND party_id=? AND tx_id=? AND kind='RESULT_RECORDED'",
                                       (sender_id, tx_id)).fetchall()
                    if prior != [(result_details,)]:
                        raise CollisionError("recorded evidence is immutable")
                return
            db.execute("UPDATE recipient_transactions SET result_status=?,result_bytes=? WHERE sender_id=? AND tx_id=?",
                       (status, response, sender_id, tx_id))
            self._observe(db, "recipient", sender_id, tx_id, "RESULT_RECORDED",
                          digest(response).encode() if result_details is None else result_details)

    def observe(self, role: str, party_id: str, tx_id: str, kind: str, details: bytes = b"") -> None:
        """Append an observation; uncertainty is never rewritten retroactively."""
        if role not in {"sender", "recipient"} or not kind or not isinstance(details, bytes):
            raise ValueError("invalid observation")
        with self._write() as db:
            table = "sender_intents" if role == "sender" else "recipient_transactions"
            key = (tx_id,) if role == "sender" else (party_id, tx_id)
            where = "tx_id=?" if role == "sender" else "sender_id=? AND tx_id=?"
            if not db.execute(f"SELECT 1 FROM {table} WHERE {where}", key).fetchone():
                raise MissingTransaction("cannot observe nonexistent transaction")
            self._observe(db, role, party_id, tx_id, kind, details)

    def get(self, sender_id: str, tx_id: str):
        """Read recipient status and event history; caller enforces current authorization."""
        with self._connect() as db, db:
            # Explicit deferred read transaction: both SELECTs see one WAL snapshot.
            db.execute("BEGIN")
            row = db.execute("SELECT descriptor,digest,result_status,result_bytes FROM recipient_transactions WHERE sender_id=? AND tx_id=?",
                             (sender_id, tx_id)).fetchone()
            if not row:
                return None
            events = db.execute("SELECT kind,details FROM observations WHERE role='recipient' AND party_id=? AND tx_id=? ORDER BY id",
                                (sender_id, tx_id)).fetchall()
            return {"descriptor": row[0], "digest": row[1], "state": "RESULT_RECORDED" if row[2] is not None else "PENDING_OR_UNKNOWN",
                    "result": (row[2], row[3]) if row[2] is not None else None, "observations": events}

    @staticmethod
    def _observe(db, role, party_id, tx_id, kind, details):
        db.execute("INSERT INTO observations(role,party_id,tx_id,kind,details) VALUES (?,?,?,?,?)",
                   (role, party_id, tx_id, kind, details))

    @staticmethod
    def _validate(*items):
        if any(not isinstance(item, str) or not item for item in items[:-1]):
            raise ValueError("nonempty identifiers required")
        if not isinstance(items[-1], bytes):
            raise TypeError("immutable raw descriptor bytes required")
