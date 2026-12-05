"""Language changes must not change evidence accounting or historical records."""

from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from proof_learning.agents import Team
from proof_learning.app import create_app
from proof_learning.controller import Controller
from proof_learning.models import Command
from proof_learning.store import Store, encode
from tests.helpers import FakeProvider, Harness


class LanguageCompatibilityTests(unittest.TestCase):
    def make(self, provider=None):
        harness = Harness(provider)
        self.addCleanup(harness.close)
        return harness

    def arrive_at_delayed_review(self, harness):
        harness.run("submit", answer="synthetic practice proof")
        harness.run("new_session")
        harness.run("review")
        harness.run("submit", answer="synthetic next-session proof")
        harness.clock.advance(7)
        harness.run("new_session")
        harness.run("review")
        self.assertEqual(harness.state["active"]["review_kind"], "delayed")

    def test_delayed_count_uses_evidence_fields_and_submission_snapshot(self):
        provider = FakeProvider()
        h = self.make(provider)
        original_evidence = h.controller.evidence

        def relabeled_evidence(state):
            # A wording change must neither create nor remove delayed evidence.
            return [{**entry, "label": "A different display label"}
                    for entry in original_evidence(state)]

        with patch.object(h.controller, "evidence", side_effect=relabeled_evidence):
            h.run("submit", answer="synthetic practice proof")
            self.assertEqual(h.state["dimensions"]["delayed_recall"]["independent"], 0)
            h.run("new_session")
            h.run("review")
            self.assertEqual(h.state["active"]["review_kind"], "next_session")
            h.run("submit", answer="synthetic next-session proof")
            self.assertEqual(h.state["dimensions"]["delayed_recall"]["independent"], 0)
            h.clock.advance(7)
            h.run("new_session")
            h.run("review")
            h.run("submit", answer="synthetic delayed proof")
            self.assertEqual(h.state["dimensions"]["delayed_recall"],
                             {"independent": 1, "assisted": 0, "repeated": 0})

            # Later help changes the task, not the earlier answer's snapshot.
            original_attempt = deepcopy(h.state["active"]["attempts"][0])
            h.run("hint")
            h.run("solution")
            self.assertEqual(h.state["active"]["attempts"][0], original_attempt)
            self.assertEqual(h.state["dimensions"]["delayed_recall"]["independent"], 1)

            provider.verdict = "gap"
            h.run("recheck")
            self.assertEqual(h.state["evidence"][-1]["first_verdict"], "pass")
            self.assertEqual(h.state["evidence"][-1]["latest_verdict"], "gap")
            self.assertEqual(h.state["dimensions"]["delayed_recall"]["independent"], 0)

    def test_assisted_and_repeated_delayed_passes_do_not_count_as_recall(self):
        h = self.make(FakeProvider())
        self.arrive_at_delayed_review(h)
        h.run("submit", answer="synthetic delayed proof")
        baseline = h.controller.store.get(h.state["id"])

        # These synthetic legacy variants exercise the public projection without
        # weakening the controller's rule against assigning already seen items.
        for kind in ("hint", "solution", "repeated"):
            with self.subTest(kind=kind):
                state = deepcopy(baseline)
                attempt = state["active"]["attempts"][0]
                attempt.update(independent_eligible=False,
                               hint_level=1 if kind == "hint" else 0,
                               solution_seen=kind == "solution",
                               previously_seen=kind == "repeated")
                result = h.controller.public(state)
                self.assertEqual(result["evidence"][-1]["latest_verdict"], "pass")
                self.assertEqual(result["dimensions"]["delayed_recall"],
                                 {"independent": 0, "assisted": 0, "repeated": 0})

    @staticmethod
    def stored_rows(store):
        with store.connect() as db:
            return {
                "sessions": [tuple(row) for row in db.execute(
                    "SELECT id,version,state FROM sessions ORDER BY id")],
                "commands": [tuple(row) for row in db.execute(
                    "SELECT session_id,request_id,fingerprint,result FROM commands "
                    "ORDER BY session_id,request_id")],
                "events": [tuple(row) for row in db.execute(
                    "SELECT id,session_id,version,action,payload,created_at "
                    "FROM events ORDER BY id")],
            }

    def test_multilingual_legacy_records_and_cached_retry_survive_restart(self):
        h = self.make(FakeProvider("gap"))
        h.run("hint")
        raw_answer = "  \u539f\u59cb\u8bc1\u660e: a | b\n\u6240\u4ee5 b = ak.  "
        command = Command(request_id="legacy-submit-01", version=h.state["version"],
                          action="submit", answer=raw_answer)
        h.state = h.controller.execute(h.state["id"], command)
        session_id = h.state["id"]
        store = h.controller.store
        legacy = store.get(session_id)

        # Synthetic text represents stored historical content, not real learners.
        for message in legacy["active"]["messages"]:
            message["text"] = "\u65e7\u6d88\u606f: " + message["kind"]
        judgment = legacy["active"]["attempts"][0]["reviews"][0]
        judgment.update(summary="\u539f\u59cb\u5ba1\u67e5",
                        first_gap="\u7f3a\u5c11\u4f9d\u636e",
                        valid_steps=["\u5df2\u8bb0\u5f55\u6b65\u9aa4"],
                        methods=["\u76f4\u63a5\u8bc1\u660e"])
        legacy["trace"][0]["action"] = "\u65e7\u8c03\u5ea6\u8bb0\u5f55"
        cached_result = h.controller.public(legacy)
        cached_result["evidence"][0]["label"] = "\u5f85\u4fee\u8865"
        cached_result["active"]["problem"]["title"] = "\u65e7\u9898\u76ee\u6807\u9898"
        with store.connect() as db:
            db.execute("UPDATE sessions SET state=? WHERE id=?", (encode(legacy), session_id))
            db.execute("UPDATE commands SET result=? WHERE session_id=? AND request_id=?",
                       (encode(cached_result), session_id, command.request_id))
        before = self.stored_rows(store)
        original_events = store.events(session_id)
        self.assertEqual(original_events[-1]["payload"]["answer"], raw_answer)
        self.assertEqual(legacy["active"]["attempts"][0]["answer"], raw_answer.strip())
        cached_row = next(row for row in before["commands"] if row[1] == command.request_id)
        self.assertEqual(cached_row[2], Store.fingerprint(command.model_dump()))

        provider = FakeProvider()
        restarted = Controller(Store(h.path), Team(provider), h.clock)
        with TestClient(create_app(restarted)) as client:
            response = client.get(f"/api/sessions/{session_id}")
            self.assertEqual(response.status_code, 200)
            fresh = response.json()
            self.assertEqual(fresh["evidence"][0]["label"], "Needs repair")
            for field in ("messages", "attempts"):
                self.assertEqual(fresh["active"][field], legacy["active"][field])
            self.assertEqual(fresh["trace"], legacy["trace"])
            self.assertEqual(fresh["dimensions"], cached_result["dimensions"])

            exported_response = client.get(f"/api/sessions/{session_id}/export")
            self.assertEqual(exported_response.status_code, 200)
            exported = exported_response.json()
            self.assertEqual(exported["record"], fresh)
            self.assertEqual(exported["events"], original_events)

            retry = client.post(f"/api/sessions/{session_id}/commands", json=command.model_dump())
            self.assertEqual(retry.status_code, 200)
            self.assertEqual(retry.json(), json.loads(cached_row[3]))
            self.assertEqual(retry.json(), cached_result)
            self.assertNotEqual(retry.json()["evidence"][0]["label"], fresh["evidence"][0]["label"])

        self.assertEqual(provider.calls, [])
        # Compare the exact stored JSON strings, fingerprints, and event rows.
        self.assertEqual(self.stored_rows(restarted.store), before)


if __name__ == "__main__":
    unittest.main()
