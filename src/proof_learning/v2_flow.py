"""Transactional learning episodes for the isolated, synthetic pilot."""

import json
from datetime import datetime, timezone
from typing import Literal

from pydantic import Field, StrictInt, model_validator

from .controller import ident
from .models import DomainError, StrictModel
from .store import encode
from .v2_catalog import (BANK_VERSION, CONTRACT_VERSION, eligible_revisions, get_manifest,
                         get_revision, practice_lineage_clear)
from .v2_common import V2Error
from .v2_timing import (COVERAGE, EPISODE_KEYS, SNAPSHOT_KEYS, is_rc2,
                        related_help, require_rc2, timing_at)


CLOSE_ACTIONS = ("close_initial", "close_initial_phase", "close_episode")
PINNED_ACTIONS = (*CLOSE_ACTIONS, "assign_immediate", "new_session")


class StartPilot(StrictModel):
    sequence_id: str = Field(min_length=1, max_length=120)
    request_id: str | None = Field(default=None, min_length=8, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")


class FlowCommand(StrictModel):
    protocol_version: Literal[2]
    request_id: str = Field(min_length=8, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")
    version: int = Field(ge=0, strict=True)
    action: Literal["extra_practice", "close_initial", "close_initial_phase", "assign_immediate",
                    "close_episode", "assign_delayed", "new_session", "hint", "solution"]
    task_id: str | None = Field(default=None, min_length=1, max_length=120)
    revision_id: str | None = Field(default=None, min_length=1, max_length=240)
    immediate_outcome: Literal["completed", "skipped", "incomplete"] | None = None
    immediate_evidence_event_ids: list[StrictInt] | None = None
    episode_id: str | None = Field(default=None, min_length=1, max_length=120)
    sequence_revision_id: str | None = Field(default=None, min_length=1, max_length=240)
    sequence_revision: str | None = Field(default=None, min_length=1, max_length=240)
    study_session_id: str | None = Field(default=None, min_length=1, max_length=120)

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
        elif {"immediate_outcome", "immediate_evidence_event_ids"}.intersection(self.model_fields_set):
            raise ValueError("Only episode closure takes an immediate outcome or evidence references.")
        if self.action not in PINNED_ACTIONS and self.model_fields_set.intersection(
                {"episode_id", "sequence_revision_id", "sequence_revision", "study_session_id"}):
            raise ValueError("This action does not take an episode target.")
        if {"sequence_revision", "sequence_revision_id"}.issubset(self.model_fields_set):
            raise ValueError("Use one sequence revision field.")
        return self

    def check_episode(self, state):
        # Check required pins after replay lookup so pre-rc2 commands remain replayable.
        if self.action not in PINNED_ACTIONS:
            return
        if self.episode_id != state["episode_id"] or (
                self.sequence_revision_id or self.sequence_revision) != state["sequence_revision_id"]:
            raise V2Error("target_mismatch", "The episode or pinned sequence revision differs from this record.")
        # The rc2 close wire example pins the session implicitly via the record version.
        if self.action in CLOSE_ACTIONS and self.sequence_revision and "study_session_id" not in self.model_fields_set:
            return
        if self.study_session_id != state["study_session_id"]:
            raise V2Error("target_mismatch", "This command does not target the current study session.")


def fields(source, names):
    return {key: source[key] for key in names.split() if key in source}


def _tasks(state):
    return (state.get("archive") or []) + ([state["active"]] if state.get("active") else [])


def _identity_known(task):
    return all(isinstance(task.get(k), str) and task[k].strip() for k in ("item_id", "novelty_group_id"))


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
    payload = {**fields(state, EPISODE_KEYS), **payload}
    return db.execute("INSERT INTO events(session_id,version,action,payload,created_at) VALUES(?,?,?,?,?)",
                      (state["id"], state["version"], action, encode(payload), now)).lastrowid


def _historical_timing(state):
    # Preserve recorded provenance. An rc1 anchor supplies neither of the rc2 gates.
    keys = ("timing_policy_revision anchor_at anchor_event anchor_event_id initial_phase_closed_at "
            "initial_phase_closed_event_id episode_closed_at episode_closed_event_id immediate_outcome "
            "immediate_proof_validity delayed_opens_at delayed_target_at delayed_closes_at opens_at target_at closes_at")
    return {**fields(state.get("timing") or {}, keys), **fields(state, keys)}


def _outcomes(state, pending):
    if state["stage"] == "initial_closed" and not pending:
        return ["skipped"]
    if state["stage"] != "immediate":
        return []
    if pending:
        return ["incomplete"]
    return ["completed" if state["active"]["attempts"] else "skipped", "incomplete"]


def _close(db, state, command, now):
    """Pin prior events and learner disposition under the same lock as the transition."""
    closing_episode = command.action == "close_episode"
    action = "episode_closed" if closing_episode else "initial_phase_closed"
    prior = db.execute("SELECT id,action,payload,created_at FROM events WHERE session_id=? ORDER BY id",
                       (state["id"],)).fetchall()
    if any(event["action"] == action for event in prior):
        raise V2Error("stage_mismatch", "This closure has already been recorded.")
    if any(datetime.fromisoformat(event["created_at"]) > datetime.fromisoformat(now) for event in prior):
        raise V2Error("stage_mismatch", "The server clock precedes recorded work. Wait before closing this stage.")
    payload = {"request_id": command.request_id, "closing_actor": "learner",
               "referenced_event_ids": [event["id"] for event in prior]}
    if closing_episode:
        if not any(event["id"] == state["immediate_anchor_event_id"] and event["action"] == "initial_phase_closed"
                   and event["created_at"] == state["immediate_anchor_at"] for event in prior):
            raise V2Error("stage_mismatch", "Episode closure requires a preceding initial closure.")
        task = state["active"]
        attempts = task["attempts"] if task else []
        last = attempts[-1] if attempts else None
        job = db.execute("SELECT status FROM review_jobs WHERE job_id=?", (last["job_id"],)).fetchone() if last else None
        evidence = [event["id"] for event in prior
                    if task and event["action"] != "assign_immediate"
                    and json.loads(event["payload"]).get("task_id") == task["task_id"]]
        if command.immediate_evidence_event_ids is not None and command.immediate_evidence_event_ids != evidence:
            raise V2Error("target_mismatch", "The supplied event references differ from the immediate evidence.")
        payload.update(immediate_anchor_event_id=state["immediate_anchor_event_id"],
                       immediate_evidence_event_ids=evidence, immediate_outcome=command.immediate_outcome,
                       immediate_attempt_id=last["attempt_id"] if last else None,
                       immediate_review_status=job["status"] if job else None,
                       immediate_proof_validity=last["latest_verdict"] if last else None)
        state.update(stage="episode_closed", delayed_anchor_at=now, immediate_outcome=command.immediate_outcome,
                     immediate_proof_validity=payload["immediate_proof_validity"])
        state["delayed_anchor_event_id"] = _event(db, state, action, payload, now)
    else:
        state.update(stage="initial_closed", immediate_anchor_at=now,
                     immediate_anchor_study_session_id=state["study_session_id"])
        state["immediate_anchor_event_id"] = _event(db, state, action, payload, now)
    _archive(state)


def _initial_finished(db, state):
    initial = next(task for task in _tasks(state) if task["slot"] == "initial")
    # A terminal technical failure must not trap a learner on the first task.
    if initial["attempts"]:
        return initial["attempts"][-1]["review_status"] not in ("queued", "running")
    return get_revision(db, initial["revision_id"])["approval_state"] == "withdrawn"


class FlowService:
    def __init__(self, controller, *, history_coverage="complete_app_interval"):
        if history_coverage not in COVERAGE:
            raise ValueError("Unknown assistance history coverage.")
        self.store, self.clock = controller.store, controller.clock
        self.history_coverage = history_coverage

    def _now(self):
        return self.clock().astimezone(timezone.utc).isoformat()

    def _assign(self, db, state, slot, now):
        try:
            manifest = get_manifest(db, state["sequence_id"], state["sequence_revision_id"])
        except DomainError as exc:
            raise V2Error("sequence_unavailable", exc.message, exc.status) from None
        seen_items, seen_groups = set(), set()
        for record in _states(db):
            for task in _tasks(record):
                if not _identity_known(task):
                    raise V2Error("unknown_exposure_history", "Historical assignments are missing identity information.")
                seen_items.add(task["item_id"])
                seen_groups.add(task["novelty_group_id"])
        candidates = eligible_revisions(db, manifest, slot, seen_groups, seen_item_ids=seen_items)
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

    def start(self, sequence_id, *, request_id=None):
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            # A lost start response leaves the browser without a session ID.
            # Replay before checking the catalog or consuming any fresh exposure.
            if request_id is not None:
                fingerprint = self.store.fingerprint({"protocol_version": 2, "sequence_id": sequence_id})
                prior = db.execute("SELECT fingerprint,result FROM pilot_starts WHERE request_id=?",
                                   (request_id,)).fetchone()
                if prior:
                    if prior["fingerprint"] != fingerprint:
                        raise V2Error("idempotency_conflict", "This start request belongs to another sequence.")
                    return json.loads(prior["result"])
            try:
                manifest = get_manifest(db, sequence_id)
            except DomainError as exc:
                raise V2Error("sequence_unavailable", exc.message, exc.status) from None
            now = self._now()
            state = {"id": ident(), "version": 0, "protocol_version": 2, "schema_version": 2,
                     "contract_version": CONTRACT_VERSION, "evidence_kind": "synthetic", "bank_version": BANK_VERSION,
                     "episode_id": ident(), "study_session_id": ident(), "history_coverage": self.history_coverage,
                     "sequence_id": sequence_id, **fields(manifest, "sequence_revision_id timing_policy_revision related_skill_map_revision"),
                     "created_at": now, "stage": "initial", "active": None, "archive": [],
                     "immediate_anchor_at": None, "immediate_anchor_event_id": None,
                     "immediate_anchor_study_session_id": None, "immediate_outcome": None,
                     "delayed_anchor_at": None, "delayed_anchor_event_id": None,
                     "immediate_proof_validity": None}
            self._assign(db, state, "initial", now)
            db.execute("INSERT INTO sessions VALUES(?,?,?)", (state["id"], 0, encode(state)))
            _event(db, state, "start", fields(state["active"], "task_id revision_id content_hash"), now)
            result = self.public(db, state)
            if request_id is not None:
                db.execute("INSERT INTO pilot_starts(request_id,fingerprint,session_id,result) VALUES(?,?,?,?)",
                           (request_id, fingerprint, state["id"], encode(result)))
            return result

    def _help(self, db, state, command, now):
        task = next((t for t in _tasks(state) if t["task_id"] == command.task_id
                     and t["revision_id"] == command.revision_id), None)
        if not task or (task is not state["active"] and task["slot"] not in ("initial", "supplemental")):
            raise V2Error("target_mismatch", "Help is unavailable for this task.")
        revision = get_revision(db, task["revision_id"])
        if revision["approval_state"] != "approved":
            raise V2Error("revision_withdrawn", "New help is unavailable for this revision.")
        if revision["intended_use"] == "practice" and not practice_lineage_clear(db, task["revision_id"]):
            raise V2Error("content_unavailable", "This exercise cannot provide new help.")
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
        timing = timing_at(state, now)
        if action == "assign_delayed":
            if timing["window"] == "missing_anchor":
                raise V2Error("assessment_not_due", "Close the learning episode to schedule the delayed retest.",
                              reason="missing_anchor")
            if timing["window"] == "before_window":
                raise V2Error("assessment_not_due", "The delayed task is available from day five after episode closure.")
            if timing["window"] == "after_window":
                raise V2Error("assessment_window_elapsed", "The delayed assessment window has ended.")
        pending = _pending(db, state["id"])
        if pending and not (action == "close_episode" and stage == "immediate"
                            and command.immediate_outcome == "incomplete"):
            raise V2Error("review_in_progress", "Your answer is saved. Wait for the pending review.")
        if action == "new_session":
            previous = state["study_session_id"]
            state["study_session_id"] = ident()
            _event(db, state, "study_session_started",
                   {"previous_study_session_id": previous, "request_id": command.request_id}, now)
            return
        if action == "extra_practice" and stage == "initial" and _initial_finished(db, state):
            self._assign(db, state, "supplemental", now)
        elif action in ("close_initial", "close_initial_phase") and stage == "initial" and _initial_finished(db, state):
            _close(db, state, command, now)
            return
        elif action == "assign_immediate" and stage == "initial_closed":
            if not timing["immediate_same_session_time_gate"]:
                raise V2Error("assessment_not_due", "Immediate transfer requires the study session of initial closure.")
            self._assign(db, state, "immediate", now)
            state["stage"] = "immediate"
        elif action == "close_episode" and stage in ("initial_closed", "immediate"):
            if command.immediate_outcome not in _outcomes(state, pending):
                raise V2Error("outcome_mismatch", "This outcome does not match the saved immediate work.")
            _close(db, state, command, now)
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
            require_rc2(state)
            if state["version"] != command.version:
                raise V2Error("version_conflict", "This record changed. Refresh before trying again.",
                              current_version=state["version"])
            command.check_episode(state)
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
        timing = timing_at(state, now_iso, slot=task["slot"])
        coverage = min(state.get("history_coverage", "unknown"), self.history_coverage, key=COVERAGE.index)
        coverage_start = state["created_at"]
        same, related = [], []
        skill_ids = set(task["related_skill_ids"])
        related_tasks = set()
        # Records created by older selectors may already contain a repeat.
        # Recheck before grading without changing the original assignment.
        repeated = bool(task["attempts"])
        known = all(task.get(k) == revision[k] for k in ("item_id", "novelty_group_id"))
        for record in _states(db):
            coverage_start = min(coverage_start, record.get("created_at") or coverage_start)
            for previous in _tasks(record):
                if record["id"] == state["id"] and previous.get("task_id") == task["task_id"]:
                    continue
                if not _identity_known(previous):
                    known = False
                if (previous.get("item_id") == revision["item_id"]
                        or previous.get("novelty_group_id") == revision["novelty_group_id"]
                        or previous.get("revision_id") == revision["revision_id"]):
                    repeated = True
                if (record.get("related_skill_map_revision") != state["related_skill_map_revision"]
                        or not previous.get("task_id") or not previous.get("related_skill_ids")):
                    coverage = "unknown"
                elif skill_ids.intersection(previous["related_skill_ids"]):
                    related_tasks.add(previous["task_id"])

        # The write transaction excludes later releases, even at the same timestamp.
        # The receipt writer pins its own event ID as the cutoff before committing.
        for row in db.execute("""SELECT id,action,payload,created_at FROM events
                               WHERE action IN ('help_released','review_completed') ORDER BY id"""):
            event = json.loads(row["payload"])
            if row["action"] == "review_completed":
                if not event.get("diagnostic") or not event.get("instructional", True):
                    continue
                event["kind"] = "feedback"
            event.update(event_id=row["id"], at=row["created_at"])
            if event.get("task_id") == task["task_id"]:
                same.append(event)
            elif event.get("task_id") in related_tasks:
                related.append(event)

        submitted = datetime.fromisoformat(now_iso)
        if (not known or submitted < datetime.fromisoformat(task["assigned_at"])
                or any(datetime.fromisoformat(e["at"]) > submitted for e in same + related)):
            # Preserve the original receipt and observed releases without certifying the interval.
            coverage = "unknown"
        interval = related_help(timing, related, now_iso, coverage)
        absent = "no" if coverage == "complete_app_interval" else "unknown"
        method = _flag([absent, _annotate(revision["private_content"]["method_prescribed"])] +
                       [e.get("method_cued", "unknown") for e in same])
        answer = _flag([absent] + [e.get("substantive_answer_exposed", "unknown") for e in same])
        intervening = interval["related_assistance"] == "yes"
        reasons = []
        if revision["approval_state"] != "approved":
            reasons.append("invalidated_item")
        if same or intervening or method == "yes" or answer == "yes":
            reasons.append("assisted")
        if repeated:
            reasons.append("repeated")
        if "unknown" in (method, answer, absent):
            reasons.append("unknown_history")
        retention = None
        if task["slot"] == "immediate" and not timing["immediate_same_session_time_gate"]:
            reasons.append("out_of_window")
        if task["slot"] == "delayed":
            if timing["window"] == "missing_anchor":
                retention = "unknown_history"
            elif timing["window"] != "in_window":
                retention = "out_of_window"
            elif intervening or same:
                retention = "intervening_assistance"
            elif interval["related_assistance"] == "unknown":
                retention = "unknown_history"
            elif not repeated:
                retention = "scheduled_delayed_attempt"
            if retention in ("out_of_window", "unknown_history") and retention not in reasons:
                reasons.append(retention)
        return {**timing, **interval, "submitted_at": now_iso,
                "help_event_ids": sorted(e["event_id"] for e in same + related), "method_cued": method,
                "substantive_answer_exposed": answer, "same_task_help": "yes" if same else absent,
                "first_novel_attempt": "no" if repeated else ("yes" if known else "unknown"),
                "prior_attempt_feedback": "yes" if any(e["kind"] == "feedback" for e in same) else absent,
                "history_coverage": coverage, "coverage_started_at": coverage_start,
                "external_help_report": "unknown", "annotation_revision": revision["rubric_revision"],
                "measures_method_choice": revision["private_content"]["rubric"]["measures_method_choice"],
                "measurement_eligibility": reasons or ["eligible"],
                "related_skill_map_revision": state["related_skill_map_revision"],
                "evidence_scope": "synthetic_local_database", "retention_interpretation": retention,
                "anchor_at": timing.get(f"{task['slot']}_anchor_at"),
                "anchor_event_id": timing.get(f"{task['slot']}_anchor_event_id")}

    def _public_task(self, db, task):
        if task is None:
            return None
        item = db.execute("SELECT approval_state FROM item_revisions WHERE revision_id=?",
                          (task.get("revision_id"),)).fetchone()
        invalidated = item is not None and item["approval_state"] != "approved"
        result = fields(task, "task_id revision_id item_id slot assigned_at content_hash approval_version rubric_revision")
        if task.get("display_snapshot"):
            result["display_snapshot"] = fields(task["display_snapshot"], "title statement conventions source_label")
        else:
            result.update(display_snapshot=None, historical_content_status="unknown")
        result["measurement_exclusions"] = ["invalidated_item"] if invalidated else []
        result["help_events"] = [fields(e, "event_id task_id revision_id kind text at method_cued "
                                           "substantive_answer_exposed related_skill_ids annotation_revision")
                                 for e in task.get("help_events") or []]
        result["attempts"] = []
        for attempt in task.get("attempts") or []:
            public = fields(attempt, "attempt_id task_id revision_id original_answer submitted_at ordinal "
                                     "request_id job_id review_status first_verdict latest_verdict")
            job = db.execute("SELECT status FROM review_jobs WHERE job_id=?", (attempt.get("job_id"),)).fetchone()
            if job:
                public["review_status"] = job["status"]
            public["help_snapshot"] = fields(attempt.get("help_snapshot") or {}, "evidence_as_of_event_id help_event_ids "
                "method_cued substantive_answer_exposed same_task_help first_novel_attempt prior_attempt_feedback "
                "related_assistance history_coverage coverage_started_at external_help_report annotation_revision "
                "measures_method_choice measurement_eligibility anchor_at anchor_event_id submitted_at "
                "related_help_event_ids last_related_help_at related_skill_map_revision evidence_scope "
                f"last_related_help_event_id seconds_since_last_related_help retention_interpretation {SNAPSHOT_KEYS}")
            public["reviews"] = []
            for review in attempt.get("reviews") or []:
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
                               f"sequence_id related_skill_map_revision created_at stage {EPISODE_KEYS}")
        result["active"] = self._public_task(db, state.get("active"))
        result["archive"] = [self._public_task(db, t) for t in state.get("archive") or []]
        result["read_only"] = not is_rc2(state)
        if result["read_only"]:
            result.update(timing=_historical_timing(state), allowed_actions=[], allowed_immediate_outcomes=[])
            return result
        stage = state["stage"]
        pending = _pending(db, state["id"])
        timing = timing_at(state, self._now())
        # Retain the pilot's original display names alongside the rc2 wire fields.
        timing.update(initial_phase_closed_at=timing["immediate_anchor_at"],
                      initial_phase_closed_event_id=timing["immediate_anchor_event_id"],
                      episode_closed_at=timing["delayed_anchor_at"],
                      episode_closed_event_id=timing["delayed_anchor_event_id"],
                      immediate_proof_validity=state["immediate_proof_validity"],
                      delayed_opens_at=timing["opens_at"], delayed_target_at=timing["target_at"],
                      delayed_closes_at=timing["closes_at"],
                      delayed_eligible=stage == "episode_closed" and not pending and timing["window"] == "in_window")
        result["timing"] = timing
        result["allowed_immediate_outcomes"] = _outcomes(state, pending)
        actions = [] if pending else ["new_session"]
        if state["active"] and not result["active"]["measurement_exclusions"]:
            actions.extend(["hint", "solution"])
        if not pending:
            if state["active"]:
                actions.append("submit")
            if stage == "initial" and _initial_finished(db, state):
                actions.extend(["extra_practice", "close_initial"])
            if stage == "initial_closed" and timing["immediate_same_session_time_gate"]:
                actions.append("assign_immediate")
            if timing["delayed_eligible"]:
                actions.append("assign_delayed")
        if result["allowed_immediate_outcomes"]:
            actions.append("close_episode")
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
                data = fields(json.loads(row["payload"]),
                              f"{EPISODE_KEYS} task_id revision_id attempt_id review_id job_id request_id "
                              "previous_study_session_id closing_actor referenced_event_ids immediate_anchor_event_id "
                              "immediate_evidence_event_ids immediate_attempt_id immediate_review_status "
                              "immediate_outcome immediate_proof_validity")
                events.append({"event_id": row["id"], "version": row["version"], "action": row["action"],
                               "at": row["created_at"], **data})
            receipts = []
            for row in db.execute("SELECT result FROM commands WHERE session_id=? ORDER BY rowid", (session_id,)):
                receipt = json.loads(row["result"]).get("receipt")
                if receipt:
                    receipts.append(fields(receipt, "request_id attempt_id job_id accepted_version accepted_at"))
            return {"format": "proof-learning-evidence-v2", "state": state, "receipts": receipts, "events": events}
