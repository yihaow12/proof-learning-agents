"""Durable submission receipts and a fenced, single-generation reviewer."""

import json
import sqlite3
import time
from datetime import timedelta, timezone
from queue import Empty, Queue
from threading import Thread
from typing import Annotated, Literal

from pydantic import Field

from .controller import ident
from .models import ProviderError, StrictModel
from .store import encode
from .v2_catalog import get_revision
from .v2_common import V2Error
from .v2_timing import is_rc2, require_rc2

RequestId = Annotated[str, Field(min_length=8, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")]
TargetId = Annotated[str, Field(min_length=1, max_length=160)]


class ReceiptCommand(StrictModel):
    protocol_version: Literal[2]
    request_id: RequestId
    version: int = Field(strict=True, ge=0)
    task_id: TargetId


class Submit(ReceiptCommand):
    action: Literal["submit"]
    revision_id: TargetId
    answer: str = Field(min_length=1, max_length=16000)


class RetryReview(ReceiptCommand):
    action: Literal["retry_review", "recheck"]
    attempt_id: TargetId
    job_id: TargetId


class Observation(StrictModel):
    criterion_id: str = Field(min_length=1, max_length=128)
    quoted_answer_span: str = Field(min_length=1, max_length=1600)


class GraderOutput(StrictModel):
    proof_validity: Literal["valid", "gap", "uncertain"]
    method_choice_observation: Literal["supported", "not_demonstrated", "uncertain"]
    observations: list[Observation] = Field(max_length=6)
    diagnostic: str = Field(max_length=600)


PROMPT_REVISION = "bounded-review@1"
INSTRUCTION = (
    "Review only the submitted proof under the supplied conventions and rubric. Accept sound alternatives. "
    "Judge proof validity separately from demonstrated method choice. Support method observations with exact, "
    "nonempty spans of the submitted proof and supplied criterion IDs. Use uncertain when evidence is insufficient. "
    "Write at most one short diagnostic in English. Do not give a solution, next step, method, or hidden reasoning."
)


def _load(db, session_id):
    row = db.execute("SELECT state FROM sessions WHERE id=?", (session_id,)).fetchone()
    if not row:
        raise V2Error("record_not_found", "Learning record not found.", 404)
    state = json.loads(row["state"])
    if state.get("protocol_version") != 2:
        raise V2Error("protocol_upgrade_required", "This action requires a pilot record.")
    return state


def _event(db, state, action, payload, now, *, receipt_snapshot=None):
    state["version"] += 1
    refs = ("episode_id", "study_session_id", "sequence_revision_id", "timing_policy_revision")
    payload.update({key: state[key] for key in refs if key in state})
    event = db.execute("INSERT INTO events(session_id,version,action,payload,created_at) VALUES (?,?,?,?,?)",
                       (state["id"], state["version"], action, encode(payload), now))
    if receipt_snapshot is not None:
        # The receipt itself is the cutoff. Retries and late reviews cannot advance it.
        receipt_snapshot["evidence_as_of_event_id"] = event.lastrowid
    db.execute("UPDATE sessions SET version=?, state=? WHERE id=?",
               (state["version"], encode(state), state["id"]))


def _lookup_task(state, task_id):
    tasks = state["archive"] + ([state["active"]] if state["active"] else [])
    for task in tasks:
        if task["task_id"] == task_id:
            return task
    raise V2Error("target_mismatch", "The assigned task could not be found in this record.")


def _attempt_by_id(task, attempt_id):
    for attempt in task["attempts"]:
        if attempt["attempt_id"] == attempt_id:
            return attempt
    raise V2Error("target_mismatch", "The submission could not be found on this task.")


def _choice(snapshot, output, rubric):
    if not rubric["measures_method_choice"]:
        return "not_assessable"
    cues = [snapshot.get(name) for name in ("method_cued", "same_task_help", "substantive_answer_exposed")]
    if "yes" in cues or snapshot.get("first_novel_attempt") == "no":
        return "not_assessable"
    if (any(cue != "no" for cue in cues) or snapshot.get("first_novel_attempt") != "yes"
            or snapshot.get("history_coverage") != "complete_app_interval"
            or "invalidated_item" in snapshot.get("measurement_eligibility", [])):
        return "unknown"
    return {"supported": "supported_in_observed_scope", "not_demonstrated": "not_supported",
            "uncertain": "unknown"}[output["method_choice_observation"]]


class ReceiptService:
    def __init__(self, controller, flow):
        self.store = controller.store
        self.clock = controller.clock
        self.reviewer = controller.team.reviewer
        self.flow = flow

    def _config(self):
        provider = self.reviewer.provider
        mode = "synthetic_fixture" if getattr(provider, "is_synthetic", False) else ("live" if provider else "demo")
        return {"prompt_revision": PROMPT_REVISION, "model": getattr(provider, "model", None),
                "mode": mode, "review_timeout_seconds": 45,
                "lease_duration_seconds": 65, "commit_grace_seconds": 10}

    def receipt(self, session_id, request_id):
        with self.store.connect() as db:
            row = db.execute("SELECT result FROM commands WHERE session_id=? AND request_id=?",
                             (session_id, request_id)).fetchone()
            if row:
                result = json.loads(row["result"])
                if result.get("protocol_version") == 2 and "receipt" in result:
                    return result
            raise V2Error("receipt_not_found", "No submission receipt was found.", 404)

    def execute(self, session_id, command: Submit | RetryReview):
        fingerprint = self.store.fingerprint(command.model_dump())
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT fingerprint,result FROM commands WHERE session_id=? AND request_id=?",
                             (session_id, command.request_id)).fetchone()
            if row:
                if row["fingerprint"] != fingerprint:
                    raise V2Error("idempotency_conflict", "This request ID already belongs to a different command.",
                                  request_id=command.request_id, retryable=False, retry_action="retrieve_receipt")
                return json.loads(row["result"])
            state = _load(db, session_id)
            require_rc2(state)
            if state["version"] != command.version:
                raise V2Error("version_conflict", "Refresh the record before explicitly resubmitting your draft.",
                              request_id=command.request_id, current_version=state["version"], retryable=True,
                              retry_action="refresh_and_resubmit_explicitly")
            if db.execute("SELECT 1 FROM review_jobs WHERE session_id=? AND status IN ('queued','running')",
                          (session_id,)).fetchone():
                raise V2Error("review_in_progress", "This record already has a pending review.")
            task = _lookup_task(state, command.task_id)
            revision = get_revision(db, task["revision_id"])
            approved = revision["approval_state"] == "approved" and task["content_hash"] == revision["content_hash"]
            now = self.clock().astimezone(timezone.utc).isoformat()
            if isinstance(command, Submit):
                if task != state["active"] or command.revision_id != task["revision_id"]:
                    raise V2Error("target_mismatch", "The displayed revision no longer matches the active task.")
                if not command.answer.strip():
                    raise V2Error("empty_answer", "Enter your proof before submitting it.", 422)
                help_snapshot = self.flow.snapshot(db, state, task, now)
                if not approved:
                    reasons = help_snapshot["measurement_eligibility"]
                    help_snapshot["measurement_eligibility"] = list(dict.fromkeys(
                        [r for r in reasons if r != "eligible"] + ["invalidated_item"]))
                attempt = {"attempt_id": ident(), "ordinal": len(task["attempts"]) + 1, "submitted_at": now,
                           "request_id": command.request_id, "original_answer": command.answer,
                           "task_id": task["task_id"], "revision_id": task["revision_id"],
                           "help_snapshot": help_snapshot, "first_verdict": None, "latest_verdict": None, "reviews": []}
                rubric = revision["private_content"]["rubric"]
                # Deliberately construct the grader projection. The private bundle also has a reference proof and hints.
                snapshot = {"schema_version": 2, "revision_id": task["revision_id"], "content_hash": task["content_hash"],
                            "rubric_revision": revision["rubric_revision"], "config": self._config(),
                            "payload": {"problem": task["display_snapshot"], "student_proof": command.answer,
                                        "rubric": {"measures_method_choice": rubric["measures_method_choice"],
                                                   "criteria": [{"criterion_id": c["criterion_id"],
                                                                 "description": c["description"]} for c in rubric["criteria"]]}}}
                task["attempts"].append(attempt)
                generation = 1
                action = "submission_received"
            else:
                previous = db.execute("SELECT * FROM review_jobs WHERE session_id=? AND job_id=?",
                                      (session_id, command.job_id)).fetchone()
                required = "needs_retry" if command.action == "retry_review" else "completed"
                attempt = task["attempts"][-1] if task["attempts"] else None
                if (not attempt or not previous or previous["task_id"] != task["task_id"]
                        or attempt["attempt_id"] != command.attempt_id or attempt["job_id"] != command.job_id
                        or previous["status"] != required):
                    raise V2Error("target_superseded", "Select the latest eligible review for this submission.")
                if not approved:
                    raise V2Error("revision_withdrawn", "This revision is no longer eligible for review.")
                snapshot = json.loads(previous["input_snapshot_json"])
                generation = previous["generation"] + 1
                action = "review_requested"
            job_id = ident()
            status = "queued" if approved else "blocked_content"
            attempt.update(job_id=job_id, review_status=status)
            receipt = {"request_id": command.request_id, "job_id": job_id, "attempt_id": attempt["attempt_id"],
                       "accepted_version": state["version"] + 1, "accepted_at": now}
            _event(db, state, action, {**receipt, "task_id": task["task_id"], "revision_id": task["revision_id"]},
                   now, receipt_snapshot=attempt["help_snapshot"] if isinstance(command, Submit) else None)
            db.execute("""INSERT INTO review_jobs
                       (job_id,session_id,task_id,attempt_id,generation,request_id,status,input_snapshot_json,
                        input_hash,created_at,safe_error_code) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                       (job_id, session_id, task["task_id"], attempt["attempt_id"], generation, command.request_id,
                        status, encode(snapshot), self.store.fingerprint(snapshot), now,
                        None if approved else "revision_withdrawn"))
            result = {"protocol_version": 2, "receipt": receipt, "review_status": status,
                      "status_url": f"/api/v2/sessions/{session_id}/review-jobs/{job_id}",
                      "state": self.flow.public(db, state)}
            db.execute("INSERT INTO commands VALUES (?,?,?,?)", (session_id, command.request_id, fingerprint, encode(result)))
            return result

    def _terminal(self, db, job, status, now, error=None, review=None):
        state = _load(db, job["session_id"])
        task = _lookup_task(state, job["task_id"])
        attempt = _attempt_by_id(task, job["attempt_id"])
        event = {"task_id": job["task_id"], "attempt_id": job["attempt_id"], "job_id": job["job_id"],
                 "revision_id": task["revision_id"], "review_status": status, "safe_error_code": error}
        if review is not None:
            attempt["reviews"].append(review)
            attempt["latest_verdict"] = review["proof_validity"]
            attempt["first_verdict"] = attempt["reviews"][0]["proof_validity"]
            event.update(review_id=review["review_id"], diagnostic=review["diagnostic"],
                         instructional=bool(review["diagnostic"]))
        attempt["review_status"] = status
        db.execute("""UPDATE review_jobs SET status=?,safe_error_code=?,result_ref=?,finished_at=?,claim_token=NULL,
                   job_version=job_version+1 WHERE job_id=?""",
                   (status, error, review["review_id"] if review else None, now, job["job_id"]))
        _event(db, state, "review_completed" if review else status, event, now)

    def _claim(self):
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            now = self.clock().astimezone(timezone.utc)
            for job in db.execute("SELECT * FROM review_jobs WHERE status='running' AND lease_until<=?",
                                  (now.isoformat(),)).fetchall():
                self._terminal(db, job, "needs_retry", now.isoformat(), "worker_interrupted")
            job = db.execute("SELECT * FROM review_jobs WHERE status='queued' ORDER BY created_at,rowid LIMIT 1").fetchone()
            if job is None:
                return None
            snapshot = json.loads(job["input_snapshot_json"])
            revision = get_revision(db, snapshot["revision_id"])
            if revision["approval_state"] != "approved" or revision["content_hash"] != snapshot["content_hash"]:
                self._terminal(db, job, "blocked_content", now.isoformat(), "revision_withdrawn")
                return {"blocked": True}
            token = ident()
            lease = now + timedelta(seconds=snapshot["config"]["lease_duration_seconds"])
            db.execute("""UPDATE review_jobs SET status='running',claim_token=?,lease_until=?,started_at=?,
                       job_version=job_version+1 WHERE job_id=?""",
                       (token, lease.isoformat(), now.isoformat(), job["job_id"]))
            return {"job_id": job["job_id"], "claim_token": token, "snapshot": snapshot}

    def _grade(self, snapshot):
        if snapshot["config"] != self._config():
            return None, "unsupported_snapshot"
        if not self.reviewer.provider:
            return {"proof_validity": "not_reviewed", "method_choice_observation": "uncertain",
                    "observations": [], "diagnostic": "", "origin": "demo"}, None
        payload = snapshot["payload"]
        result, _ = self.reviewer.provider.complete("proof_reviewer_v2", INSTRUCTION, payload, GraderOutput)
        output = GraderOutput.model_validate(result).model_dump()
        criteria = {c["criterion_id"] for c in payload["rubric"]["criteria"]}
        if (any(o["criterion_id"] not in criteria or not o["quoted_answer_span"].strip()
                or o["quoted_answer_span"] not in payload["student_proof"] for o in output["observations"])
                or (output["method_choice_observation"] == "supported" and not output["observations"])):
            return None, "invalid_model_output"
        # The integration dataset and any verdict obtained from it remain synthetic.
        output["origin"] = "synthetic_fixture" if getattr(self.reviewer.provider, "is_synthetic", False) else "model"
        return output, None

    def _finish(self, claim, output, error):
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            job = db.execute("SELECT * FROM review_jobs WHERE job_id=?", (claim["job_id"],)).fetchone()
            if not job or job["status"] != "running" or job["claim_token"] != claim["claim_token"]:
                return
            now = self.clock().astimezone(timezone.utc).isoformat()
            snapshot = claim["snapshot"]
            revision = get_revision(db, snapshot["revision_id"])
            if revision["approval_state"] != "approved" or revision["content_hash"] != snapshot["content_hash"]:
                self._terminal(db, job, "blocked_content", now, "revision_withdrawn")
            elif job["lease_until"] <= now:
                self._terminal(db, job, "needs_retry", now, "worker_interrupted")
            elif error:
                self._terminal(db, job, "needs_retry", now, error)
            else:
                state = _load(db, job["session_id"])
                task = _lookup_task(state, job["task_id"])
                help_snapshot = _attempt_by_id(task, job["attempt_id"])["help_snapshot"]
                review = {**output, "review_id": ident(), "job_id": job["job_id"], "reviewed_at": now,
                          "independent_method_choice": _choice(help_snapshot, output, snapshot["payload"]["rubric"]),
                          "measurement_eligibility": help_snapshot["measurement_eligibility"]}
                self._terminal(db, job, "completed", now, review=review)

    def run_next(self):
        """Process at most one committed job. No transaction spans the provider call."""
        claim = self._claim()
        if not claim:
            return False
        if claim.get("blocked"):
            return True
        snapshot = claim["snapshot"]
        completed = Queue(maxsize=1)

        def infer():
            try:
                result = self._grade(snapshot)
            except ProviderError:
                result = (None, "provider_unavailable")
            except Exception:
                # Persist a safe diagnostic only. Raw transport and provider data can contain private text.
                result = (None, "invalid_model_output")
            completed.put(result)

        Thread(target=infer, daemon=True, name="pilot-grader").start()
        try:
            output, error = completed.get(timeout=snapshot["config"]["review_timeout_seconds"])
        except Empty:
            output, error = None, "provider_timeout"
        deadline = time.monotonic() + snapshot["config"]["commit_grace_seconds"]
        while True:
            try:
                self._finish(claim, output, error)
                return True
            except sqlite3.OperationalError as exc:
                if "locked" not in str(exc).lower() or time.monotonic() >= deadline:
                    raise

    def status(self, session_id, job_id):
        with self.store.connect() as db:
            db.execute("BEGIN")
            job = db.execute("SELECT * FROM review_jobs WHERE session_id=? AND job_id=?", (session_id, job_id)).fetchone()
            if not job:
                raise V2Error("job_not_found", "Review job not found.", 404)
            state = _load(db, session_id)
            task = _lookup_task(state, job["task_id"])
            attempt = _attempt_by_id(task, job["attempt_id"])
            latest = attempt["reviews"][-1] if attempt["reviews"] else None
            approved = get_revision(db, task["revision_id"])["approval_state"] == "approved"
            if latest and not approved:
                latest = {**latest, "measurement_eligibility": list(dict.fromkeys(
                    [r for r in latest["measurement_eligibility"] if r != "eligible"] + ["invalidated_item"])),
                          "independent_method_choice": "not_assessable"}
            return {"job_id": job_id, "attempt_id": job["attempt_id"], "job_version": job["job_version"],
                    "review_status": job["status"], "safe_error_code": job["safe_error_code"],
                    "original_saved": True, "latest_committed_result": latest,
                    "execution_outcome": "unknown" if job["status"] == "needs_retry" else job["status"],
                    "retry_requires_explicit_action": is_rc2(state) and approved and job["status"] == "needs_retry"
                        and attempt["job_id"] == job_id and attempt == task["attempts"][-1]}
