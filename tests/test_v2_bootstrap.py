"""Pilot opt-in must preserve the legacy database and refuse cross-protocol writes."""

import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient

from proof_learning.agents import Team
from proof_learning.app import create_app
from proof_learning.controller import Controller
from proof_learning.store import Store
from proof_learning.v2_common import open_pilot_store
from tests.helpers import FakeProvider


class PilotBootstrapTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.legacy = Path(tmp.name) / "learning.db"
        self.pilot = Path(tmp.name) / "fixtures.db"
        self.controller = Controller(Store(str(self.legacy)), Team())

    def test_explicit_activation_and_protocol_isolation(self):
        with patch.dict("os.environ", {"PROOF_V2_FIXTURES": "0"}):
            with TestClient(create_app(self.controller)) as client:
                self.assertFalse(client.get("/api/config").json()["synthetic_pilot"])
                self.assertEqual(client.get("/api/v2/config").status_code, 404)
                record = client.post("/api/sessions", json={"scope": ["divisibility"]}).json()
        self.assertFalse(self.pilot.exists())
        with TestClient(create_app(self.controller, pilot_db=str(self.pilot), pilot_worker=False)) as client:
            self.assertTrue(client.get("/api/config").json()["synthetic_pilot"])
            config = client.get("/api/v2/config").json()
            self.assertEqual(config["evidence_kind"], "synthetic")
            response = client.post("/api/v2/sessions", json={"sequence_id": config["sequences"][0]["id"]})
            self.assertEqual(response.status_code, 201, response.text)
            pilot_id = response.json()["id"]
            self.assertEqual(client.get(f"/api/sessions/{pilot_id}/export").status_code, 404)
            self.assertEqual(client.get(f"/api/v2/sessions/{record['id']}/export").status_code, 404)
            self.assertEqual(client.get(f"/api/sessions/{record['id']}").json(), record)
            self.assertEqual(client.get(f"/api/v2/sessions/{pilot_id}").headers["cache-control"], "no-store")

    def test_fixture_install_refuses_existing_legacy_records(self):
        record = self.controller.start(["divisibility"])
        with self.assertRaisesRegex(ValueError, "empty file"):
            open_pilot_store(str(self.legacy))
        self.assertEqual(self.controller.get(record["id"]), record)
        with self.controller.store.connect() as db:
            self.assertEqual(db.execute("PRAGMA application_id").fetchone()[0], 0)
            self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='item_revisions'").fetchone())

    def test_pilot_does_not_inherit_an_unmarked_legacy_provider(self):
        configured = Controller(self.controller.store, Team(FakeProvider()))
        app = create_app(configured, pilot_db=str(self.pilot), pilot_worker=False)
        self.assertIsNotNone(app.state.controller.team.reviewer.provider)
        self.assertIsNone(app.state.receipts.reviewer.provider)

    def test_reopened_pilot_enforces_foreign_keys_and_refuses_legacy_writers(self):
        open_pilot_store(str(self.pilot))
        store = open_pilot_store(str(self.pilot))
        with self.assertRaisesRegex(ValueError, "separate database"):
            Store(str(self.pilot))
        with store.connect() as db:
            self.assertEqual(db.execute("PRAGMA foreign_keys").fetchone()[0], 1)
            with self.assertRaisesRegex(sqlite3.IntegrityError, "requires protocol v2"):
                db.execute("INSERT INTO sessions VALUES ('legacy', 0, '{}')")
