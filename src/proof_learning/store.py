"""SQLite state + append-only command events, with optimistic concurrency."""

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from .models import DomainError


def encode(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class Store:
    # SQLite application ID for an isolated synthetic pilot database.
    PILOT_APPLICATION_ID = 0x504C5332

    def __init__(self, path: str, *, synthetic_pilot: bool = False):
        self.path = str(path)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            marker = db.execute("PRAGMA application_id").fetchone()[0]
            if synthetic_pilot and marker != self.PILOT_APPLICATION_ID:
                if marker or db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
                    raise ValueError("Choose an empty file or an existing synthetic pilot database.")
                db.execute(f"PRAGMA application_id = {self.PILOT_APPLICATION_ID}")
            elif not synthetic_pilot and marker == self.PILOT_APPLICATION_ID:
                raise ValueError("The legacy workbench requires a separate database from the synthetic pilot.")
            db.commit()
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY, version INTEGER NOT NULL, state TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS commands (
                    session_id TEXT NOT NULL, request_id TEXT NOT NULL, fingerprint TEXT NOT NULL,
                    result TEXT NOT NULL, PRIMARY KEY(session_id, request_id)
                );
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL,
                    version INTEGER NOT NULL, action TEXT NOT NULL, payload TEXT NOT NULL,
                    created_at TEXT NOT NULL, UNIQUE(session_id, version)
                );
            """)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                yield db
        finally:
            db.close()

    def create(self, state: dict):
        with self.connect() as db:
            db.execute("INSERT INTO sessions VALUES (?, ?, ?)", (state["id"], state["version"], encode(state)))
            db.execute("INSERT INTO events(session_id,version,action,payload,created_at) VALUES (?,?,?,?,?)",
                       (state["id"], 0, "start", encode({"scope": state["scope"]}), state["created_at"]))

    def get(self, session_id: str) -> dict:
        with self.connect() as db:
            row = db.execute("SELECT state FROM sessions WHERE id=?", (session_id,)).fetchone()
        if row is None:
            raise DomainError("Learning record not found.", 404)
        return json.loads(row["state"])

    def previously_seen(self, excluding_session: str) -> set[str]:
        # A local single-user database: starting a new record cannot make an old item unseen.
        with self.connect() as db:
            rows = db.execute("SELECT state FROM sessions WHERE id<>?", (excluding_session,)).fetchall()
        seen = set()
        for row in rows:
            state = json.loads(row["state"])
            tasks = state["archive"] + ([state["active"]] if state["active"] else [])
            seen.update(task["item_id"] for task in tasks)
        return seen

    @staticmethod
    def fingerprint(command: dict) -> str:
        return hashlib.sha256(encode(command).encode()).hexdigest()

    def cached(self, session_id: str, request_id: str, fingerprint: str) -> dict | None:
        with self.connect() as db:
            row = db.execute("SELECT fingerprint,result FROM commands WHERE session_id=? AND request_id=?",
                             (session_id, request_id)).fetchone()
        if row:
            if row["fingerprint"] != fingerprint:
                raise DomainError("This request ID was used for a different operation. Refresh and try again.", 409)
            return json.loads(row["result"])
        return None

    def commit(self, state: dict, expected_version: int, command: dict, result: dict, now: str) -> dict:
        fingerprint = self.fingerprint(command)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            cached = db.execute("SELECT fingerprint,result FROM commands WHERE session_id=? AND request_id=?",
                                (state["id"], command["request_id"])).fetchone()
            if cached:
                if cached["fingerprint"] != fingerprint:
                    raise DomainError("Request ID conflict.", 409)
                return json.loads(cached["result"])
            changed = db.execute("UPDATE sessions SET version=?,state=? WHERE id=? AND version=?",
                                 (state["version"], encode(state), state["id"], expected_version)).rowcount
            if changed != 1:
                raise DomainError("This learning record was updated in another window. The stored record is preserved; refresh to continue.", 409)
            db.execute("INSERT INTO commands VALUES (?,?,?,?)",
                       (state["id"], command["request_id"], fingerprint, encode(result)))
            db.execute("INSERT INTO events(session_id,version,action,payload,created_at) VALUES (?,?,?,?,?)",
                       (state["id"], state["version"], command["action"], encode(command), now))
        return result

    def events(self, session_id: str) -> list[dict]:
        self.get(session_id)
        with self.connect() as db:
            rows = db.execute("SELECT version,action,payload,created_at FROM events WHERE session_id=? ORDER BY version",
                              (session_id,)).fetchall()
        return [{"version": r["version"], "action": r["action"], "payload": json.loads(r["payload"]),
                 "created_at": r["created_at"]} for r in rows]
