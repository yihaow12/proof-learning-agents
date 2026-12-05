"""Real process termination at durable-receipt and reviewer boundaries."""

import json
import multiprocessing
import os
from pathlib import Path
import signal
import sqlite3
import threading
import traceback
import unittest
from datetime import timedelta
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from tests.helpers import Clock
from tests.test_v2_integration import FixtureGrader, Journey, make_app


ORIGINAL = "  Synthetic original: a | b.\nThis exact whitespace is evidence.  "


class CrashGrader(FixtureGrader):
    """Persist invocation counts across SIGKILL without calling a real provider."""

    is_synthetic = True

    def __init__(self, directory, at_call=None):
        call_log = Path(directory) / "fixture-invocations.jsonl"

        def record_call():
            with call_log.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps({"pid": os.getpid()}) + "\n")
                stream.flush()
                os.fsync(stream.fileno())
            if at_call:
                at_call()

        super().__init__(at_call=record_call)


def invocation_count(directory):
    path = Path(directory) / "fixture-invocations.jsonl"
    return len(path.read_text(encoding="utf-8").splitlines()) if path.exists() else 0


def interrupted_operation(channel, point, directory, url, body, clock):
    """Latch actual SQLite commits or provider entry, then await supervisor kill."""
    parked = threading.Event()

    def pause():
        channel.send(("paused", point))
        parked.wait(60)
        raise TimeoutError("The crash-test supervisor did not terminate the process")

    class BoundaryConnection(sqlite3.Connection):
        relevant_write = False
        committed = False

        def observe(self, sql):
            normalized = " ".join(sql.lower().split())
            if ("insert into review_jobs" in normalized
                    and point in ("before_receipt", "after_receipt")):
                self.relevant_write = True
            if (normalized.startswith("update review_jobs")
                    and "'completed'" in normalized and point == "after_result"):
                self.relevant_write = True
            if normalized == "commit" and self.relevant_write:
                if point == "before_receipt":
                    pause()
                self.committed = True

        def close(self):
            super().close()
            # Store closes only after its transaction context has committed.
            if self.committed and point in ("after_receipt", "after_result"):
                pause()

    original_connect = sqlite3.connect

    def instrumented_connect(*args, **kwargs):
        connection = original_connect(*args, **kwargs, factory=BoundaryConnection)
        connection.set_trace_callback(connection.observe)
        return connection

    try:
        grader = CrashGrader(directory, pause if point == "inference_started" else None)
        app = make_app(directory, clock, grader)
        with patch.object(sqlite3, "connect", instrumented_connect):
            if point in ("before_receipt", "after_receipt"):
                with TestClient(app) as client:
                    response = client.post(url + "/commands", json=body)
                    result = (response.status_code, response.text)
            else:
                result = app.state.receipts.run_next()
        channel.send(("missed_boundary", str(result)))
    except Exception:
        channel.send(("child_error", traceback.format_exc()))
    finally:
        channel.close()


class ProcessInterruptionTests(unittest.TestCase):
    def kill_at_boundary(self, point, directory, url, body, clock):
        context = multiprocessing.get_context("spawn")
        reader, writer = context.Pipe(duplex=False)
        process = context.Process(target=interrupted_operation,
                                  args=(writer, point, directory, url, body, clock))
        process.start()
        writer.close()
        try:
            self.assertTrue(reader.poll(20), f"Child did not reach {point}")
            self.assertEqual(reader.recv(), ("paused", point))
            self.assertTrue(process.is_alive())
            process.kill()
            process.join(10)
            self.assertFalse(process.is_alive())
            if os.name == "posix":
                self.assertEqual(process.exitcode, -signal.SIGKILL)
            else:
                self.assertNotEqual(process.exitcode, 0)
        finally:
            if process.is_alive():
                process.kill()
                process.join(10)
            reader.close()
            process.close()

    def exercise_boundary(self, point):
        with TemporaryDirectory() as directory:
            clock = Clock()
            app = make_app(directory, clock, CrashGrader(directory))
            pilot = Journey(self, app, "LC")
            body = pilot.body("submit", **pilot.target(), answer=ORIGINAL)
            original_receipt = None
            if point in ("inference_started", "after_result"):
                response = pilot.client.post(pilot.url + "/commands", json=body)
                self.assertEqual(response.status_code, 202, response.text)
                original_receipt = response.json()
            pilot.client.close()

            self.kill_at_boundary(point, directory, pilot.url, body, clock)
            initial_calls = int(point in ("inference_started", "after_result"))
            self.assertEqual(invocation_count(directory), initial_calls)
            recovered = make_app(directory, clock, CrashGrader(directory))

            with TestClient(recovered) as client:
                response = client.get(pilot.url)
                self.assertEqual(response.status_code, 200, response.text)
                state = response.json()
                attempts = state["active"]["attempts"]
                self.assertEqual(len(attempts), 0 if point == "before_receipt" else 1)
                receipt_url = pilot.url + "/receipts/" + body["request_id"]
                stored_receipt = client.get(receipt_url)
                self.assertEqual(stored_receipt.status_code, 404 if point == "before_receipt" else 200)
                if point != "before_receipt":
                    self.assertEqual(attempts[0]["original_answer"], ORIGINAL)
                    if original_receipt is None:
                        original_receipt = stored_receipt.json()
                    self.assertEqual(stored_receipt.json(), original_receipt)
                    if point != "after_result":
                        self.assertIsNone(attempts[0]["first_verdict"])
                        self.assertIsNone(attempts[0]["latest_verdict"])
                        self.assertEqual(attempts[0]["reviews"], [])

                # Reuse the exact request, including its original version and ID.
                response = client.post(pilot.url + "/commands", json=body)
                self.assertEqual(response.status_code, 202, response.text)
                if original_receipt is None:
                    original_receipt = response.json()
                self.assertEqual(response.json(), original_receipt)
                job_url = original_receipt["status_url"]
                original_attempt_id = original_receipt["receipt"]["attempt_id"]
                self.assertEqual(invocation_count(directory), initial_calls)

                if point == "inference_started":
                    self.assertEqual(client.get(job_url).json()["review_status"], "running")
                    clock.now += timedelta(seconds=66)
                    # Expired work is ambiguous: repeated dispatch must not infer.
                    for _ in range(2):
                        recovered.state.receipts.run_next()
                    status = client.get(job_url).json()
                    self.assertEqual(status["review_status"], "needs_retry", status)
                    self.assertEqual(status["execution_outcome"], "unknown")
                    self.assertTrue(status["retry_requires_explicit_action"])
                    self.assertEqual(invocation_count(directory), 1)
                    state = client.get(pilot.url).json()
                    retry_body = {"protocol_version": 2, "request_id": uuid4().hex,
                                  "version": state["version"], "action": "retry_review",
                                  "task_id": body["task_id"], "attempt_id": original_attempt_id,
                                  "job_id": status["job_id"]}
                    retry = client.post(pilot.url + "/commands", json=retry_body)
                    self.assertEqual(retry.status_code, 202, retry.text)
                    self.assertEqual(retry.json()["receipt"]["attempt_id"], original_attempt_id)
                    self.assertNotEqual(retry.json()["receipt"]["job_id"], status["job_id"])
                    job_url = retry.json()["status_url"]
                    self.assertEqual(invocation_count(directory), 1)

                recovered.state.receipts.run_next()
                recovered.state.receipts.run_next()
                expected_calls = 2 if point == "inference_started" else 1
                self.assertEqual(invocation_count(directory), expected_calls)
                status = client.get(job_url).json()
                self.assertEqual(status["review_status"], "completed", status)
                self.assertEqual(status["latest_committed_result"]["proof_validity"], "valid")
                [saved] = client.get(pilot.url).json()["active"]["attempts"]
                self.assertEqual(saved["attempt_id"], original_attempt_id)
                self.assertEqual(saved["original_answer"], ORIGINAL)
                self.assertEqual(len(saved["reviews"]), 1)
                self.assertEqual(client.post(pilot.url + "/commands", json=body).json(), original_receipt)
                self.assertEqual(invocation_count(directory), expected_calls)

            with sqlite3.connect(Path(directory) / "synthetic.db") as db:
                events = [row[0] for row in db.execute("SELECT action FROM events ORDER BY id")]
                self.assertEqual(events.count("submission_received"), 1)
                self.assertEqual(events.count("review_completed"), 1)
                jobs = db.execute("SELECT generation,status FROM review_jobs ORDER BY generation").fetchall()
                self.assertEqual(jobs, [(1, "needs_retry"), (2, "completed")]
                                 if point == "inference_started" else [(1, "completed")])

    def test_kill_before_receipt_commit_rolls_back_all_submission_rows(self):
        self.exercise_boundary("before_receipt")

    def test_kill_after_receipt_commit_preserves_original_and_cached_receipt(self):
        self.exercise_boundary("after_receipt")

    def test_kill_during_inference_requires_explicit_retry_after_restart(self):
        self.exercise_boundary("inference_started")

    def test_kill_after_result_commit_does_not_repeat_inference_or_feedback(self):
        self.exercise_boundary("after_result")


if __name__ == "__main__":
    unittest.main()
