from types import SimpleNamespace
from typing import Any

import groq
import httpx
import pytest

from reviewdesk.llm.client import CallRecord, GroqClient, LlmError, LlmRateLimited

REQUEST = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
MESSAGES = [{"role": "user", "content": "hi"}]
SCHEMA: dict[str, Any] = {
    "title": "T",
    "type": "object",
    "properties": {"x": {"title": "X", "type": "integer", "minimum": 1, "maximum": 5}},
    "required": ["x"],
    "additionalProperties": False,
}


def reply(content: str = '{"ok": true}') -> SimpleNamespace:
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
        usage=SimpleNamespace(prompt_tokens=100, completion_tokens=40),
    )


def status_error(
    cls: type[groq.APIStatusError], status: int, retry_after: str | None = None
) -> groq.APIStatusError:
    headers = {"retry-after": retry_after} if retry_after else {}
    response = httpx.Response(status, headers=headers, request=REQUEST)
    return cls("boom", response=response, body=None)


class FakeTime:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


class FakeSdk:
    def __init__(self, outcomes: list[Any]) -> None:
        self.outcomes = list(outcomes)
        self.calls: list[dict[str, Any]] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def make(sdk: FakeSdk, fake_time: FakeTime, **kwargs: Any) -> GroqClient:
    return GroqClient("key", sdk=sdk, clock=fake_time.clock, sleep=fake_time.sleep, **kwargs)


def test_strict_request_and_result() -> None:
    sdk, t = FakeSdk([reply('{"a":1}')]), FakeTime()
    result = make(sdk, t).chat_json(model="openai/gpt-oss-20b", messages=MESSAGES, schema=SCHEMA)
    assert result.content == '{"a":1}'
    assert result.mode == "strict"
    assert result.prompt_tokens == 100
    assert result.completion_tokens == 40
    call = sdk.calls[0]
    assert call["temperature"] == 0
    assert call["reasoning_effort"] == "low"
    response_format = call["response_format"]
    assert response_format["type"] == "json_schema"
    assert response_format["json_schema"]["strict"] is True
    sent = response_format["json_schema"]["schema"]
    assert "title" not in sent
    assert "minimum" not in sent["properties"]["x"]
    assert sent["required"] == ["x"]
    assert sent["additionalProperties"] is False


def test_strict_rejected_falls_back_and_is_remembered() -> None:
    sdk = FakeSdk([status_error(groq.BadRequestError, 400), reply(), reply()])
    t = FakeTime()
    client = make(sdk, t, rpm=600)
    first = client.chat_json(model="some/other-model", messages=MESSAGES, schema=SCHEMA)
    assert first.mode == "json_object"
    assert sdk.calls[0]["response_format"]["type"] == "json_schema"
    assert sdk.calls[1]["response_format"] == {"type": "json_object"}
    assert "reasoning_effort" not in sdk.calls[0]
    second = client.chat_json(model="some/other-model", messages=MESSAGES, schema=SCHEMA)
    assert second.mode == "json_object"
    assert len(sdk.calls) == 3
    assert sdk.calls[2]["response_format"] == {"type": "json_object"}


def test_rate_limit_waits_then_succeeds() -> None:
    sdk = FakeSdk([status_error(groq.RateLimitError, 429, "2"), reply()])
    t = FakeTime()
    result = make(sdk, t, rpm=60).chat_json(model="m", messages=MESSAGES, schema=SCHEMA)
    assert result.content == '{"ok": true}'
    assert t.sleeps == [2.0]


def test_daily_limit_raises_without_waiting() -> None:
    sdk = FakeSdk([status_error(groq.RateLimitError, 429, "7200")])
    t = FakeTime()
    with pytest.raises(LlmRateLimited) as info:
        make(sdk, t).chat_json(model="m", messages=MESSAGES, schema=SCHEMA)
    assert info.value.retry_after == 7200.0
    assert t.sleeps == []


def test_connection_errors_retry_with_backoff() -> None:
    sdk = FakeSdk(
        [
            groq.APIConnectionError(request=REQUEST),
            status_error(groq.InternalServerError, 503),
            reply(),
        ]
    )
    t = FakeTime()
    result = make(sdk, t, rpm=60).chat_json(model="m", messages=MESSAGES, schema=SCHEMA)
    assert result.content == '{"ok": true}'
    assert t.sleeps == [1.0, 2.0]

    failing = FakeSdk([groq.APIConnectionError(request=REQUEST) for _ in range(3)])
    t2 = FakeTime()
    with pytest.raises(LlmError):
        make(failing, t2, rpm=60).chat_json(model="m", messages=MESSAGES, schema=SCHEMA)
    assert t2.sleeps == [1.0, 2.0]
    assert len(failing.calls) == 3


def test_min_interval_between_calls() -> None:
    sdk, t = FakeSdk([reply(), reply()]), FakeTime()
    client = make(sdk, t)
    client.chat_json(model="m", messages=MESSAGES, schema=SCHEMA)
    client.chat_json(model="m", messages=MESSAGES, schema=SCHEMA)
    assert t.sleeps == [6.0]


def test_on_call_records_every_attempt() -> None:
    records: list[CallRecord] = []
    sdk = FakeSdk([status_error(groq.RateLimitError, 429, "1"), reply()])
    t = FakeTime()
    make(sdk, t, rpm=60, on_call=records.append).chat_json(
        model="m", messages=MESSAGES, schema=SCHEMA
    )
    assert [r.outcome for r in records] == ["rate_limited", "ok"]
    assert [r.attempt for r in records] == [1, 2]
    assert records[1].prompt_tokens == 100
    assert records[1].completion_tokens == 40


def test_other_client_errors_raise_immediately() -> None:
    records: list[CallRecord] = []
    sdk = FakeSdk([status_error(groq.AuthenticationError, 401)])
    t = FakeTime()
    with pytest.raises(LlmError):
        make(sdk, t, on_call=records.append).chat_json(model="m", messages=MESSAGES, schema=SCHEMA)
    assert t.sleeps == []
    assert [r.outcome for r in records] == ["api_error"]
