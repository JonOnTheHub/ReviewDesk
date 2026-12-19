import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import groq
from groq import Groq

UNSUPPORTED_STRICT_KEYS = {
    "title",
    "default",
    "minimum",
    "maximum",
    "exclusiveMinimum",
    "exclusiveMaximum",
    "minLength",
    "maxLength",
    "pattern",
    "minItems",
    "maxItems",
}


class LlmError(Exception):
    """The LLM call failed and will not be retried."""


class LlmRateLimited(LlmError):
    def __init__(self, retry_after: float) -> None:
        super().__init__(f"rate limited, retry after {retry_after:.0f}s")
        self.retry_after = retry_after


@dataclass(frozen=True)
class LlmResult:
    content: str
    model: str
    mode: str
    latency_ms: int
    prompt_tokens: int | None
    completion_tokens: int | None


@dataclass(frozen=True)
class CallRecord:
    model: str
    outcome: str
    attempt: int
    latency_ms: int | None
    prompt_tokens: int | None
    completion_tokens: int | None
    error: str | None


def strictify(schema: Any) -> Any:
    if isinstance(schema, dict):
        return {
            key: strictify(value)
            for key, value in schema.items()
            if key not in UNSUPPORTED_STRICT_KEYS
        }
    if isinstance(schema, list):
        return [strictify(item) for item in schema]
    return schema


def retry_after_seconds(exc: groq.APIStatusError) -> float:
    try:
        return float(exc.response.headers.get("retry-after", "5"))
    except ValueError:
        return 5.0


class GroqClient:
    def __init__(
        self,
        api_key: str,
        *,
        rpm: int = 10,
        max_attempts: int = 3,
        max_wait_seconds: float = 120.0,
        on_call: Callable[[CallRecord], None] | None = None,
        sdk: Any = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._sdk = sdk if sdk is not None else Groq(api_key=api_key, max_retries=0, timeout=60.0)
        self._min_interval = 60.0 / rpm
        self._max_attempts = max_attempts
        self._max_wait_seconds = max_wait_seconds
        self._on_call = on_call
        self._clock = clock
        self._sleep = sleep
        self._last_start = float("-inf")
        self._no_strict: set[str] = set()

    def _throttle(self) -> None:
        wait = self._last_start + self._min_interval - self._clock()
        if wait > 0:
            self._sleep(wait)
        self._last_start = self._clock()

    def _request(
        self,
        model: str,
        messages: list[dict[str, str]],
        schema: dict[str, Any],
        name: str,
        mode: str,
    ) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": 0,
            "max_completion_tokens": 1024,
        }
        if "gpt-oss" in model:
            kwargs["reasoning_effort"] = "low"
        if mode == "strict":
            kwargs["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": name,
                    "strict": True,
                    "schema": strictify(schema),
                },
            }
        else:
            kwargs["response_format"] = {"type": "json_object"}
        return kwargs

    def _record(
        self,
        model: str,
        outcome: str,
        attempt: int,
        started: float,
        error: str | None = None,
        usage: Any = None,
    ) -> None:
        if self._on_call is None:
            return
        self._on_call(
            CallRecord(
                model=model,
                outcome=outcome,
                attempt=attempt,
                latency_ms=int((self._clock() - started) * 1000),
                prompt_tokens=getattr(usage, "prompt_tokens", None),
                completion_tokens=getattr(usage, "completion_tokens", None),
                error=error,
            )
        )

    def chat_json(
        self,
        *,
        model: str,
        messages: list[dict[str, str]],
        schema: dict[str, Any],
        schema_name: str = "response",
    ) -> LlmResult:
        mode = "json_object" if model in self._no_strict else "strict"
        attempt = 0
        while True:
            attempt += 1
            self._throttle()
            started = self._clock()
            try:
                response = self._sdk.chat.completions.create(
                    **self._request(model, messages, schema, schema_name, mode)
                )
            except groq.RateLimitError as exc:
                wait = retry_after_seconds(exc)
                self._record(model, "rate_limited", attempt, started, error=str(exc))
                if wait > self._max_wait_seconds or attempt >= self._max_attempts:
                    raise LlmRateLimited(wait) from exc
                self._sleep(wait)
                continue
            except groq.BadRequestError as exc:
                self._record(model, "api_error", attempt, started, error=str(exc))
                if mode == "strict":
                    self._no_strict.add(model)
                    mode = "json_object"
                    attempt -= 1
                    continue
                raise LlmError(f"bad request: {exc}") from exc
            except (groq.APIConnectionError, groq.InternalServerError) as exc:
                self._record(model, "api_error", attempt, started, error=str(exc))
                if attempt >= self._max_attempts:
                    raise LlmError(f"LLM unavailable: {exc}") from exc
                self._sleep(float(2 ** (attempt - 1)))
                continue
            except groq.APIStatusError as exc:
                self._record(model, "api_error", attempt, started, error=str(exc))
                raise LlmError(f"LLM request failed: {exc}") from exc
            content = response.choices[0].message.content
            usage = getattr(response, "usage", None)
            if not content:
                self._record(
                    model, "api_error", attempt, started, error="empty response", usage=usage
                )
                raise LlmError("empty response")
            self._record(model, "ok", attempt, started, usage=usage)
            return LlmResult(
                content=content,
                model=model,
                mode=mode,
                latency_ms=int((self._clock() - started) * 1000),
                prompt_tokens=getattr(usage, "prompt_tokens", None),
                completion_tokens=getattr(usage, "completion_tokens", None),
            )
