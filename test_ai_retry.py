"""Retry and timeout behaviour of the Groq (OpenAI-compatible) AI client."""

import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import ai_service


class ProviderFailure(Exception):
    def __init__(self, code=503, status="UNAVAILABLE", message="raw provider detail API_KEY=gsk_FAKE123"):
        self.code = code
        self.status = status
        self.message = message
        super().__init__(message)


class FakeMessage:
    def __init__(self, content):
        self.content = content
        self.tool_calls = None


class FakeDelta:
    def __init__(self, content):
        self.content = content


class FakeChoice:
    def __init__(self, message=None, delta=None):
        self.message = message
        self.delta = delta


class FakeResponse:
    def __init__(self, choices):
        self.choices = choices


class FakeCompletions:
    """Scripted chat.completions.create: outcomes are Exceptions, strings, or lists of stream chunks."""

    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = 0

    def create(self, **kwargs):
        self.calls += 1
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        if kwargs.get("stream"):
            return iter([FakeResponse([FakeChoice(delta=FakeDelta(text))]) for text in outcome])
        return FakeResponse([FakeChoice(message=FakeMessage(outcome))])


def fake_client(outcomes):
    completions = FakeCompletions(outcomes)
    client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    return client, completions


class AIRetryTests(unittest.TestCase):
    def test_unary_retries_transient_failure_then_succeeds(self):
        client, completions = fake_client([ProviderFailure(), "Recovered answer"])
        with patch.object(ai_service, "_get_client", return_value=client), \
             patch.object(ai_service.time, "sleep") as sleep, \
             patch.object(ai_service.logger, "warning"):
            answer = ai_service.answer_question("question", {})
        self.assertEqual(answer, "Recovered answer")
        self.assertEqual(completions.calls, 2)
        self.assertEqual(sleep.call_count, 1)

    def test_unary_repeated_failure_is_bounded_and_friendly(self):
        client, completions = fake_client([ProviderFailure() for _ in range(ai_service._MAX_ATTEMPTS)])
        with patch.object(ai_service, "_get_client", return_value=client), \
             patch.object(ai_service.time, "sleep") as sleep, \
             patch.object(ai_service.logger, "warning"), \
             patch.object(ai_service.logger, "exception"):
            with self.assertRaises(ai_service.AIServiceError) as ctx:
                ai_service.answer_question("question", {})
        self.assertEqual(completions.calls, ai_service._MAX_ATTEMPTS)
        self.assertEqual(sleep.call_count, ai_service._MAX_ATTEMPTS - 1)
        self.assertIn("temporarily busy", str(ctx.exception))
        self.assertNotIn("raw provider detail", str(ctx.exception))
        self.assertNotIn("gsk_FAKE123", str(ctx.exception))
        self.assertNotIn("503", str(ctx.exception))

    def test_retryable_classification_by_code_and_status(self):
        self.assertTrue(ai_service._is_retryable(ProviderFailure(code=503, status="")))
        self.assertTrue(ai_service._is_retryable(ProviderFailure(code=None, status="RESOURCE_EXHAUSTED")))
        self.assertTrue(ai_service._is_retryable(TimeoutError()))
        self.assertFalse(ai_service._is_retryable(ProviderFailure(code=400, status="INVALID_ARGUMENT")))

    def test_unary_non_retryable_error_is_not_retried(self):
        client, completions = fake_client([ProviderFailure(code=400, status="INVALID_ARGUMENT")])
        with patch.object(ai_service, "_get_client", return_value=client), \
             patch.object(ai_service.time, "sleep") as sleep, \
             patch.object(ai_service.logger, "exception"):
            with self.assertRaises(ai_service.AIServiceError) as ctx:
                ai_service.answer_question("question", {})
        self.assertEqual(completions.calls, 1)
        self.assertEqual(sleep.call_count, 0)
        self.assertNotIn("raw provider detail", str(ctx.exception))

    def test_stream_retries_before_any_output(self):
        client, completions = fake_client([ProviderFailure(), ["Hello ", "world"]])
        with patch.object(ai_service, "_get_client", return_value=client), \
             patch.object(ai_service.time, "sleep") as sleep, \
             patch.object(ai_service.logger, "warning"):
            output = list(ai_service.stream_answer_question("question", {}))
        self.assertEqual(output, ["Hello ", "world"])
        self.assertEqual(completions.calls, 2)
        self.assertEqual(sleep.call_count, 1)

    def test_stream_does_not_retry_after_partial_output(self):
        def failing_stream():
            yield FakeResponse([FakeChoice(delta=FakeDelta("Partial answer"))])
            raise ProviderFailure()

        client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **k: failing_stream())))
        output = []
        with patch.object(ai_service, "_get_client", return_value=client), \
             patch.object(ai_service.time, "sleep"), \
             patch.object(ai_service.logger, "exception"):
            with self.assertRaises(ai_service.AIServiceError) as ctx:
                for chunk in ai_service.stream_answer_question("question", {}):
                    output.append(chunk)
        self.assertEqual(output, ["Partial answer"])
        self.assertIn("temporarily busy", str(ctx.exception))
        self.assertNotIn("gsk_FAKE123", str(ctx.exception))

    def test_stream_success_keeps_incremental_chunks(self):
        client, completions = fake_client([["A", "B"]])
        with patch.object(ai_service, "_get_client", return_value=client), \
             patch.object(ai_service.time, "sleep") as sleep:
            output = list(ai_service.stream_answer_question("question", {}))
        self.assertEqual(output, ["A", "B"])
        self.assertEqual(completions.calls, 1)
        self.assertEqual(sleep.call_count, 0)

    def test_retry_delay_is_exponential_capped_and_jittered(self):
        for attempt in range(8):
            ceiling = min(ai_service._MAX_RETRY_DELAY, ai_service._BASE_RETRY_DELAY * (2 ** attempt))
            delay = ai_service._retry_delay(attempt)
            self.assertGreaterEqual(delay, ceiling / 2)
            self.assertLessEqual(delay, ceiling)

    def test_groq_client_uses_configured_timeout(self):
        with patch.dict(os.environ, {"GROQ_API_KEY": "test-key", "GROQ_TIMEOUT_MS": "2500"}, clear=False), \
             patch("openai.OpenAI") as client:
            ai_service._get_client()
            self.assertEqual(ai_service._timeout_ms(), 2500)
        self.assertEqual(client.call_args.kwargs["timeout"], 2.5)

        with patch.dict(os.environ, {"GROQ_TIMEOUT_MS": "not-a-number"}, clear=False):
            self.assertEqual(ai_service._timeout_ms(), 60000)


if __name__ == "__main__":
    unittest.main()


class ProviderErrorCodeTests(unittest.TestCase):
    """OpenAI SDK errors carry a text `code` and the HTTP status in `status_code`."""

    def _openai_style_error(self, status_code: int, code: str) -> Exception:
        error = Exception("provider error")
        error.code = code
        error.status_code = status_code
        error.response = SimpleNamespace(status_code=status_code)
        return error

    def test_rate_limit_with_text_code_is_reported_as_rate_limit(self):
        error = self._openai_style_error(429, "rate_limit_exceeded")
        self.assertEqual(ai_service._exception_code(error), 429)
        self.assertIn("too many requests", ai_service._friendly_provider_message(error))

    def test_auth_failure_with_text_code_is_reported_as_configuration(self):
        error = self._openai_style_error(401, "invalid_api_key")
        self.assertIn("not configured correctly", ai_service._friendly_provider_message(error))

    def test_numeric_code_still_works(self):
        error = Exception("x")
        error.code = 503
        self.assertEqual(ai_service._exception_code(error), 503)
