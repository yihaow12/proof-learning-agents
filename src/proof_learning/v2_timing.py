"""Clock and assistance projections for the synthetic two-anchor policy."""

from datetime import datetime, timedelta

from .v2_catalog import CONTRACT_VERSION, TIMING_POLICY_REVISION
from .v2_common import V2Error


OPEN, TARGET, CLOSE = timedelta(days=5), timedelta(days=7), timedelta(days=9)
COVERAGE = ("unknown", "partial", "complete_app_interval")
EPISODE_KEYS = "episode_id study_session_id sequence_revision_id timing_policy_revision"
ANCHOR_KEYS = ("immediate_anchor_event_id immediate_anchor_at immediate_anchor_study_session_id "
               "delayed_anchor_event_id delayed_anchor_at immediate_outcome")
SNAPSHOT_KEYS = (f"{EPISODE_KEYS} {ANCHOR_KEYS} immediate_same_session_time_gate immediate_elapsed_seconds "
                 "opens_at target_at closes_at window actual_delay_seconds")


def is_rc2(state):
    return (state.get("contract_version") == CONTRACT_VERSION
            and state.get("timing_policy_revision") == TIMING_POLICY_REVISION
            and all(state.get(key) for key in EPISODE_KEYS.split()))


def require_rc2(state):
    if not is_rc2(state):
        raise V2Error("historical_record", "This historical record is available for reading and export only.")


def timing_at(state, at, *, slot=None):
    """Compare timedeltas directly. Elapsed evidence belongs only to a receipt."""
    result = {key: state.get(key) for key in f"{EPISODE_KEYS} {ANCHOR_KEYS}".split()}
    now = datetime.fromisoformat(at)
    phase = state.get("immediate_anchor_at")
    end = state.get("delayed_anchor_at")
    same_session = bool(phase and state.get("immediate_anchor_event_id") and not end
                        and now >= datetime.fromisoformat(phase)
                        and state["study_session_id"] == state.get("immediate_anchor_study_session_id"))
    result.update(immediate_same_session_time_gate=same_session, immediate_elapsed_seconds=None,
                  window="missing_anchor", opens_at=None, target_at=None, closes_at=None, actual_delay_seconds=None)
    if same_session and slot == "immediate":
        result["immediate_elapsed_seconds"] = (now - datetime.fromisoformat(phase)).total_seconds()
    if end and state.get("delayed_anchor_event_id"):
        closed = datetime.fromisoformat(end)
        elapsed = now - closed
        result.update(opens_at=(closed + OPEN).isoformat(), target_at=(closed + TARGET).isoformat(),
                      closes_at=(closed + CLOSE).isoformat(), window="in_window")
        if elapsed < OPEN:
            result["window"] = "before_window"
        elif elapsed > CLOSE:
            result["window"] = "after_window"
        if slot == "delayed" and now >= closed:
            result["actual_delay_seconds"] = elapsed.total_seconds()
    return result


def related_help(timing, related, submitted_at, coverage):
    """Keep known pre-closure releases without counting them in the delayed interval."""
    anchor = timing["delayed_anchor_event_id"]
    intervening = [e["event_id"] for e in related if anchor is not None and e["event_id"] > anchor]
    assistance = "unknown"
    if intervening:
        assistance = "yes"
    elif anchor is not None and coverage == "complete_app_interval":
        assistance = "no"
    last = related[-1] if related else None
    elapsed = None
    if last:
        delta = datetime.fromisoformat(submitted_at) - datetime.fromisoformat(last["at"])
        if delta >= timedelta(0):
            elapsed = delta.total_seconds()
    return {"related_help_event_ids": intervening, "related_assistance": assistance,
            "last_related_help_event_id": last["event_id"] if last else None,
            "last_related_help_at": last["at"] if last else None,
            "seconds_since_last_related_help": elapsed}
