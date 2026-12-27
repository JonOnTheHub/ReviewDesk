import json
from datetime import UTC, datetime

import httpx
import pytest

from reviewdesk.alert_sender import build_alert_message
from reviewdesk.notify import MAX_MESSAGE_CHARS, NotifyError, TelegramNotifier

TOKEN = "123456:SECRET-TOKEN"


def notifier(handler: httpx.MockTransport) -> TelegramNotifier:
    return TelegramNotifier(TOKEN, transport=handler)


def test_send_posts_plain_text_to_the_bot_api() -> None:
    seen: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"ok": True})

    notifier(httpx.MockTransport(respond)).send("42", "Cockroach *in* _room_ [1]")
    assert len(seen) == 1
    assert seen[0].url.path == f"/bot{TOKEN}/sendMessage"
    body = json.loads(seen[0].content)
    assert body["chat_id"] == "42"
    assert body["text"] == "Cockroach *in* _room_ [1]"
    assert "parse_mode" not in body


def test_long_text_is_truncated() -> None:
    sent: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content)["text"])
        return httpx.Response(200, json={"ok": True})

    notifier(httpx.MockTransport(respond)).send("42", "x" * 5000)
    assert len(sent[0]) == MAX_MESSAGE_CHARS


def test_api_errors_become_notify_errors_without_the_token() -> None:
    def unauthorized(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"ok": False, "description": "Unauthorized"})

    with pytest.raises(NotifyError) as info:
        notifier(httpx.MockTransport(unauthorized)).send("42", "hi")
    assert "401" in str(info.value)
    assert "Unauthorized" in str(info.value)
    assert TOKEN not in str(info.value)
    assert info.value.retry_after is None

    def flood(request: httpx.Request) -> httpx.Response:
        body = {"ok": False, "description": "Too Many Requests", "parameters": {"retry_after": 5}}
        return httpx.Response(429, json=body)

    with pytest.raises(NotifyError) as limited:
        notifier(httpx.MockTransport(flood)).send("42", "hi")
    assert limited.value.retry_after == 5.0


def test_network_errors_become_notify_errors_without_the_token() -> None:
    def broken(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    with pytest.raises(NotifyError) as info:
        notifier(httpx.MockTransport(broken)).send("42", "hi")
    assert "ConnectError" in str(info.value)
    assert TOKEN not in str(info.value)


def test_alert_message_format() -> None:
    reviewed = datetime(2026, 12, 21, 9, 30, tzinfo=UTC)
    full = build_alert_message(
        hotel_name="Demo Hotel",
        category="hygiene",
        reason="both",
        body="A cockroach\ncrawled over my pillow",
        reviewed_at=reviewed,
        source="csv",
        severity=4,
        summary="A cockroach was on the pillow.",
    )
    assert full.splitlines() == [
        "SAFETY ALERT: Demo Hotel",
        "Type: Hygiene / pests",
        "Severity: 4/5",
        "Review (csv, 2026-12-21):",
        '"A cockroach crawled over my pillow"',
        "Summary: A cockroach was on the pillow.",
        "Detected by: AI + keywords",
    ]
    bare = build_alert_message(
        hotel_name="Demo Hotel",
        category="fire_electrical",
        reason="lexicon",
        body="gas " * 200,
        reviewed_at=reviewed,
        source="booking",
        severity=None,
        summary=None,
    )
    lines = bare.splitlines()
    assert "Severity" not in bare
    assert "Summary" not in bare
    assert lines[1] == "Type: Fire / electrical / gas"
    assert lines[3].endswith('..."')
    assert len(lines[3]) <= 310
    assert lines[-1] == "Detected by: keywords"
