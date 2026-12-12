"""Compare synthetic pilot receipts with Window 02's separately supplied rc2 reference."""

import argparse
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from itertools import product
from pathlib import Path

from tests.test_v2_flow import PilotFlowTests


REFERENCE_SHA256 = "77dff78c4d341be828308195f27d2cafde7d636b340920a3064bfafe950662af"


def compare(reference, events, slot, snapshot, coverage):
    expected = reference(events, at=snapshot["submitted_at"],
                         through_event_id=snapshot["evidence_as_of_event_id"],
                         session_id=snapshot["study_session_id"], history_coverage=coverage, slot=slot)
    for key, value in expected.items():
        if key not in snapshot or snapshot[key] != value:
            raise AssertionError(f"{slot} {key} expected {value!r}, got {snapshot.get(key)!r}")


def exercise(reference, coverage, earlier_help, later_help, switch, delay):
    case = PilotFlowTests()
    try:
        case.setUp()
        case.reopen(history_coverage=coverage)
        case.clock.now = datetime(2026, 1, 1, 23, 55, tzinfo=timezone.utc)
        target = case.target()
        if earlier_help:
            case.command("hint", **target)
        case.submit()
        case.command("close_initial")
        case.clock.now += timedelta(minutes=5)
        case.command("assign_immediate")
        immediate = case.submit()["help_snapshot"]
        case.clock.now += timedelta(minutes=15)
        case.command("close_episode", immediate_outcome="completed")
        if switch:
            case.command("new_session")
        closed = case.clock.now
        case.clock.now += min(delay, timedelta(days=9))
        case.command("assign_delayed")
        case.clock.now = closed + delay
        if later_help:
            case.command("hint", **target)
        delayed = case.submit()["help_snapshot"]
        case.command("hint", **target)

        # The only hint target in these traces is the related initial exercise.
        events = case.flow.export(case.sid)["events"]
        for event in events:
            if event["action"] == "help_released":
                event["action"] = "related_help_released"
            event["session_id"] = event["study_session_id"]
        compare(reference, events, "immediate", immediate, coverage)
        compare(reference, events, "delayed", delayed, coverage)
    finally:
        case.doCleanups()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path, help="Path to the original rc2 timing_reference.py file.")
    args = parser.parse_args()
    if sha256(args.reference.read_bytes()).hexdigest() != REFERENCE_SHA256:
        parser.error("The reference does not match the pinned rc2 file.")
    spec = spec_from_file_location("rc2_reference", args.reference)
    reference = module_from_spec(spec)
    spec.loader.exec_module(reference)
    coverage = ("complete_app_interval", "partial", "unknown")
    choices = (False, True)
    delays = (timedelta(days=5), timedelta(days=7), timedelta(days=9), timedelta(days=9, microseconds=1))
    compared = 0
    for scenario in product(coverage, choices, choices, choices, delays):
        exercise(reference.timing_snapshot, *scenario)
        compared += 2
    print(f"Matched {compared} synthetic receipt snapshots against the rc2 reference.")


if __name__ == "__main__":
    main()
