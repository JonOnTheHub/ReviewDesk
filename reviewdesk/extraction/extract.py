import json
from typing import Any, Protocol

from pydantic import ValidationError

from reviewdesk.extraction.prompt import build_messages
from reviewdesk.extraction.schema import Extraction
from reviewdesk.llm.client import LlmResult


class ExtractionInvalid(Exception):
    """The model's output stayed invalid after the repair attempts."""


class ChatClient(Protocol):
    def chat_json(
        self,
        *,
        model: str,
        messages: list[dict[str, str]],
        schema: dict[str, Any],
        schema_name: str = "response",
    ) -> LlmResult: ...


def describe_error(exc: json.JSONDecodeError | ValidationError) -> str:
    if isinstance(exc, json.JSONDecodeError):
        return "not valid JSON"
    parts: list[str] = []
    for item in exc.errors():
        location = ".".join(str(part) for part in item["loc"]) or "(root)"
        parts.append(f"{location}: {item['msg']}")
    return "; ".join(parts)


def extract_review(
    client: ChatClient, model: str, text: str, *, max_repairs: int = 1
) -> Extraction:
    messages = build_messages(text)
    schema = Extraction.model_json_schema()
    last_error = ""
    for _ in range(max_repairs + 1):
        result = client.chat_json(
            model=model, messages=messages, schema=schema, schema_name="extraction"
        )
        try:
            return Extraction.model_validate(json.loads(result.content))
        except (json.JSONDecodeError, ValidationError) as exc:
            last_error = describe_error(exc)
            messages = [
                *messages,
                {"role": "assistant", "content": result.content},
                {
                    "role": "user",
                    "content": (
                        f"Your reply was invalid: {last_error}. "
                        "Reply again with only the corrected JSON object."
                    ),
                },
            ]
    raise ExtractionInvalid(last_error)
