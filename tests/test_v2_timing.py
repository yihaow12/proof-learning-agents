"""Exercise rc2 timing with committed synthetic records, receipts and offline reviews."""

import unittest
from datetime import datetime, timedelta, timezone

from proof_learning.agents import Team
from proof_learning.controller import Controller
from proof_learning.models import DomainError
from proof_learning.store import Store, encode
from proof_learning.v2_common import V2Error
from proof_learning.v2_fixtures import bundle
from tests.helpers import FakeProvider, Harness
from tests.test_v2_flow import PilotHarness


PHASE_CLOSE = datetime(2026, 1, 1, 23, 55, tzinfo=timezone.utc)
EPISODE_CLOSE = datetime(2026, 1, 2, 0, 15, tzinfo=timezone.utc)
POLICY = "pilot-two-anchors-v2"


class TimingTests(PilotHarness, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.clock.now = PHASE_CLOSE
        self.initial = self.target()

    def finish_initial(self):
        self.submit()
        self.command("close_initial")

    def start_immediate(self):
        self.finish_initial()
        self.clock.now += timedelta(minutes=5)
        self.command("assign_immediate")

    def finish_episode(self):
        self.start_immediate()
        self.submit()
        self.clock.now = EPISODE_CLOSE
        self.command("close_episode", immediate_outcome="completed")

    def events(self, action):
        return [e for e in self.flow.export(self.sid)["events"] if e["action"] == action]

    def test_t01_midnight_receipt_pins_the_first_clock_and_session(self):
        self.assertEqual(self.state["contract_version"], "0.2.0-rc2")
        self.assertEqual(self.state["timing_policy_revision"], POLICY)
        study = self.state["study_session_id"]
        self.assertNotEqual(study, self.sid)
        with self.assertRaises(V2Error):
            self.command("assign_immediate")
        self.start_immediate()
        snap = self.queue()["help_snapshot"]
        phase, = self.events("initial_phase_closed")
        self.assertEqual(snap["episode_id"], self.state["episode_id"])
        self.assertEqual(phase["study_session_id"], study)
        self.assertEqual(snap["study_session_id"], study)
        self.assertEqual(snap["timing_policy_revision"], POLICY)
        self.assertEqual(snap["immediate_anchor_event_id"], phase["event_id"])
        self.assertEqual(snap["immediate_anchor_at"], PHASE_CLOSE.isoformat())
        self.assertEqual(snap["submitted_at"], "2026-01-02T00:00:00+00:00")
        self.assertTrue(snap["immediate_same_session_time_gate"])
        self.assertEqual(snap["immediate_elapsed_seconds"], 300)
        self.assertEqual(snap["related_assistance"], "unknown")
        self.assertIsNone(snap["actual_delay_seconds"])
        self.assertIsNone(snap["delayed_anchor_event_id"])
        self.clock.now += timedelta(minutes=5)
        self.receipts.run_next()
        self.state = self.flow.get(self.sid)
        self.clock.now = EPISODE_CLOSE
        self.command("close_episode", immediate_outcome="completed")
        self.assertEqual(self.state["archive"][-1]["attempts"][0]["help_snapshot"], snap)
        self.assertFalse(self.state["timing"]["immediate_same_session_time_gate"])
        self.assertEqual(self.state["timing"]["delayed_anchor_at"], EPISODE_CLOSE.isoformat())

    def test_t01_new_logical_session_blocks_immediate_even_at_the_same_instant(self):
        self.submit()
        close = self.body("close_initial")
        original = self.flow.execute(self.sid, close)
        self.state = original
        switch = self.body("new_session")
        self.state = self.flow.execute(self.sid, switch)
        self.assertNotEqual(self.state["study_session_id"], original["study_session_id"])
        self.assertEqual(self.state["episode_id"], original["episode_id"])
        self.reopen()
        self.assertEqual(self.flow.execute(self.sid, switch), self.state)
        self.assertEqual(self.flow.execute(self.sid, close), original)
        current = self.flow.get(self.sid)
        self.assertFalse(current["timing"]["immediate_same_session_time_gate"])
        self.assertNotIn("assign_immediate", current["allowed_actions"])
        with self.assertRaises(V2Error):
            self.command("assign_immediate")
        self.assertEqual(len(self.events("initial_phase_closed")), 1)
        self.assertNotIn("SYN-LC-IMMEDIATE-r1", encode(self.flow.export(self.sid)))

    def test_t01_session_switch_after_assignment_preserves_answer_without_credit(self):
        self.start_immediate()
        session = self.state["study_session_id"]
        self.command("new_session")
        attempt = self.submit()
        snap = attempt["help_snapshot"]
        self.assertEqual(attempt["original_answer"], "  Synthetic proof.  ")
        self.assertEqual(snap["immediate_anchor_study_session_id"], session)
        self.assertEqual(snap["study_session_id"], self.state["study_session_id"])
        self.assertFalse(snap["immediate_same_session_time_gate"])
        self.assertIsNone(snap["immediate_elapsed_seconds"])
        self.assertIn("out_of_window", snap["measurement_eligibility"])

    def test_t02_early_requests_are_refused_until_exactly_five_days(self):
        self.finish_episode()
        for offset in (430800, 431999, 431999.999999):
            with self.subTest(offset=offset):
                self.clock.now = EPISODE_CLOSE + timedelta(seconds=offset)
                state = self.flow.get(self.sid)
                self.assertEqual(state["timing"]["window"], "before_window")
                self.assertNotIn("assign_delayed", state["allowed_actions"])
                with self.assertRaises(V2Error) as denied:
                    self.command("assign_delayed")
                self.assertEqual(denied.exception.code, "assessment_not_due")
        self.clock.now += timedelta(microseconds=1)
        self.assertIn("assign_delayed", self.flow.get(self.sid)["allowed_actions"])
        self.command("assign_delayed")
        snap = self.submit()["help_snapshot"]
        self.assertEqual(snap["actual_delay_seconds"], 432000)
        self.assertEqual(snap["window"], "in_window")
        self.assertIsNone(snap["immediate_elapsed_seconds"])

    def test_t03_last_instant_is_inclusive_and_the_next_second_is_not(self):
        self.finish_episode()
        self.clock.advance(9)
        self.assertTrue(self.flow.get(self.sid)["timing"]["delayed_eligible"])
        self.clock.now += timedelta(seconds=1)
        timing = self.flow.get(self.sid)["timing"]
        self.assertFalse(timing["delayed_eligible"])
        self.assertEqual(timing["window"], "after_window")
        with self.assertRaises(V2Error) as denied:
            self.command("assign_delayed")
        self.assertEqual(denied.exception.code, "assessment_window_elapsed")

    def test_t04_repair_session_switch_and_restart_cannot_replace_closure(self):
        self.start_immediate()
        self.submit()
        self.submit()
        self.command("new_session")
        self.clock.advance(11)
        self.reopen()
        state = self.flow.get(self.sid)
        timing = state["timing"]
        self.assertEqual(timing["window"], "missing_anchor")
        self.assertFalse(timing["delayed_eligible"])
        for key in ("delayed_anchor_at", "delayed_anchor_event_id", "opens_at", "target_at",
                    "closes_at", "actual_delay_seconds"):
            self.assertIsNone(timing[key], key)
        self.assertNotIn("assign_delayed", state["allowed_actions"])
        with self.assertRaises(V2Error) as denied:
            self.command("assign_delayed")
        self.assertEqual(denied.exception.code, "assessment_not_due")
        self.assertEqual(denied.exception.details["reason"], "missing_anchor")
        self.assertEqual(self.events("episode_closed"), [])
        reserved = bundle("LC", "DELAYED")
        exposed = encode([self.flow.export(self.sid), denied.exception.details, denied.exception.message])
        self.assertNotIn(reserved["revision_id"], exposed)
        self.assertNotIn(reserved["public_content"]["prompt"], exposed)

    def check_closure(self, outcome):
        self.assertIsNone(self.state["timing"]["delayed_anchor_at"])
        self.clock.now = EPISODE_CLOSE
        close = self.body("close_episode", immediate_outcome=outcome)
        self.state = self.flow.execute(self.sid, close)
        self.clock.advance(1)
        self.reopen()
        self.assertEqual(self.flow.execute(self.sid, close), self.state)
        with self.assertRaises(V2Error) as changed:
            self.flow.execute(self.sid, {**close, "immediate_outcome": "completed"})
        self.assertEqual(changed.exception.code, "idempotency_conflict")
        with self.assertRaises(V2Error):
            self.command("close_episode", immediate_outcome="completed")
        self.assertEqual(self.flow.get(self.sid)["timing"], self.state["timing"])
        event, = self.events("episode_closed")
        self.assertEqual(event["event_id"], self.state["timing"]["delayed_anchor_event_id"])
        self.assertEqual(event["at"], EPISODE_CLOSE.isoformat())
        self.assertEqual(event["closing_actor"], "learner")
        self.assertEqual(event["immediate_outcome"], outcome)
        self.assertIsNone(self.state["timing"]["immediate_proof_validity"])
        self.assertIn(self.state["timing"]["immediate_anchor_event_id"], event["referenced_event_ids"])
        return event

    def test_t05_skip_without_opening_immediate_is_an_explicit_opt_out(self):
        self.finish_initial()
        with self.assertRaises(V2Error):
            self.command("close_episode", immediate_outcome="completed")
        event = self.check_closure("skipped")
        self.assertIsNone(event.get("immediate_attempt_id"))
        self.assertNotIn("SYN-LC-IMMEDIATE-r1", encode(self.flow.export(self.sid)))

    def test_t05_stopping_before_submission_preserves_the_hint_without_a_proof(self):
        self.start_immediate()
        self.command("hint", **self.target())
        event = self.check_closure("incomplete")
        self.assertIn(self.events("help_released")[0]["event_id"], event["referenced_event_ids"])
        self.assertEqual(self.state["archive"][-1]["attempts"], [])

    def test_t05_pending_review_requires_explicit_stop_and_cannot_move_closure(self):
        self.start_immediate()
        pending = self.queue()
        with self.assertRaises(V2Error):
            self.command("close_episode", immediate_outcome="completed")
        event = self.check_closure("incomplete")
        self.assertEqual(event["immediate_attempt_id"], pending["attempt_id"])
        self.assertEqual(event["immediate_review_status"], "queued")
        self.assertTrue(self.receipts.run_next())
        self.assertEqual(self.events("episode_closed"), [event])
        self.assertEqual(self.flow.get(self.sid)["timing"]["immediate_outcome"], "incomplete")

    def test_t05_completion_references_both_saved_attempts_and_their_reviews(self):
        self.start_immediate()
        self.submit()
        self.command("hint", **self.target())
        last = self.submit()
        self.command("close_episode", immediate_outcome="completed")
        close, = self.events("episode_closed")
        self.assertEqual(close["immediate_attempt_id"], last["attempt_id"])
        self.assertEqual(close["immediate_review_status"], "completed")
        immediate = self.state["archive"][-1]
        references = [e["event_id"] for e in self.flow.export(self.sid)["events"]
                      if e.get("task_id") == immediate["task_id"]
                      and e["action"] in ("submission_received", "review_completed", "help_released")]
        self.assertEqual(len(references), 5)
        self.assertTrue(set(references).issubset(close["immediate_evidence_event_ids"]))

    def test_t03_t06_target_receipt_freezes_only_committed_help_through_its_cutoff(self):
        self.command("hint", **self.initial)
        self.finish_episode()
        self.clock.advance(7)
        self.command("assign_delayed")
        self.command("hint", **self.initial)
        attempt = self.queue()
        snap = attempt["help_snapshot"]
        self.command("hint", **self.initial)
        early, before, after = self.events("help_released")
        self.assertEqual(snap["help_event_ids"], [early["event_id"], before["event_id"]])
        self.assertEqual(before["at"], after["at"])
        self.assertEqual(snap["submitted_at"], snap["target_at"])
        self.assertEqual(snap["actual_delay_seconds"], 604800)
        self.assertEqual(snap["delayed_anchor_event_id"], self.events("episode_closed")[0]["event_id"])
        self.assertEqual(snap["evidence_as_of_event_id"], self.events("submission_received")[-1]["event_id"])
        self.assertLess(before["event_id"], snap["evidence_as_of_event_id"])
        self.assertGreater(after["event_id"], snap["evidence_as_of_event_id"])
        self.assertEqual(snap["related_help_event_ids"], [before["event_id"]])
        self.assertEqual(snap["related_assistance"], "yes")
        self.assertEqual(snap["last_related_help_event_id"], before["event_id"])
        self.assertEqual(snap["seconds_since_last_related_help"], 0)
        self.assertEqual(snap["retention_interpretation"], "intervening_assistance")
        self.receipts.run_next()
        self.assertEqual(self.flow.get(self.sid)["active"]["attempts"][0]["help_snapshot"], snap)

    def check_preclosure_help(self, coverage, expected):
        self.command("hint", **self.initial)
        help_event, = self.events("help_released")
        self.finish_episode()
        self.reopen(history_coverage=coverage)
        self.clock.advance(7)
        self.command("assign_delayed")
        snap = self.submit()["help_snapshot"]
        self.assertEqual(snap["history_coverage"], coverage)
        self.assertEqual(snap["last_related_help_event_id"], help_event["event_id"])
        self.assertEqual(snap["last_related_help_at"], PHASE_CLOSE.isoformat())
        self.assertEqual(snap["seconds_since_last_related_help"], 606000)
        self.assertEqual(snap["related_help_event_ids"], [])
        self.assertEqual(snap["related_assistance"], expected)
        if coverage == "complete_app_interval":
            self.assertEqual(snap["retention_interpretation"], "scheduled_delayed_attempt")
            self.assertEqual(snap["measurement_eligibility"], ["eligible"])
        else:
            self.assertEqual(snap["retention_interpretation"], "unknown_history")
            self.assertIn("unknown_history", snap["measurement_eligibility"])

    def test_t07_earlier_help_is_known_without_intervening_assistance(self):
        self.check_preclosure_help("complete_app_interval", "no")

    def test_t07_partial_coverage_preserves_known_help_and_unknown_interval(self):
        self.check_preclosure_help("partial", "unknown")

    def check_late_receipt(self, overrun):
        self.finish_episode()
        self.clock.advance(9)
        self.command("assign_delayed")
        self.clock.now += overrun
        answer = "  Original synthetic answer.  "
        snap = self.queue(answer)["help_snapshot"]
        self.assertEqual(snap["actual_delay_seconds"], 777600 + overrun.total_seconds())
        self.assertEqual(snap["window"], "after_window")
        self.assertIn("out_of_window", snap["measurement_eligibility"])
        self.clock.advance(1)
        self.assertTrue(self.receipts.run_next())
        final = self.flow.export(self.sid)["state"]["active"]["attempts"][0]
        self.assertEqual(final["original_answer"], answer)
        self.assertEqual(final["reviews"][0]["reviewed_at"], self.clock.now.isoformat())
        self.assertEqual(final["help_snapshot"], snap)

    def test_t08_later_review_preserves_late_original_and_exact_delay(self):
        self.check_late_receipt(timedelta(seconds=1))

    def test_t08_one_microsecond_late_cannot_round_into_window(self):
        self.check_late_receipt(timedelta(microseconds=1))

    def test_t09_v1_persisted_queue_keeps_next_session_and_day_seven_rules(self):
        legacy = Harness(FakeProvider())
        self.addCleanup(legacy.close)
        legacy.run("solution")
        legacy.controller = Controller(Store(legacy.path), Team(FakeProvider()), legacy.clock)
        legacy.run("new_session")
        legacy.run("review")
        self.assertEqual(legacy.state["active"]["review_kind"], "next_session")
        legacy.run("submit", answer="Synthetic next-session proof.")
        legacy.clock.advance(5)
        legacy.run("new_session")
        with self.assertRaises(DomainError):
            legacy.run("review")
        legacy.clock.advance(2)
        legacy.run("review")
        self.assertEqual(legacy.state["active"]["review_kind"], "delayed")
        legacy.run("submit", answer="Synthetic delayed proof.")
        self.assertEqual(legacy.state["dimensions"]["delayed_recall"]["independent"], 1)
        self.assertNotIn(POLICY, encode(legacy.state))
        self.assertNotIn("episode_closed", encode(legacy.state))
        self.assertEqual(self.flow.get(self.sid), self.state)

    def test_t09_single_anchor_record_stays_historical_after_reopening(self):
        close = {"protocol_version": 2, "version": 0, "action": "close_initial",
                 "request_id": "synthetic-rc1-close"}
        historical = {
            "id": "synthetic-rc1", "version": 1, "protocol_version": 2, "schema_version": 2,
            "contract_version": "0.2.0-rc1", "evidence_kind": "synthetic",
            "sequence_id": self.state["sequence_id"], "sequence_revision_id": "SYN-LC-sequence-r1",
            "timing_policy_revision": "synthetic-single-anchor-rc1", "stage": "initial_closed",
            "created_at": PHASE_CLOSE.isoformat(), "anchor_at": PHASE_CLOSE.isoformat(),
            "archive": [], "active": None,
        }
        with self.store.connect() as db:
            historical["anchor_event_id"] = db.execute(
                "INSERT INTO events(session_id,version,action,payload,created_at) VALUES(?,?,?,?,?)",
                (historical["id"], 1, "initial_phase_closed", "{}", historical["anchor_at"])
            ).lastrowid
            db.execute("INSERT INTO sessions VALUES(?,?,?)", (historical["id"], 1, encode(historical)))
            db.execute("INSERT INTO commands VALUES(?,?,?,?)", (
                historical["id"], close["request_id"], self.store.fingerprint(close), encode(historical)))
        self.clock.advance(7)
        self.reopen()
        self.assertEqual(self.flow.execute(historical["id"], close), historical)
        public = self.flow.get(historical["id"])
        self.assertEqual(public["timing_policy_revision"], historical["timing_policy_revision"])
        self.assertEqual(public["allowed_actions"], [])
        for key in ("anchor_event_id", "anchor_at"):
            self.assertEqual(public["timing"][key], historical[key])
        self.assertIsNone(public["timing"].get("delayed_anchor_at"))
        with self.assertRaises(V2Error) as failure:
            self.flow.execute(historical["id"], self.body("assign_delayed", version=1))
        self.assertEqual(failure.exception.code, "historical_record")
        exported = self.flow.export(historical["id"])
        self.assertEqual([e["action"] for e in exported["events"]], ["initial_phase_closed"])
        self.assertNotIn(POLICY, encode(exported))
        self.assertEqual(self.store.get(historical["id"]), historical)

    def test_t10_sessions_and_observed_help_preserve_all_bounds(self):
        self.finish_episode()
        bounds = {key: self.state["timing"][key] for key in (
            "immediate_anchor_event_id", "immediate_anchor_at", "delayed_anchor_event_id",
            "delayed_anchor_at", "opens_at", "target_at", "closes_at")}
        self.assertEqual(bounds["opens_at"], "2026-01-07T00:15:00+00:00")
        self.assertEqual(bounds["target_at"], "2026-01-09T00:15:00+00:00")
        self.assertEqual(bounds["closes_at"], "2026-01-11T00:15:00+00:00")
        self.reopen(history_coverage="partial")
        self.clock.advance(6)
        self.command("new_session")
        self.command("hint", **self.initial)
        self.clock.advance(1)
        self.command("new_session")
        self.command("assign_delayed")
        snap = self.submit()["help_snapshot"]
        self.assertEqual(snap["related_help_event_ids"], [self.events("help_released")[0]["event_id"]])
        self.assertEqual(snap["related_assistance"], "yes")
        self.assertEqual(snap["seconds_since_last_related_help"], 86400)
        self.assertEqual(snap["actual_delay_seconds"], 604800)
        for key, value in bounds.items():
            self.assertEqual(self.state["timing"][key], value)
            self.assertEqual(snap[key], value)

    def test_clock_rollback_cannot_open_immediate_or_create_negative_elapsed_evidence(self):
        self.finish_initial()
        self.clock.now -= timedelta(microseconds=1)
        with self.assertRaises(V2Error):
            self.command("assign_immediate")
        self.clock.now = PHASE_CLOSE
        self.command("assign_immediate")
        self.clock.now -= timedelta(microseconds=1)
        snap = self.queue()["help_snapshot"]
        self.assertIsNone(snap["immediate_elapsed_seconds"])
        self.assertIn("unknown_history", snap["measurement_eligibility"])

    def test_clock_rollback_preserves_observed_help_without_a_negative_interval(self):
        self.finish_episode()
        self.clock.advance(7)
        self.command("assign_delayed")
        self.command("hint", **self.initial)
        help_event, = self.events("help_released")
        self.clock.now -= timedelta(microseconds=1)
        snap = self.queue()["help_snapshot"]
        self.assertEqual(snap["related_help_event_ids"], [help_event["event_id"]])
        self.assertEqual(snap["last_related_help_at"], help_event["at"])
        self.assertEqual(snap["related_assistance"], "yes")
        self.assertIsNone(snap["seconds_since_last_related_help"])
        self.assertIn("unknown_history", snap["measurement_eligibility"])
