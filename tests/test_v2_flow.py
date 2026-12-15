"""Exercise synthetic episode transitions and immutable local help snapshots."""

import unittest
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from proof_learning.agents import Team
from proof_learning.controller import Controller
from proof_learning.v2_catalog import get_revision, transition
from proof_learning.v2_common import V2Error, open_pilot_store
from proof_learning.v2_fixtures import install_fixtures
from proof_learning.v2_flow import FlowService
from proof_learning.v2_receipts import ReceiptService, Submit
from tests.helpers import Clock


def command_body(state, action, **fields):
    body = {"protocol_version": 2, "version": state["version"],
            "request_id": uuid4().hex, "action": action}
    if action in ("close_initial", "assign_immediate", "close_episode", "new_session"):
        for key in ("episode_id", "sequence_revision_id", "study_session_id"):
            body[key] = state[key]
    return body | fields


class PilotHarness:
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = open_pilot_store(str(Path(directory.name) / "synthetic.db"))
        self.clock = Clock()
        install_fixtures(self.store)
        self.reopen()
        self.state = self.flow.start("common-divisors-linear-combinations")
        self.sid = self.state["id"]

    def reopen(self, **options):
        controller = Controller(self.store, Team(), self.clock)
        self.flow = FlowService(controller, **options)
        self.receipts = ReceiptService(controller, self.flow)

    def body(self, action, **kwargs):
        return command_body(self.state, action, **kwargs)

    def command(self, action, **kwargs):
        self.state = self.flow.execute(self.sid, self.body(action, **kwargs))

    def target(self):
        return {key: self.state["active"][key] for key in ("task_id", "revision_id")}

    def queue(self, answer="  Synthetic proof.  "):
        result = self.receipts.execute(self.sid, Submit(**self.body("submit", **self.target(), answer=answer)))
        self.state = result["state"]
        return self.state["active"]["attempts"][-1]

    def submit(self):
        self.queue()
        self.receipts.run_next()
        self.state = self.flow.get(self.sid)
        return self.state["active"]["attempts"][-1]


class PilotFlowTests(PilotHarness, unittest.TestCase):
    def test_replayed_help_has_one_release_and_stale_submission_records_nothing(self):
        stale = Submit(**self.body("submit", **self.target(), answer="A saved draft."))
        body = self.body("hint", **self.target())
        self.state = self.flow.execute(self.sid, body)
        self.assertEqual(self.state, self.flow.execute(self.sid, body))
        self.assertEqual(len(self.state["active"]["help_events"]), 1)
        with self.assertRaises(V2Error) as conflict:
            self.receipts.execute(self.sid, stale)
        self.assertEqual(conflict.exception.code, "version_conflict")
        self.assertEqual(self.flow.get(self.sid)["active"]["attempts"], [])

    def test_completed_participation_with_offline_verdict_and_late_submission(self):
        self.submit()
        self.command("close_initial")
        self.command("assign_immediate")
        self.submit()
        self.command("close_episode", immediate_outcome="completed")
        self.assertEqual(self.state["timing"]["immediate_proof_validity"], "not_reviewed")
        self.clock.advance(9)
        self.command("assign_delayed")
        self.command("hint", **self.target())
        self.submit()
        first = self.state["active"]["attempts"][0]["help_snapshot"]
        self.assertEqual(first["retention_interpretation"], "intervening_assistance")
        self.assertEqual(first["timing_policy_revision"], self.state["timing_policy_revision"])
        self.clock.now += timedelta(seconds=1)
        self.submit()
        late = self.state["active"]["attempts"][-1]["help_snapshot"]
        self.assertEqual(late["actual_delay_seconds"], 9 * 86400 + 1)
        self.assertIn("out_of_window", late["measurement_eligibility"])
        self.assertEqual(first, self.state["active"]["attempts"][0]["help_snapshot"])

    def test_withdrawn_initial_allows_replacement_without_submitting(self):
        target = self.target()
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            rev = get_revision(db, target["revision_id"])
            transition(db, rev["revision_id"], action="withdrawn", expected_version=rev["approval_version"],
                       content_hash=rev["content_hash"], actor="synthetic-maintainer",
                       request_id=uuid4().hex, reason="Synthetic withdrawal.")
        self.state = self.flow.get(self.sid)
        self.assertIn("extra_practice", self.state["allowed_actions"])
        self.command("extra_practice")
        self.assertEqual(self.state["archive"][0]["revision_id"], target["revision_id"])
        self.assertEqual(self.state["archive"][0]["measurement_exclusions"], ["invalidated_item"])
        self.assertEqual(self.state["active"]["slot"], "supplemental")
        with self.assertRaises(V2Error) as refused:
            self.command("hint", **target)
        self.assertEqual(refused.exception.code, "revision_withdrawn")

    def test_assigned_novelty_is_not_reset_by_a_new_session(self):
        with self.assertRaises(V2Error) as exhausted:
            self.flow.start(self.state["sequence_id"])
        self.assertEqual(exhausted.exception.code, "no_eligible_practice")
        self.assertEqual(self.flow.get(self.sid), self.state)
