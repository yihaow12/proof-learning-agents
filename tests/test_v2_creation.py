"""A dropped creation response must not consume a second initial assignment."""

import sqlite3
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from tests.helpers import Clock
from tests.test_v2_flow import command_body
from tests.test_v2_integration import SEQUENCES, make_app


URL = "/api/v2/sessions"


class PilotCreationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.clock = Clock()
        self.app = make_app(self.tmp.name, self.clock, None)
        self.store = self.app.state.pilot.store
        self.request = {"sequence_id": SEQUENCES["LC"], "request_id": "creation-001"}

    def counts(self):
        with self.store.connect() as db:
            return tuple(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                         for table in ("pilot_starts", "sessions", "events"))

    def test_recover_id_and_snapshot_after_restart_without_reassigning(self):
        with TestClient(self.app) as first:
            response = first.post(URL, json=self.request)
            self.assertEqual(response.status_code, 201)
            original = response.json()
        self.clock.advance(1)
        with TestClient(make_app(self.tmp.name, self.clock, None)) as client:
            recovered = client.post(URL, json=self.request)
            self.assertEqual(recovered.status_code, 201)
            self.assertEqual(recovered.json(), original)
            self.assertEqual(self.counts(), (1, 1, 1))
            # Simulate progress in another tab. Replay remains fixed and the
            # following GET, as used by the browser, reflects the latest state.
            path = f"{URL}/{original['id']}"
            command = command_body(original, "new_session")
            current = client.post(path + "/commands", json=command).json()
            self.assertEqual(current["version"], 1)
            self.assertEqual(client.post(URL, json=self.request).json(), original)
            self.assertEqual(client.get(path).json(), current)
            self.assertEqual(self.counts(), (1, 1, 2))

    def test_conflicting_sequence_is_rejected_and_remains_available(self):
        conflict = {**self.request, "sequence_id": SEQUENCES["CD"]}
        with TestClient(self.app) as client:
            self.assertEqual(client.post(URL, json=self.request).status_code, 201)
            refused = client.post(URL, json=conflict)
            self.assertEqual(refused.status_code, 409)
            self.assertEqual(refused.json()["error"]["code"], "idempotency_conflict")
            self.assertEqual(self.counts(), (1, 1, 1))
            # A legacy client can still use the unkeyed route.
            self.assertEqual(client.post(URL, json={"sequence_id": SEQUENCES["CD"]}).status_code, 201)
            self.assertEqual(self.counts(), (1, 2, 2))

    def test_concurrent_retries_create_one_assignment(self):
        barrier = threading.Barrier(2)

        def run():
            with TestClient(self.app) as client:
                barrier.wait(timeout=10)
                return client.post(URL, json=self.request)

        with ThreadPoolExecutor(max_workers=2) as workers:
            a, b = [future.result(timeout=15) for future in (workers.submit(run), workers.submit(run))]
        self.assertEqual((a.status_code, b.status_code), (201, 201))
        self.assertEqual(a.json(), b.json())
        self.assertEqual(self.counts(), (1, 1, 1))

    def test_failure_to_persist_creation_key_rolls_back_assignment_and_start_event(self):
        with self.store.connect() as db:
            db.execute("""CREATE TRIGGER abort_start BEFORE INSERT ON pilot_starts
                          BEGIN SELECT RAISE(ABORT, 'start interrupted'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "start interrupted"):
            self.app.state.pilot.start(**self.request)
        self.assertEqual(self.counts(), (0, 0, 0))
        with self.store.connect() as db:
            db.execute("DROP TRIGGER abort_start")
        self.app.state.pilot.start(**self.request)
        self.assertEqual(self.counts(), (1, 1, 1))
