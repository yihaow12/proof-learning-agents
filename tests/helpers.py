from datetime import datetime, timedelta, timezone
from tempfile import TemporaryDirectory
from uuid import uuid4

from proof_learning.agents import Team
from proof_learning.controller import Controller
from proof_learning.models import Choice, Command, Explanation, ProviderError, Review
from proof_learning.store import Store


class Clock:
    def __init__(self):
        self.now = datetime(2026, 1, 1, 12, tzinfo=timezone.utc)

    def __call__(self):
        return self.now

    def advance(self, days):
        self.now += timedelta(days=days)


class FakeProvider:
    """Test fixture only. Does not assess mathematical validity."""
    def __init__(self, verdict="pass"):
        self.verdict = verdict
        self.calls = []
        self.fail = False
        self.invalid_choice = False
        self.methods = ["direct definition"]

    def complete(self, role, instruction, payload, schema):
        self.calls.append((role, instruction, payload))
        if self.fail:
            raise ProviderError("fixture failure")
        if schema is Choice:
            value = Choice(item_id="not-allowed" if self.invalid_choice else payload["candidates"][0]["id"], reason="fixture selection")
        elif schema is Explanation:
            value = Explanation(text="fixture concept explanation")
        else:
            value = Review(verdict=self.verdict, summary="fixture verdict", first_gap="fixture gap" if self.verdict=="gap" else "",
                           valid_steps=[], dimensions=["definitions", "proof_construction"] if self.verdict=="pass" else [], methods=self.methods)
        return value, {"model": "test-fixture", "input_tokens": 1, "output_tokens": 1}


class Harness:
    def __init__(self, provider=None, scope=None):
        self.temp = TemporaryDirectory()
        self.clock = Clock()
        self.path = self.temp.name + "/learning.db"
        self.controller = Controller(Store(self.path), Team(provider), self.clock)
        self.state = self.controller.start(scope or ["divisibility"])

    def run(self, action, **kwargs):
        command = Command(request_id=uuid4().hex, version=self.state["version"], action=action, **kwargs)
        self.state = self.controller.execute(self.state["id"], command)
        return self.state

    def close(self):
        self.temp.cleanup()
