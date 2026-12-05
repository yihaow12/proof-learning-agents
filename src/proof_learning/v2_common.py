"""Shared storage and error boundaries for the opt-in synthetic pilot."""

from pathlib import Path

from .models import DomainError
from .store import Store


class V2Error(DomainError):
    def __init__(self, code: str, message: str, status: int = 409, **details):
        super().__init__(message, status)
        self.code = code
        self.details = details


def open_pilot_store(path: str) -> Store:
    store = Store(path, synthetic_pilot=True)
    with store.connect() as db:
        db.executescript(Path(__file__).with_name("v2_schema.sql").read_text(encoding="utf-8"))
        db.executescript("""
            CREATE TRIGGER IF NOT EXISTS pilot_sessions_only
            BEFORE INSERT ON sessions
            WHEN json_extract(NEW.state, '$.protocol_version') IS NOT 2
            BEGIN SELECT RAISE(ABORT, 'synthetic pilot requires protocol v2'); END;
            CREATE TRIGGER IF NOT EXISTS pilot_session_updates_only
            BEFORE UPDATE ON sessions
            WHEN json_extract(NEW.state, '$.protocol_version') IS NOT 2
            BEGIN SELECT RAISE(ABORT, 'synthetic pilot requires protocol v2'); END;
        """)
    return store
