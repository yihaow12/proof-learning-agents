"""Local HTTP integration with disposable SQLite databases and synthetic judgments."""

import json
import sqlite3
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from fastapi.testclient import TestClient

from proof_learning.agents import Team
from proof_learning.app import create_app
from proof_learning.controller import Controller
from proof_learning.store import Store
from proof_learning.v2_catalog import get_revision, transition
from tests.helpers import Clock
from tests.test_v2_flow import command_body

SEQUENCES = {
    "LC": "common-divisors-linear-combinations",
    "CD": "coprimality-divisibility",
}
GAP = "  A synthetic claim is missing a reason.\n  "
REPAIR = "  A synthetic repair supplies the missing reason.\n  "


class FixtureGrader:
    """Canned gap/valid outputs exercise plumbing only."""

    model = "synthetic-test"
    is_synthetic = True

    def __init__(self, at_call=None):
        self.calls = []
        self.at_call = at_call

    def complete(self, role, instruction, payload, schema):
        if role != "proof_reviewer_v2":
            raise AssertionError(f"Unexpected model call: {role}")
        self.calls.append(payload)
        if self.at_call:
            self.at_call()
        valid = payload["student_proof"] != GAP
        criteria = payload["rubric"]["criteria"]
        criterion_id = criteria[0]["criterion_id"]
        return schema(
            proof_validity="valid" if valid else "gap",
            method_choice_observation="supported" if valid else "not_demonstrated",
            observations=[{
                "criterion_id": criterion_id,
                "quoted_answer_span": payload["student_proof"].strip(),
            }],
            diagnostic="Synthetic review recorded.",
        ), {"model": self.model}


def make_app(directory, clock, grader):
    directory = Path(directory)
    controller = Controller(Store(str(directory / "legacy.db")), Team(grader), clock)
    return create_app(controller, pilot_db=str(directory / "synthetic.db"), pilot_worker=False)


class Journey:
    """Send the same requests as a local student, with a separately driven worker."""

    def __init__(self, case, app, group):
        self.case = case
        self.app = app
        self.client = TestClient(app)
        case.addCleanup(self.client.close)
        response = self.client.post("/api/v2/sessions", json={"sequence_id": SEQUENCES[group]})
        case.assertEqual(response.status_code, 201, response.text)
        self.state = response.json()
        self.url = "/api/v2/sessions/" + self.state["id"]

    def refresh(self):
        response = self.client.get(self.url)
        self.case.assertEqual(response.status_code, 200, response.text)
        self.state = response.json()
        return self.state

    def body(self, action, **fields):
        return command_body(self.state, action, **fields)

    def target(self):
        return {key: self.state["active"][key] for key in ("task_id", "revision_id")}

    def send(self, action, **fields):
        return self.client.post(self.url + "/commands", json=self.body(action, **fields))

    def act(self, action, **fields):
        response = self.send(action, **fields)
        self.case.assertEqual(response.status_code, 200, response.text)
        self.state = response.json()
        return self.state

    def submit(self, answer, expected_validity):
        response = self.send("submit", answer=answer, **self.target())
        self.case.assertEqual(response.status_code, 202, response.text)
        receipt = response.json()
        self.case.assertEqual(receipt["review_status"], "queued")
        self.case.assertNotIn("submit", receipt["state"]["allowed_actions"])
        self.case.assertEqual(self.refresh()["active"]["attempts"][-1]["original_answer"], answer)
        self.app.state.receipts.run_next()
        status = self.client.get(receipt["status_url"]).json()
        self.case.assertEqual(status["review_status"], "completed", str(status))
        self.case.assertEqual(status["latest_committed_result"]["proof_validity"], expected_validity)
        self.refresh()
        return self.state["active"]["attempts"][-1]


class PilotIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.clock = Clock()
        self.grader = FixtureGrader()
        self.app = make_app(self.tmp.name, self.clock, self.grader)

    def test_rc2_config_closure_targets_and_missing_anchor_response(self):
        pilot = Journey(self, self.app, "LC")
        config = pilot.client.get("/api/v2/config").json()
        for key, value in (("contract_version", "0.2.0-rc2"), ("timing_policy_revision", "pilot-two-anchors-v2"),
                           ("bank_version", "preflight-fixtures-0.2"), ("evidence_kind", "synthetic")):
            self.assertEqual(config[key], value)
            self.assertEqual(pilot.state[key], value)
        pilot.submit(REPAIR, "valid")
        for key in ("episode_id", "sequence_revision_id", "study_session_id"):
            response = pilot.send("close_initial", **{key: "wrong-target"})
            self.assertEqual(response.status_code, 409)
            self.assertEqual(response.json()["error"]["code"], "target_mismatch")
        # The rc2 contract also allows the sequence_revision spelling on close requests.
        pins = {"episode_id": pilot.state["episode_id"], "sequence_revision": pilot.state["sequence_revision_id"]}
        pilot.act("close_initial_phase", **pins)
        immediate = pilot.act("assign_immediate")["active"]
        pilot.submit(GAP, "gap")
        missing = pilot.send("assign_delayed")
        self.assertEqual(missing.status_code, 409)
        self.assertEqual(missing.json()["error"]["code"], "assessment_not_due")
        self.assertEqual(missing.json()["error"]["reason"], "missing_anchor")
        for key in ("delayed_anchor_at", "opens_at", "target_at", "closes_at"):
            self.assertIsNone(missing.json()[key])
        events = pilot.client.get(pilot.url + "/export").json()["events"]
        evidence = [e["event_id"] for e in events if e.get("task_id") == immediate["task_id"]
                    and e["action"] in ("submission_received", "review_completed")]
        self.assertEqual(len(evidence), 2)
        close = pilot.body("close_episode", immediate_outcome="completed", **pins)
        del close["sequence_revision_id"], close["study_session_id"]
        url = pilot.url + "/commands"
        self.assertEqual(pilot.client.post(url, json={**close, "immediate_evidence_event_ids": []}).status_code, 409)
        response = pilot.client.post(url, json={**close, "immediate_evidence_event_ids": evidence})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["timing"]["immediate_proof_validity"], "gap")

    def test_two_complete_sequences_preserve_first_answer_and_both_clocks(self):
        for group in SEQUENCES:
            with self.subTest(group=group):
                pilot = Journey(self, self.app, group)
                first_display = pilot.state["active"]["display_snapshot"]
                first = pilot.submit(GAP, "gap")
                self.assertEqual(first["help_snapshot"]["same_task_help"], "no")
                for _ in range(3):
                    pilot.act("hint", **pilot.target())
                repaired = pilot.submit(REPAIR, "valid")
                self.assertNotEqual(first["attempt_id"], repaired["attempt_id"])
                self.assertEqual(repaired["help_snapshot"]["substantive_answer_exposed"], "yes")
                self.assertEqual(pilot.state["active"]["attempts"][0], first)
                given = []
                for _ in range(2):
                    extra = pilot.act("extra_practice")["active"]
                    given.append(extra["revision_id"])
                    pilot.submit(REPAIR, "valid")
                self.assertEqual(set(given), {f"SYN-{group}-EXTRA-{letter}-r1" for letter in "AB"})
                denied = pilot.send("extra_practice")
                self.assertEqual(denied.status_code, 409, denied.text)
                self.assertEqual(denied.json()["error"]["code"], "no_eligible_practice")
                for view in (denied.text, pilot.client.get(pilot.url + "/export").text):
                    for hidden in ("IMMEDIATE-r1", "DELAYED-r1", "WITHDRAWN-r1", "REJECTED-r1", "DRAFT-r1"):
                        self.assertNotIn(hidden, view)
                self.assertEqual(pilot.send("assign_immediate").status_code, 409)
                pilot.act("close_initial")
                immediate = pilot.act("assign_immediate")["active"]
                self.assertEqual(immediate["revision_id"], f"SYN-{group}-IMMEDIATE-r1")
                pilot.submit(REPAIR, "valid")
                self.clock.advance(2)
                self.assertEqual(pilot.send("assign_delayed").status_code, 409)
                pilot.act("close_episode", immediate_outcome="completed")
                self.clock.advance(5)
                self.clock.now -= timedelta(seconds=1)
                self.assertEqual(pilot.send("assign_delayed").status_code, 409)
                self.clock.advance(2)
                self.clock.now += timedelta(seconds=1)
                delayed = pilot.act("assign_delayed")["active"]
                self.assertEqual(delayed["revision_id"], f"SYN-{group}-DELAYED-r1")
                initial = next(task for task in pilot.state["archive"] if task["revision_id"] == f"SYN-{group}-INITIAL-r1")
                pilot.act("solution", task_id=initial["task_id"], revision_id=initial["revision_id"])
                final = pilot.submit(REPAIR, "valid")
                with closing(sqlite3.connect(Path(self.tmp.name) / "synthetic.db")) as db:
                    manifest = json.loads(db.execute(
                        "SELECT manifest_json FROM sequence_revisions WHERE sequence_id=?", (SEQUENCES[group],)
                    ).fetchone()[0])
                self.assertEqual(final["help_snapshot"]["timing_policy_revision"], manifest["timing_policy_revision"])
                self.assertEqual(final["help_snapshot"]["actual_delay_seconds"], 7 * 86400)
                self.assertEqual(final["help_snapshot"]["seconds_since_last_related_help"], 0)
                self.assertEqual(final["help_snapshot"]["retention_interpretation"], "intervening_assistance")
                self.assertEqual(final["help_snapshot"]["same_task_help"], "no")
                self.assertIn("assisted", final["reviews"][-1]["measurement_eligibility"])
                archived = next(t for t in pilot.state["archive"]
                                if t["revision_id"] == f"SYN-{group}-INITIAL-r1")
                self.assertEqual(archived["display_snapshot"], first_display)
                self.assertEqual(archived["attempts"][0], first)
                export = pilot.client.get(pilot.url + "/export")
                self.assertEqual(export.status_code, 200)
                self.assertIn("attachment", export.headers["Content-Disposition"])
                self.assertNotIn("claim_token", export.text)
                self.assertNotIn("input_snapshot_json", export.text)
        self.assertEqual(len(self.grader.calls), 12)
        for payload in self.grader.calls:
            self.assertNotIn("reference_proof", json.dumps(payload))

    def test_parallel_http_clients_replay_exact_body_only(self):
        pilot = Journey(self, self.app, "LC")
        body = pilot.body("submit", answer=GAP, **pilot.target())
        barrier = threading.Barrier(2)

        def send():
            with TestClient(self.app) as client:
                barrier.wait(timeout=10)
                return client.post(pilot.url + "/commands", json=body)

        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = [f.result(timeout=15) for f in (pool.submit(send), pool.submit(send))]
        for response in responses:
            self.assertEqual(response.status_code, 202, response.text)
        self.assertEqual(responses[0].json()["receipt"], responses[1].json()["receipt"])
        for conflicting in ({**body, "answer": REPAIR}, {**body, "request_id": uuid4().hex}):
            self.assertEqual(pilot.client.post(pilot.url + "/commands", json=conflicting).status_code, 409)
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(lambda _: self.app.state.receipts.run_next(), range(2)))
        attempts = pilot.refresh()["active"]["attempts"]
        self.assertEqual(len(attempts), 1)
        self.assertEqual(len(attempts[0]["reviews"]), 1)
        self.assertEqual(len(self.grader.calls), 1)

    def test_timing_boundaries(self):
        for seconds, allowed in ((5 * 86400, True), (9 * 86400, True), (9 * 86400 + 1, False)):
            with self.subTest(seconds=seconds), TemporaryDirectory() as directory:
                app = make_app(directory, self.clock, self.grader)
                pilot = Journey(self, app, "LC")
                pilot.submit(REPAIR, "valid")
                pilot.act("close_initial")
                pilot.act("assign_immediate")
                pilot.act("close_episode", immediate_outcome="skipped")
                self.clock.now += timedelta(seconds=seconds)
                response = pilot.send("assign_delayed")
                self.assertEqual(response.status_code, 200 if allowed else 409, response.text)
                if seconds == 9 * 86400:
                    pilot.refresh()
                    self.clock.now += timedelta(seconds=1)
                    late = pilot.submit(REPAIR, "valid")
                    self.assertIn("out_of_window", late["reviews"][0]["measurement_eligibility"])
                    self.assertEqual(late["help_snapshot"]["retention_interpretation"], "out_of_window")

    def test_quarantine_and_unreleased_help_in_all_student_projections(self):
        # Read the fixture bank as the test oracle. The client has no catalog route.
        with closing(sqlite3.connect(Path(self.tmp.name) / "synthetic.db")) as db, db:
            db.row_factory = sqlite3.Row
            revisions = [get_revision(db, row[0]) for row in db.execute(
                "SELECT revision_id FROM item_revisions"
            )]
        pilot = Journey(self, self.app, "CD")
        pending = pilot.send("submit", **pilot.target(), answer=GAP)
        self.assertEqual(pending.status_code, 202, pending.text)
        paths = [pilot.url, pilot.url + "/export", pending.json()["status_url"]]
        before = [pending.text] + [pilot.client.get(path).text for path in paths]
        self.app.state.receipts.run_next()
        after = [pilot.client.get(path).text for path in paths]
        selected = pilot.refresh()["active"]["revision_id"]
        compared = []
        for rev in revisions:
            if rev["intended_use"].startswith("reserved") or rev["approval_state"] != "approved":
                compared.extend([rev["revision_id"], rev["public_content"]["prompt"]])
            if rev["revision_id"] == selected or rev["intended_use"].startswith("reserved"):
                compared.append(rev["private_content"]["reference_proof"])
                compared.extend(h["text"] for h in rev["private_content"]["hints"])
        for hidden in compared:
            for view in before + after + [json.dumps(self.grader.calls)]:
                self.assertNotIn(hidden, view)
        for path in (pilot.url.replace("/v2", ""), pilot.url.replace("/v2", "") + "/export"):
            self.assertEqual(pilot.client.get(path).status_code, 404)
        response = pilot.client.get("/api/v2/catalog")
        self.assertEqual(response.status_code, 404)

    def test_queued_withdrawal_preserves_display_and_exact_original(self):
        pilot = Journey(self, self.app, "LC")
        displayed = pilot.state["active"]["display_snapshot"]
        response = pilot.send("submit", **pilot.target(), answer=GAP)
        self.assertEqual(response.status_code, 202, response.text)
        with closing(sqlite3.connect(Path(self.tmp.name) / "synthetic.db")) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN IMMEDIATE")
            rev = get_revision(db, pilot.target()["revision_id"])
            transition(db, rev["revision_id"], action="withdrawn", expected_version=rev["approval_version"],
                       content_hash=rev["content_hash"], actor="synthetic-maintainer",
                       request_id=uuid4().hex, reason="Fixture withdrawal during review")
        self.app.state.receipts.run_next()
        self.assertEqual(self.grader.calls, [])
        self.assertEqual(pilot.client.get(response.json()["status_url"]).json()["review_status"], "blocked_content")
        active = pilot.refresh()["active"]
        self.assertEqual(active["revision_id"], "SYN-LC-INITIAL-r1")
        self.assertEqual(active["display_snapshot"], displayed)
        [attempt] = active["attempts"]
        self.assertEqual(attempt["original_answer"], GAP)
        self.assertEqual(attempt["reviews"], [])
        export = pilot.client.get(pilot.url + "/export")
        self.assertEqual(export.json()["state"]["active"]["display_snapshot"], displayed)
        self.assertNotIn("SYN-LC-INITIAL-r2", export.text)

    def test_prescribed_method_and_same_task_help_at_receipt_time(self):
        for group, expected in (("CD", "not_assessable"), ("LC", "supported_in_observed_scope")):
            with self.subTest(group=group):
                pilot = Journey(self, self.app, group)
                submit = pilot.body("submit", **pilot.target(), answer=REPAIR)
                hint = pilot.body("hint", **pilot.target())
                result = pilot.client.post(pilot.url + "/commands", json=submit)
                self.assertEqual(result.status_code, 202, result.text)
                self.assertEqual(pilot.client.post(pilot.url + "/commands", json=hint).status_code, 409)
                pilot.refresh()
                pilot.act("hint", **pilot.target())
                before = pilot.state["active"]["attempts"][0]
                self.assertEqual(before["help_snapshot"]["same_task_help"], "no")
                self.assertIsNone(before["first_verdict"])
                self.app.state.receipts.run_next()
                first = pilot.refresh()["active"]["attempts"][0]
                self.assertEqual(first["help_snapshot"], before["help_snapshot"])
                self.assertEqual(first["reviews"][0]["proof_validity"], "valid")
                self.assertEqual(first["reviews"][0]["independent_method_choice"], expected)
                next_answer = pilot.body("submit", **pilot.target(), answer=REPAIR)
                pilot.act("hint", **pilot.target())
                self.assertEqual(pilot.client.post(pilot.url + "/commands", json=next_answer).status_code, 409)
                later = pilot.submit(REPAIR, "valid")
                self.assertEqual(later["help_snapshot"]["method_cued"], "yes")
                self.assertEqual(later["reviews"][0]["independent_method_choice"], "not_assessable")
