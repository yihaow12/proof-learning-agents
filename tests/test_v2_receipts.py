"""Synthetic storage/worker checks with exact answers and controlled clocks."""

import json
import sqlite3
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from proof_learning.agents import Team
from proof_learning.controller import Controller
from proof_learning.models import ProviderError
from proof_learning.store import encode
from proof_learning.v2_catalog import CONTRACT_VERSION, TIMING_POLICY_REVISION, create_revision, transition
from proof_learning.v2_common import V2Error, open_pilot_store
from proof_learning.v2_receipts import ReceiptService, RetryReview, Submit

from .helpers import Clock


class FixtureGrader:
    model = "bounded-fixture"
    is_synthetic = True

    def __init__(self):
        self.calls = []
        self.fail = False
        self.quote = None
        self.raise_on_call = None

    def complete(self, role, instruction, payload, schema):
        self.calls.append(payload)
        if self.fail:
            raise ProviderError("Synthetic private transport detail")
        if self.raise_on_call:
            self.raise_on_call()
        span = self.quote if self.quote is not None else payload["student_proof"].strip()
        return schema(proof_validity="valid", method_choice_observation="supported",
                      observations=[dict(criterion_id="proof", quoted_answer_span=span)],
                      diagnostic="Synthetic feedback."), {"model": self.model}


class SyntheticProjection:
    """The HTTP integration tests exercise the production assignment and help projections."""

    @staticmethod
    def public(db, state):
        return {"id": state["id"], "version": state["version"], "active": state["active"]}

    @staticmethod
    def snapshot(db, state, task, now):
        return {"method_cued": "no", "same_task_help": "no", "substantive_answer_exposed": "no",
                "first_novel_attempt": "yes", "history_coverage": "complete_app_interval",
                "measurement_eligibility": ["eligible"]}


class ReceiptTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = open_pilot_store(str(Path(temp.name) / "synthetic.db"))
        self.grader = FixtureGrader()
        self.clock = Clock()
        self.service = ReceiptService(Controller(self.store, Team(self.grader), self.clock), SyntheticProjection())
        with self.store.connect() as db:
            rev = create_revision(db, revision_id="synthetic@1", item_id="synthetic", revision_no=1,
                                  family_id="synthetic", novelty_group_id="synthetic", intended_use="practice",
                                  practice_role="initial", origin={"evidence_kind": "synthetic"},
                                  public_content=dict(title="Synthetic display", prompt="Synthetic statement",
                                                      source="Synthetic", conventions="None."),
                                  private_content={"reference_proof": "HIDDEN", "rubric_revision": "synthetic@1",
                                                   "rubric": {"criteria": [{"criterion_id": "proof", "description": "Check."}],
                                                              "measures_method_choice": True}})
            # The approval workflow is exercised by the catalog tests.
            db.execute("UPDATE item_revisions SET approval_state='approved' WHERE revision_id=?", (rev["revision_id"],))
            state = dict(protocol_version=2, contract_version=CONTRACT_VERSION, timing_policy_revision=TIMING_POLICY_REVISION,
                         episode_id="episode", study_session_id="study", sequence_revision_id="sequence@1",
                         id="sid", version=0, archive=[], scope=[], active=dict(
                task_id="tid", revision_id=rev["revision_id"], content_hash=rev["content_hash"],
                display_snapshot=rev["public_content"], attempts=[]))
            db.execute("INSERT INTO sessions VALUES ('sid',0,?)", (encode(state),))
        self.command = Submit(protocol_version=2, version=0, request_id="request_001", action="submit",
                              task_id="tid", revision_id="synthetic@1", answer="  Exact learner text.\n  ")

    def submit(self):
        return self.service.execute("sid", self.command)

    def retry(self, receipt, action="retry_review"):
        command = RetryReview(protocol_version=2, version=self.store.get("sid")["version"], action=action,
                              task_id="tid", attempt_id=receipt["attempt_id"], job_id=receipt["job_id"],
                              request_id="request_" + str(self.store.get("sid")["version"]))
        return self.service.execute("sid", command)

    def attempts(self):
        return self.store.get("sid")["active"]["attempts"]

    def withdraw(self):
        with self.store.connect() as db:
            transition(db, "synthetic@1", action="withdrawn", expected_version=0, actor="synthetic maintainer",
                       content_hash=self.store.get("sid")["active"]["content_hash"], request_id="withdraw",
                       reason="Synthetic withdrawal.")

    def test_precommit_failure_rolls_back_all_receipt_fields(self):
        with self.store.connect() as db:
            db.execute("""CREATE TRIGGER fail_job BEFORE INSERT ON review_jobs
                          BEGIN SELECT RAISE(ABORT,'synthetic write failure'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.submit()
        self.assertEqual(self.attempts(), [])
        with self.store.connect() as db:
            for table in ("events", "commands", "review_jobs"):
                self.assertEqual(db.execute("SELECT count(*) FROM " + table).fetchone()[0], 0)
            db.execute("DROP TRIGGER fail_job")
        self.assertEqual(self.submit()["receipt"]["accepted_version"], 1)
        self.assertFalse(self.grader.calls)

    def test_recovery_requires_explicit_retry_and_fences_late_claim(self):
        accepted = self.submit()
        first = accepted["receipt"]
        stale = self.service._claim()
        self.clock.now += timedelta(seconds=66)
        self.assertFalse(self.service.run_next())
        self.assertEqual(self.grader.calls, [])
        status = self.service.status("sid", first["job_id"])
        self.assertEqual((status["review_status"], status["execution_outcome"]), ("needs_retry", "unknown"))
        retry = self.retry(first)["receipt"]
        self.assertEqual(retry["attempt_id"], first["attempt_id"])
        self.assertNotEqual(retry["job_id"], first["job_id"])
        self.service.run_next()
        self.service._finish(stale, None, "worker_interrupted")
        [attempt] = self.attempts()
        self.assertEqual(attempt["original_answer"], self.command.answer)
        self.assertEqual(len(attempt["reviews"]), 1)
        self.assertEqual(self.service.receipt("sid", first["request_id"]), accepted)
        self.assertEqual(self.service.status("sid", retry["job_id"])["review_status"], "completed")
        self.assertEqual(self.grader.calls[0]["student_proof"], self.command.answer)
        self.assertNotIn("HIDDEN", json.dumps(self.grader.calls))

    def test_receipt_cutoff_survives_recheck_and_historical_replay(self):
        accepted = self.submit()
        original = accepted["state"]["active"]["attempts"][0]["help_snapshot"]
        self.assertTrue(self.service.run_next())
        self.retry(accepted["receipt"], "recheck")
        self.assertTrue(self.service.run_next())
        with self.store.connect() as db:
            events = db.execute("SELECT * FROM events WHERE session_id='sid' ORDER BY id").fetchall()
            self.assertEqual([row["action"] for row in events],
                             ["submission_received", "review_completed", "review_requested", "review_completed"])
            self.assertEqual(original["evidence_as_of_event_id"], events[0]["id"])
            for row in events:
                refs = json.loads(row["payload"])
                self.assertEqual(refs["episode_id"], "episode")
                self.assertEqual(refs["study_session_id"], "study")
                self.assertEqual(refs["sequence_revision_id"], "sequence@1")
                self.assertEqual(refs["timing_policy_revision"], TIMING_POLICY_REVISION)
            state = self.store.get("sid")
            self.assertEqual(state["active"]["attempts"][0]["help_snapshot"], original)
            state.update(contract_version="0.2.0-rc1", timing_policy_revision="synthetic-single-anchor")
            db.execute("UPDATE sessions SET state=? WHERE id='sid'", (encode(state),))
        self.assertEqual(self.submit(), accepted)
        with self.assertRaises(V2Error) as error:
            self.service.execute("sid", self.command.model_copy(update={
                "request_id": "request_new", "version": state["version"]}))
        self.assertEqual(error.exception.code, "historical_record")
        self.assertEqual(self.store.get("sid"), state)

    def test_invalid_observation_and_provider_errors_do_not_become_verdicts(self):
        receipt = self.submit()["receipt"]
        self.grader.quote = "A sentence absent from the proof."
        self.service.run_next()
        self.assertEqual(self.service.status("sid", receipt["job_id"])["safe_error_code"], "invalid_model_output")
        retry = self.retry(receipt)["receipt"]
        self.grader.fail = True
        self.service.run_next()
        status = self.service.status("sid", retry["job_id"])
        self.assertEqual(status["review_status"], "needs_retry")
        self.assertNotIn("private transport detail", json.dumps(status))
        self.assertIsNone(self.attempts()[0]["first_verdict"])

    def test_withdrawal_during_inference_blocks_result_and_preserves_receipt(self):
        receipt = self.submit()["receipt"]
        self.grader.raise_on_call = self.withdraw
        self.service.run_next()
        status = self.service.status("sid", receipt["job_id"])
        self.assertEqual(status["review_status"], "blocked_content")
        self.assertIsNone(status["latest_committed_result"])
        self.assertEqual(self.attempts()[0]["original_answer"], self.command.answer)

    def test_withdrawn_display_can_save_new_original_without_inference(self):
        self.withdraw()
        saved = self.submit()
        self.assertEqual(saved["review_status"], "blocked_content")
        self.assertFalse(self.service.run_next())
        self.assertFalse(self.grader.calls)
        self.assertIn("invalidated_item", self.attempts()[0]["help_snapshot"]["measurement_eligibility"])

    def test_recheck_retains_previous_verdict_and_adds_no_answer(self):
        first = self.submit()["receipt"]
        self.service.run_next()
        recheck = self.retry(first, "recheck")["receipt"]
        self.assertEqual(self.service.status("sid", recheck["job_id"])["latest_committed_result"]["proof_validity"],
                         "valid")
        self.service.run_next()
        [attempt] = self.attempts()
        self.assertEqual(len(attempt["reviews"]), 2)
        with self.assertRaises(V2Error) as cm:
            self.retry(first, "recheck")
        self.assertEqual(cm.exception.code, "target_superseded")

    def test_two_connections_racing_different_requests_have_one_winner(self):
        barrier = threading.Barrier(2)
        def submit(index):
            command = self.command.model_copy(update={"request_id": f"synthetic_{index}"})
            barrier.wait(timeout=3)
            try:
                return self.service.execute("sid", command)["review_status"]
            except V2Error as error:
                return error.code
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(pool.map(submit, [1, 2]), ["queued", "version_conflict"])
        self.assertEqual(len(self.attempts()), 1)
        self.assertFalse(self.grader.calls)
