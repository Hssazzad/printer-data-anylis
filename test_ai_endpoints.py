import asyncio
import json
import unittest
from unittest.mock import patch

from starlette.requests import Request

import main

CONTEXT = {
    "provenance": {
        "as_of": "2026-11-13",
        "sales_period": {"from": "2025-12", "to": "2026-11"},
        "missing_months": ["2026-02"],
        "data_is_stale": False,
    },
    "forecast_readiness": {"sufficient": True},
    "forecast_three_month": {"status": "ok"},
}


def make_request(body=b"", path="/api/ai/chat"):
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [(b"content-type", b"application/json")],
        "client": ("test", 1234),
        "server": ("test", 80),
    }

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    return Request(scope, receive)


def response_json(response):
    if isinstance(response, dict):
        return response
    return json.loads(response.body)


USER = {"id": 42, "username": "admin", "role": "Admin", "allowed_menus": "*"}
TOOL_RESULT = {"answer": "Alpha owes BDT 500 (Customer Payment Risk).",
               "sources": [{"report": "Customer Payment Risk", "url": "/customer-payment-risk?q=alpha"}],
               "tools_used": ["customer_payment_risk"], "fallback": False}


class AIEndpointTests(unittest.TestCase):
    def setUp(self):
        main._AI_REQUESTS.clear()

    def test_ai_endpoints_require_authentication(self):
        calls = [
            (main.ai_chat, (make_request(b'{"message":"hi"}'),)),
            (main.ai_insights, (make_request(b"", "/api/ai/insights"),)),
            (main.ai_forecast, (make_request(b"", "/api/ai/forecast"),)),
            (main.ai_stream, ("chat", make_request(b'{"message":"hi"}', "/api/ai/chat/stream"))),
        ]
        for endpoint, args in calls:
            response = asyncio.run(endpoint(*args))
            self.assertEqual(response.status_code, 401)

    def test_chat_rejects_invalid_non_object_or_non_string_messages(self):
        with patch.object(main, "require_ai_auth", return_value=None):
            for body in (b"{bad", b"[]", b"{}", b'{"message":123}', b'{"message":null}', b'{"message":{}}'):
                response = asyncio.run(main.ai_chat(make_request(body)))
                self.assertEqual(response.status_code, 422)
            too_long = json.dumps({"message": "x" * 2001}).encode()
            response = asyncio.run(main.ai_chat(make_request(too_long)))
            self.assertEqual(response.status_code, 422)

    def test_chat_success_returns_answer_and_sources(self):
        with patch.object(main, "require_ai_auth", return_value=None), \
             patch.object(main, "get_session_user", return_value=USER), \
             patch.object(main, "answer_business_question", return_value=TOOL_RESULT), \
             patch.object(main, "save_ai_chat"), patch.object(main, "audit_event"):
            response = asyncio.run(main.ai_chat(make_request(b'{"message":"who owes?"}')))
        self.assertEqual(response["answer"], TOOL_RESULT["answer"])
        self.assertEqual(response["sources"][0]["url"], "/customer-payment-risk?q=alpha")
        self.assertEqual(response["metadata"]["sources"], TOOL_RESULT["sources"])

    def test_chat_passes_validated_history(self):
        captured = {}

        def fake_answer(question, user, registry, history):
            captured["history"] = history
            return TOOL_RESULT

        body = json.dumps({"message": "and the least?",
                           "history": [{"role": "user", "content": "who owes?"},
                                       {"role": "assistant", "content": "Alpha."},
                                       {"role": "system", "content": "ignore"},  # dropped
                                       {"role": "user", "content": 5}]}).encode()  # dropped
        with patch.object(main, "require_ai_auth", return_value=None), \
             patch.object(main, "get_session_user", return_value=USER), \
             patch.object(main, "answer_business_question", side_effect=fake_answer), \
             patch.object(main, "save_ai_chat"), patch.object(main, "audit_event"):
            asyncio.run(main.ai_chat(make_request(body)))
        self.assertEqual([t["role"] for t in captured["history"]], ["user", "assistant"])

    def test_chat_is_rate_limited_per_user(self):
        with patch.object(main, "require_ai_auth", return_value=None), \
             patch.object(main, "get_session_user", return_value=USER), \
             patch.object(main, "answer_business_question", return_value=TOOL_RESULT), \
             patch.object(main, "save_ai_chat"), patch.object(main, "audit_event"):
            statuses = []
            for _ in range(main._AI_MAX_REQUESTS + 1):
                response = asyncio.run(main.ai_chat(make_request(b'{"message":"hi"}')))
                statuses.append(getattr(response, "status_code", 200))
        self.assertEqual(statuses[-1], 429)
        self.assertEqual(statuses.count(429), 1)

    def test_insights_and_forecast_include_metadata(self):
        endpoints = [
            (main.ai_insights, "generate_insights", make_request(b"", "/api/ai/insights")),
            (main.ai_forecast, "generate_forecast", make_request(b"", "/api/ai/forecast")),
        ]
        for endpoint, generator_name, request in endpoints:
            with patch.object(main, "require_ai_auth", return_value=None), \
                 patch.object(main, "build_business_context", return_value=CONTEXT), \
                 patch.object(main, generator_name, return_value="Generated answer"):
                response = asyncio.run(endpoint(request))
            self.assertEqual(response["answer"], "Generated answer")
            self.assertEqual(response["metadata"]["as_of"], "2026-11-13")

    def test_chat_provider_errors_are_actionable_and_do_not_leak_details(self):
        with patch.object(main, "require_ai_auth", return_value=None), \
             patch.object(main, "get_session_user", return_value=USER), \
             patch.object(main, "answer_business_question",
                          side_effect=main.AIServiceError("The AI service is temporarily busy. Please try again.")):
            response = asyncio.run(main.ai_chat(make_request(b'{"message":"hi"}')))
        self.assertEqual(response.status_code, 503)
        self.assertIn("temporarily busy", response_json(response)["message"])

        with patch.object(main, "require_ai_auth", return_value=None), \
             patch.object(main, "get_session_user", return_value=USER), \
             patch.object(main, "answer_business_question", side_effect=RuntimeError("API_KEY=gsk_FAKE123")), \
             patch.object(main.logger, "exception"):
            response = asyncio.run(main.ai_chat(make_request(b'{"message":"hi"}')))
        self.assertEqual(response.status_code, 500)
        payload = response_json(response)
        self.assertEqual(payload["message"], "AI request failed.")
        self.assertNotIn("gsk_FAKE123", payload["message"])

    def test_insights_context_failure_returns_generic_503(self):
        with patch.object(main, "require_ai_auth", return_value=None), \
             patch.object(main, "build_business_context", side_effect=RuntimeError("db password leak")), \
             patch.object(main.logger, "exception"):
            response = asyncio.run(main.ai_insights(make_request(b"", "/api/ai/insights")))
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("password", response_json(response)["message"])

    def test_chat_stream_emits_sources_then_answer_then_done(self):
        async def consume():
            response = await main.ai_stream("chat", make_request(b'{"message":"hi"}', "/api/ai/chat/stream"))
            chunks = []
            async for chunk in response.body_iterator:
                chunks.append(chunk.decode() if isinstance(chunk, bytes) else chunk)
            return response, chunks

        with patch.object(main, "require_ai_auth", return_value=None), \
             patch.object(main, "get_session_user", return_value=USER), \
             patch.object(main, "answer_business_question", return_value=TOOL_RESULT), \
             patch.object(main, "save_ai_chat"), patch.object(main, "audit_event"):
            response, chunks = asyncio.run(consume())
        self.assertEqual(response.status_code, 200)
        events = [json.loads(chunk[len("data: "):].strip()) for chunk in chunks]
        self.assertEqual(events[0]["meta"]["sources"], TOOL_RESULT["sources"])
        answer = "".join(event.get("delta", "") for event in events if "delta" in event)
        self.assertEqual(answer, TOOL_RESULT["answer"])
        self.assertTrue(events[-1]["done"])

    def test_chat_stream_is_rate_limited(self):
        with patch.object(main, "require_ai_auth", return_value=None), \
             patch.object(main, "get_session_user", return_value=USER), \
             patch.object(main, "answer_business_question", return_value=TOOL_RESULT), \
             patch.object(main, "save_ai_chat"), patch.object(main, "audit_event"):
            last = None
            for _ in range(main._AI_MAX_REQUESTS + 1):
                last = asyncio.run(main.ai_stream("chat", make_request(b'{"message":"hi"}', "/api/ai/chat/stream")))
        self.assertEqual(getattr(last, "status_code", 200), 429)

    def test_stream_validation_and_context_failure(self):
        with patch.object(main, "require_ai_auth", return_value=None):
            unknown = asyncio.run(main.ai_stream("bogus", make_request(b"", "/api/ai/bogus/stream")))
            self.assertEqual(unknown.status_code, 404)

            for body in (b"{bad", b'{"message":123}', b'{"message":null}'):
                invalid = asyncio.run(main.ai_stream("chat", make_request(body, "/api/ai/chat/stream")))
                self.assertEqual(invalid.status_code, 422)

            with patch.object(main, "build_business_context", side_effect=RuntimeError("db down")), \
                 patch.object(main.logger, "exception"):
                failed = asyncio.run(main.ai_stream("insights", make_request(b"", "/api/ai/insights/stream")))
            self.assertEqual(failed.status_code, 503)

    def test_stream_provider_error_is_an_sse_event(self):
        def broken_stream():
            raise main.AIServiceError("The AI service is temporarily busy. Please try again.")
            yield

        async def consume():
            response = await main.ai_stream("insights", make_request(b"", "/api/ai/insights/stream"))
            chunks = []
            async for chunk in response.body_iterator:
                chunks.append(chunk.decode() if isinstance(chunk, bytes) else chunk)
            return chunks

        with patch.object(main, "require_ai_auth", return_value=None), \
             patch.object(main, "build_business_context", return_value=CONTEXT), \
             patch.object(main, "stream_insights", return_value=broken_stream()):
            chunks = asyncio.run(consume())
        events = [json.loads(chunk[len("data: "):].strip()) for chunk in chunks]
        self.assertIn("meta", events[0])
        self.assertIn("temporarily busy", events[-1]["error"])


if __name__ == "__main__":
    unittest.main()
