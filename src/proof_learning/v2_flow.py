"""Transactional learning episodes for the isolated, synthetic pilot."""

import json
from datetime import datetime, timedelta, timezone
from typing import Literal

from pydantic import Field, model_validator

from .controller import ident
from .models import DomainError, StrictModel
from .store import encode
from .v2_catalog import BANK_VERSION, eligible_revisions, get_manifest, get_revision
from .v2_common import V2Error


class StartPilot(StrictModel):
    sequence_id: str = Field(min_length=1, max_length=120)


class FlowCommand(StrictModel):
    protocol_version: Literal[2]
    request_id: str = Field(min_length=8, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")
    version: int = Field(ge=0, strict=True)
    action: Literal["extra_practice", "close_initial", "assign_immediate", "close_episode",
                    "assign_delayed", "hint", "solution"]
    task_id: str | None = Field(default=None, min_length=1, max_length=120)
    revision_id: str | None = Field(default=None, min_length=1, max_length=240)
    immediate_outcome: Literal["completed", "skipped", "incomplete"] | None = None

    @model_validator(mode="after")
    def check_target(self):
        if self.action in ("hint", "solution"):
            if not self.task_id or not self.revision_id:
                raise ValueError("Help must target an assigned task and revision.")
        elif {"task_id", "revision_id"}.intersection(self.model_fields_set):
            raise ValueError("This action does not take a task target.")
        if self.action == "close_episode":
            if self.immediate_outcome is None:
                raise ValueError("Record the immediate outcome when closing the episode.")
        elif "immediate_outcome" in self.model_fields_set:
            raise ValueError("Only episode closure takes an immediate outcome.")
        return self


def fields(source, names):
    return {key: source[key] for key in names.split() if key in source}


def _tasks(state):
    return state["archive"] + ([state["active"]] if state["active"] else [])


def _load(db, session_id):
    row = db.execute("SELECT state FROM sessions WHERE id=?", (session_id,)).fetchone()
    if row:
        state = json.loads(row["state"])
        if state.get("protocol_version") == 2:
            return state
    raise V2Error("record_not_found", "Pilot learning record not found.", 404)


def _states(db):
    for row in db.execute("SELECT state FROM sessions"):
        state = json.loads(row["state"])
        if state.get("protocol_version") == 2:
            yield state


def _flag(values):
    values = list(values)
    if "yes" in values:
        return "yes"
    return "unknown" if "unknown" in values else "no"


def _annotate(value):
    if value is True:
        return "yes"
    if value is False:
        return "no"
    return "unknown"


def _pending(db, session_id):
    return db.execute("SELECT 1 FROM review_jobs WHERE session_id=? AND status IN ('queued','running')",
                      (session_id,)).fetchone() is not None


def _archive(state):
    if state["active"]:
        state["archive"].append(state["active"])
        state["active"] = None


def _event(db, state, action, payload, now):
    return db.execute("INSERT INTO events(session_id,version,action,payload,created_at) VALUES(?,?,?,?,?)",
                      (state["id"], state["version"], action, encode(payload), now)).lastrowid


def _timing(state):
    result = fields(state, "initial_phase_closed_at initial_phase_closed_event_id episode_closed_at "
                           "episode_closed_event_id immediate_outcome immediate_proof_validity")
    anchor = state["episode_closed_at"]
    for key, days in (("delayed_opens_at", 5), ("delayed_target_at", 7), ("delayed_closes_at", 9)):
        result[key] = (datetime.fromisoformat(anchor) + timedelta(days=days)).isoformat() if anchor else None
    return result


def _initial_finished(db, state):
    initial = next(task for task in _tasks(state) if task["slot"] == "initial")
    # A terminal technical failure must not trap a learner on the first task.
    if initial["attempts"]:
        return initial["attempts"][-1]["review_status"] not in ("queued", "running")
    return get_revision(db, initial["revision_id"])["approval_state"] == "withdrawn"


class FlowService:
    def __init__(self, controller):
        self.store, self.clock = controller.store, controller.clock

    def _now(self):
        return self.clock().astimezone(timezone.utc).isoformat()

    def _assign(self, db, state, slot, now):
        try:
            manifest = get_manifest(db, state["sequence_id"], state["sequence_revision_id"])
        except DomainError as exc:
            raise V2Error("sequence_unavailable", exc.message, exc.status) from None
        seen = {t["novelty_group_id"] for s in _states(db) for t in _tasks(s)}
        candidates = eligible_revisions(db, manifest, slot, seen)
        if not candidates:
            if slot in ("initial", "supplemental"):
                raise V2Error("no_eligible_practice", "No new approved practice is available. You can pause here.")
            raise V2Error("assessment_unavailable", "No eligible assessment is available for this stage.")
        revision = candidates[0]
        public = revision["public_content"]
        _archive(state)
        state["active"] = {
            **fields(revision, "revision_id item_id family_id novelty_group_id content_hash approval_version rubric_revision"),
            "task_id": ident(), "slot": slot, "assigned_at": now, "related_skill_ids": [revision["family_id"]],
            "display_snapshot": {"title": public["title"], "statement": public["prompt"],
                                 "conventions": public["conventions"], "source_label": public["source"]},
            "attempts": [], "help_events": [],
        }

    def start(self, sequence_id):
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                manifest = get_manifest(db, sequence_id)
            except DomainError as exc:
                raise V2Error("sequence_unavailable", exc.message, exc.status) from None
            now = self._now()
            state = {"id": ident(), "version": 0, "protocol_version": 2, "schema_version": 2,
                     "contract_version": "0.2.0-rc1", "evidence_kind": "synthetic", "bank_version": BANK_VERSION,
                     "sequence_id": sequence_id, **fields(manifest, "sequence_revision_id timing_policy_revision related_skill_map_revision"),
                     "created_at": now, "stage": "initial", "active": None, "archive": [],
                     "initial_phase_closed_at": None, "initial_phase_closed_event_id": None,
                     "episode_closed_at": None, "episode_closed_event_id": None, "immediate_outcome": None,
                     "immediate_proof_validity": None}
            self._assign(db, state, "initial", now)
            db.execute("INSERT INTO sessions VALUES(?,?,?)", (state["id"], 0, encode(state)))
            _event(db, state, "start", fields(state["active"], "task_id revision_id content_hash"), now)
            return self.public(db, state)

    def _help(self, db, state, command, now):
        task = next((t for t in _tasks(state) if t["task_id"] == command.task_id
                     and t["revision_id"] == command.revision_id), None)
        if not task or (task is not state["active"] and task["slot"] not in ("initial", "supplemental")):
            raise V2Error("target_mismatch", "Help is unavailable for this task.")
        revision = get_revision(db, task["revision_id"])
        if revision["approval_state"] != "approved":
            raise V2Error("revision_withdrawn", "New help is unavailable for this revision.")
        private = revision["private_content"]
        if command.action == "hint":
            index = sum(event["kind"] == "hint" for event in task["help_events"])
            if index >= len(private["hints"]):
                raise V2Error("no_more_hints", "All available hints have already been released.")
            hint = private["hints"][index]
            text, method, answer = hint["text"], _annotate(hint["method_cue"]), _annotate(hint["substantive_answer"])
        else:
            text, method, answer = private["reference_proof"], "yes", "yes"
        help_event = {"kind": command.action, "text": text, "at": now, "method_cued": method,
                      "substantive_answer_exposed": answer, "annotation_revision": revision["rubric_revision"],
                      **fields(task, "task_id revision_id related_skill_ids")}
        help_event["event_id"] = _event(db, state, "help_released", help_event, now)
        task["help_events"].append(help_event)

    def _transition(self, db, state, command, now):
        action, stage = command.action, state["stage"]
        if action in ("hint", "solution"):
            self._help(db, state, command, now)
            return
        if _pending(db, state["id"]):
            raise V2Error("review_in_progress", "Your answer is saved. Wait for the pending review.")
        if action == "assign_delayed":
            if not state["episode_closed_at"]:
                raise V2Error("assessment_not_due", "Close the learning episode before scheduling its delayed task.")
            elapsed = datetime.fromisoformat(now) - datetime.fromisoformat(state["episode_closed_at"])
            if elapsed < timedelta(days=5):
                raise V2Error("assessment_not_due", "The delayed task is available from day five after episode closure.")
            if elapsed > timedelta(days=9):
                raise V2Error("assessment_window_elapsed", "The delayed assessment window has ended.")
        if action == "extra_practice" and stage == "initial" and _initial_finished(db, state):
            self._assign(db, state, "supplemental", now)
        elif action == "close_initial" and stage == "initial" and _initial_finished(db, state):
            _archive(state)
            state.update(stage="initial_closed", initial_phase_closed_at=now)
            state["initial_phase_closed_event_id"] = _event(db, state, "initial_phase_closed", {}, now)
            return
        elif action == "assign_immediate" and stage == "initial_closed":
            self._assign(db, state, "immediate", now)
            state["stage"] = "immediate"
        elif action == "close_episode" and stage in ("initial_closed", "immediate"):
            outcome = command.immediate_outcome
            attempts = state["active"]["attempts"] if state["active"] else []
            if outcome == "completed" and not attempts:
                raise V2Error("outcome_mismatch", "A completed immediate stage needs a saved answer.")
            if outcome == "skipped" and attempts:
                raise V2Error("outcome_mismatch", "The immediate task already contains a saved answer.")
            if stage == "initial_closed" and outcome != "skipped":
                raise V2Error("outcome_mismatch", "Record a skip if the immediate task was never opened.")
            _archive(state)
            state.update(stage="episode_closed", episode_closed_at=now, immediate_outcome=outcome,
                         immediate_proof_validity=attempts[-1]["latest_verdict"] if attempts else None)
            state["episode_closed_event_id"] = _event(db, state, "episode_closed",
                fields(state, "immediate_outcome immediate_proof_validity"), now)
            return
        elif action == "assign_delayed" and stage == "episode_closed":
            self._assign(db, state, "delayed", now)
            state["stage"] = "delayed"
        else:
            raise V2Error("stage_mismatch", "This action is unavailable at the current stage.")
        _event(db, state, action, fields(state["active"], "task_id revision_id slot content_hash"), now)

    def execute(self, session_id, payload):
        command = FlowCommand.model_validate(payload)
        fingerprint = self.store.fingerprint(command.model_dump(exclude_unset=True))
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            state = _load(db, session_id)
            cached = db.execute("SELECT fingerprint,result FROM commands WHERE session_id=? AND request_id=?",
                                (session_id, command.request_id)).fetchone()
            if cached:
                if cached["fingerprint"] != fingerprint:
                    raise V2Error("idempotency_conflict", "This request ID is already bound to a different command.")
                return json.loads(cached["result"])
            if state["version"] != command.version:
                raise V2Error("version_conflict", "This record changed. Refresh before trying again.",
                              current_version=state["version"])
            state["version"] += 1
            self._transition(db, state, command, self._now())
            result = self.public(db, state)
            db.execute("UPDATE sessions SET version=?,state=? WHERE id=?",
                       (state["version"], encode(state), session_id))
            db.execute("INSERT INTO commands VALUES(?,?,?,?)", (session_id, command.request_id, fingerprint, encode(result)))
            return result

    def snapshot(self, db, state, task, now_iso):
        """Freeze the learner's observed local history under the receipt transaction."""
        revision = get_revision(db, task["revision_id"])
        same, related = [], []
        coverage_start = state["created_at"]
        task_families = {}
        for record in _states(db):
            coverage_start = min(coverage_start, record["created_at"])
            for previous in _tasks(record):
                task_families[previous["task_id"]] = previous["family_id"]
                for event in previous["help_events"]:
                    if previous["task_id"] == task["task_id"]:
                        same.append(event)
                    elif previous["family_id"] == task["family_id"]:
                        related.append(event)
        # Review diagnostics are disclosures recorded by the worker in the event stream.
        known = {e["event_id"] for e in same + related}
        for row in db.execute("SELECT id,payload,created_at FROM events WHERE action='review_completed'"):
            event = json.loads(row["payload"])
            if row["id"] in known or not event.get("diagnostic") or not event.get("instructional", True):
                continue
            if task_families.get(event.get("task_id")) == task["family_id"]:
                dest = same if event["task_id"] == task["task_id"] else related
                dest.append({"event_id": row["id"], "at": row["created_at"], "method_cued": "unknown",
                             "substantive_answer_exposed": "unknown", "kind": "feedback"})
        same.sort(key=lambda e: e["event_id"])
        related.sort(key=lambda e: e["event_id"])
        is_delayed = task["slot"] == "delayed"
        anchor = state["episode_closed_at"] if is_delayed else None
        anchor_id = state["episode_closed_event_id"] if is_delayed else None
        since_anchor = [e for e in related if anchor_id is not None and e["event_id"] > anchor_id]
        submitted = datetime.fromisoformat(now_iso)
        elapsed = (submitted - datetime.fromisoformat(anchor)).total_seconds() if anchor else None
        last_help = related[-1]["at"] if related else None
        method = _flag([_annotate(revision["private_content"]["method_prescribed"])] +
                       [e.get("method_cued", "unknown") for e in same])
        answer = _flag(e.get("substantive_answer_exposed", "unknown") for e in same)
        first = len(task["attempts"]) == 0
        reasons = []
        if revision["approval_state"] != "approved":
            reasons.append("invalidated_item")
        if same or method == "yes" or answer == "yes":
            reasons.append("assisted")
        if not first:
            reasons.append("repeated")
        if method == "unknown" or answer == "unknown":
            reasons.append("unknown_history")
        retention = None
        if is_delayed:
            if elapsed is None:
                retention = "unknown_history"
                if retention not in reasons:
                    reasons.append(retention)
            elif not (5 * 86400 <= elapsed <= 9 * 86400):
                retention = "out_of_window"
                reasons.append(retention)
            elif since_anchor or same:
                retention = "intervening_assistance"
                if "assisted" not in reasons:
                    reasons.append("assisted")
            else:
                retention = "scheduled_delayed_attempt"
        return {"evidence_as_of_event_id": db.execute("SELECT COALESCE(MAX(id),0) FROM events").fetchone()[0],
                "help_event_ids": sorted(e["event_id"] for e in same + related), "method_cued": method,
                "substantive_answer_exposed": answer, "same_task_help": "yes" if same else "no",
                "first_novel_attempt": "yes" if first else "no",
                "prior_attempt_feedback": "yes" if any(e["kind"] == "feedback" for e in same) else "no",
                "related_assistance": "yes" if related else "no",
                "history_coverage": "complete_app_interval", "coverage_started_at": coverage_start,
                "external_help_report": "unknown", "annotation_revision": revision["rubric_revision"],
                "measures_method_choice": revision["private_content"]["rubric"]["measures_method_choice"],
                "measurement_eligibility": reasons or ["eligible"],
                "timing_policy_revision": state["timing_policy_revision"],
                "related_skill_map_revision": state["related_skill_map_revision"],
                "evidence_scope": "synthetic_local_database", "anchor_at": anchor,
                "anchor_event_id": anchor_id, "submitted_at": now_iso, "actual_delay_seconds": elapsed,
                "related_help_event_ids": [e["event_id"] for e in since_anchor],
                "last_related_help_at": last_help, "retention_interpretation": retention,
                "seconds_since_last_related_help": (submitted - datetime.fromisoformat(last_help)).total_seconds()
                if last_help else None}

    def _public_task(self, db, task):
        if task is None:
            return None
        item = get_revision(db, task["revision_id"])
        invalidated = item["approval_state"] != "approved"
        result = fields(task, "task_id revision_id item_id slot assigned_at content_hash approval_version rubric_revision")
        result["display_snapshot"] = fields(task["display_snapshot"], "title statement conventions source_label")
        result["measurement_exclusions"] = ["invalidated_item"] if invalidated else []
        result["help_events"] = [fields(e, "event_id task_id revision_id kind text at method_cued "
                                           "substantive_answer_exposed related_skill_ids annotation_revision")
                                 for e in task["help_events"]]
        result["attempts"] = []
        for attempt in task["attempts"]:
            public = fields(attempt, "attempt_id task_id revision_id original_answer submitted_at ordinal "
                                     "request_id job_id review_status first_verdict latest_verdict")
            job = db.execute("SELECT status FROM review_jobs WHERE job_id=?", (attempt["job_id"],)).fetchone()
            if job:
                public["review_status"] = job["status"]
            public["help_snapshot"] = fields(attempt["help_snapshot"], "evidence_as_of_event_id help_event_ids "
                "method_cued substantive_answer_exposed same_task_help first_novel_attempt prior_attempt_feedback "
                "related_assistance history_coverage coverage_started_at external_help_report annotation_revision "
                "measures_method_choice measurement_eligibility timing_policy_revision anchor_at anchor_event_id "
                 "submitted_at actual_delay_seconds related_help_event_ids last_related_help_at related_skill_map_revision evidence_scope "
                "seconds_since_last_related_help retention_interpretation")
            public["reviews"] = []
            for review in attempt["reviews"]:
                projected = fields(review, "review_id job_id proof_validity method_choice_observation independent_method_choice "
                                          "measurement_eligibility diagnostic origin reviewed_at")
                projected["observations"] = [fields(o, "criterion_id quoted_answer_span finding")
                                             for o in review.get("observations", [])]
                if invalidated:
                    exclusions = [v for v in projected.get("measurement_eligibility", []) if v != "eligible"]
                    projected["measurement_eligibility"] = list(dict.fromkeys(exclusions + ["invalidated_item"]))
                    projected["independent_method_choice"] = "not_assessable"
                public["reviews"].append(projected)
            result["attempts"].append(public)
        return result

    def public(self, db, state):
        result = fields(state, "id version protocol_version schema_version contract_version evidence_kind bank_version "
                               "sequence_id sequence_revision_id timing_policy_revision related_skill_map_revision created_at stage")
        result["active"] = self._public_task(db, state["active"])
        result["archive"] = [self._public_task(db, t) for t in state["archive"]]
        result["timing"] = _timing(state)
        stage = state["stage"]
        actions = []
        if state["active"] and not result["active"]["measurement_exclusions"]:
            actions.extend(["hint", "solution"])
        awaiting_receipt = any(a["review_status"] in ("queued", "running")
                               for t in _tasks(state) for a in t["attempts"])
        if not awaiting_receipt and not _pending(db, state["id"]):
            if state["active"]:
                actions.append("submit")
            if stage == "initial" and _initial_finished(db, state):
                actions.extend(["extra_practice", "close_initial"])
            if stage == "initial_closed":
                actions.extend(["assign_immediate", "close_episode"])
            if stage == "immediate":
                actions.append("close_episode")
            if stage == "episode_closed" and result["timing"]["delayed_opens_at"] <= self._now() <= result["timing"]["delayed_closes_at"]:
                actions.append("assign_delayed")
        result["allowed_actions"] = actions
        return result

    def get(self, session_id):
        with self.store.connect() as db:
            db.execute("BEGIN")
            return self.public(db, _load(db, session_id))

    def export(self, session_id):
        with self.store.connect() as db:
            db.execute("BEGIN")
            state = self.public(db, _load(db, session_id))
            events = []
            for row in db.execute("SELECT * FROM events WHERE session_id=? ORDER BY id", (session_id,)):
                data = fields(json.loads(row["payload"]), "task_id revision_id attempt_id review_id "
                                                          "job_id request_id immediate_outcome immediate_proof_validity")
                events.append({"event_id": row["id"], "version": row["version"], "action": row["action"],
                               "at": row["created_at"], **data})
            receipts = []
            for row in db.execute("SELECT result FROM commands WHERE session_id=? ORDER BY rowid", (session_id,)):
                receipt = json.loads(row["result"]).get("receipt")
                if receipt:
                    receipts.append(fields(receipt, "request_id attempt_id job_id accepted_version accepted_at"))
            return {"format": "proof-learning-evidence-v2", "state": state, "receipts": receipts, "events": events}
