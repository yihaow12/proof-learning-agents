import json
import os
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from proof_learning.app import create_app
from proof_learning.models import ProviderError, Review
from proof_learning.provider import ResponsesProvider
from tests.helpers import Harness


PASS = {"verdict": "pass", "summary": "valid", "first_gap": "", "valid_steps": [],
        "dimensions": ["proof_construction"], "methods": ["definition"]}


class ProviderTests(unittest.TestCase):
    def provider(self, handler):
        client = httpx.Client(transport=httpx.MockTransport(handler))
        self.addCleanup(client.close)
        return ResponsesProvider("fake-test-key", "test-model", client)

    def call(self, provider):
        return provider.complete("proof_reviewer", "Review independently.", {"answer": "sample"}, Review)

    def test_responses_request_and_structured_response(self):
        captured = []
        def handler(request):
            captured.append(json.loads(request.content))
            return httpx.Response(200, json={"status": "completed", "output": [
                {"type": "reasoning", "summary": []},
                {"type": "message", "content": [{"type": "output_text", "text": json.dumps(PASS)}]}],
                "usage": {"input_tokens": 13, "output_tokens": 21}})
        result, usage = self.call(self.provider(handler))
        self.assertEqual(result.verdict, "pass")
        self.assertFalse(captured[0]["store"])
        self.assertEqual(captured[0]["text"]["format"]["type"], "json_schema")
        self.assertTrue(captured[0]["text"]["format"]["strict"])
        self.assertFalse(captured[0]["text"]["format"]["schema"]["additionalProperties"])
        self.assertEqual(usage["output_tokens"], 21)

    def test_incomplete_refusal_invalid_json_and_bad_shape_are_fail_closed(self):
        outputs = [
            {"status": "incomplete", "output": []},
            {"status": "completed", "output": [{"type": "message", "content": [{"type": "refusal", "refusal": "No"}]}]},
            {"status": "completed", "output": [{"type": "message", "content": [{"type": "output_text", "text": "not JSON"}]}]},
            {"status": "completed", "output": [{"type": "message", "content": [{"type": "output_text", "text": '{"verdict":"pass"}'}]}]},
            {"status": "completed", "output": ["wrong shape"]},
            [],
        ]
        for body in outputs:
            with self.subTest(body=body):
                with self.assertRaises(ProviderError):
                    self.call(self.provider(lambda request: httpx.Response(200, json=body)))

    def test_http_failure_does_not_echo_sensitive_provider_body(self):
        provider = self.provider(lambda request: httpx.Response(401, text="SECRET_RESPONSE_BODY"))
        with self.assertRaises(ProviderError) as caught:
            self.call(provider)
        self.assertNotIn("SECRET_RESPONSE_BODY", str(caught.exception))
        self.assertNotIn("fake-test-key", str(caught.exception))

    def test_timeout_becomes_safe_provider_error(self):
        def handler(request):
            raise httpx.ReadTimeout("sensitive internal detail", request=request)
        with self.assertRaises(ProviderError) as caught:
            self.call(self.provider(handler))
        self.assertNotIn("sensitive", str(caught.exception))

    def test_live_configuration_fails_explicitly_without_credentials(self):
        with patch.dict(os.environ, {"PROOF_MODE": "live", "OPENAI_API_KEY": "", "OPENAI_MODEL": ""}):
            with self.assertRaises(ValueError):
                create_app()


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.h = Harness()
        self.client = TestClient(create_app(self.h.controller))
        self.addCleanup(self.h.close)
        self.addCleanup(self.client.close)

    def test_local_app_serves_ui_and_static_assets(self):
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get("/static/app.js").status_code, 200)
        self.assertEqual(self.client.get("/static/styles.css").status_code, 200)
        self.assertEqual(self.client.get("/api/config").json()["mode"], "demo")

    def test_hidden_source_and_env_not_served(self):
        for path in ("/.env", "/curriculum.py", "/static/../curriculum.py", "/data/learning.db"):
            self.assertEqual(self.client.get(path).status_code, 404)

    def test_end_to_end_create_submit_export_resume(self):
        response = self.client.post("/api/sessions", json={"scope": ["divisibility"]})
        self.assertEqual(response.status_code, 201)
        state = response.json()
        result = self.client.post(f"/api/sessions/{state['id']}/commands", json={
            "version": 0, "request_id": "api-submit-1", "action": "submit", "answer": "original proof"})
        self.assertEqual(result.status_code, 200)
        recovered = self.client.get(f"/api/sessions/{state['id']}")
        self.assertEqual(recovered.json(), result.json())
        self.assertEqual(recovered.headers["cache-control"], "no-store")
        exported = self.client.get(f"/api/sessions/{state['id']}/export").json()
        self.assertEqual(exported["record"]["active"]["attempts"][0]["answer"], "original proof")
        self.assertEqual(len(exported["events"]), 2)

    def test_client_cannot_forge_grade_or_help_level(self):
        for extra in ({"verdict": "pass"}, {"hint_level": 0}, {"independent_eligible": True}):
            result = self.client.post(f"/api/sessions/{self.h.state['id']}/commands", json={
                "version": 0, "request_id": "forged-command", "action": "submit", "answer": "proof", **extra})
            self.assertEqual(result.status_code, 422)

    def test_cross_origin_write_and_untrusted_host_rejected(self):
        result = self.client.post("/api/sessions", json={"scope": ["divisibility"]}, headers={"Origin": "https://unrelated.example"})
        self.assertEqual(result.status_code, 403)
        self.assertEqual(self.client.get("/api/config", headers={"Host": "unrelated.example"}).status_code, 400)

    def test_unknown_record_is_404(self):
        self.assertEqual(self.client.get("/api/sessions/not-found").status_code, 404)


if __name__ == "__main__":
    unittest.main()
