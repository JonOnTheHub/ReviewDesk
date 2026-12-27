from typing import Any

import psycopg
import pytest

from reviewdesk.llm.client import LlmRateLimited
from reviewdesk.migrate import apply_migrations
from reviewdesk.notify import NotifyError
from reviewdesk.worker import process_one, run_worker
from tests.test_schema_integration import insert_hotel
from tests.test_worker_integration import FLAGGED, FakeClient, add_review

pytestmark = pytest.mark.integration

Conn = psycopg.Connection[dict[str, Any]]


class FakeNotifier:
    def __init__(self, failures: int = 0) -> None:
        self.failures = failures
        self.sent: list[tuple[str, str]] = []

    def send(self, chat_id: str, text: str) -> None:
        if self.failures > 0:
            self.failures -= 1
            raise NotifyError("boom")
        self.sent.append((chat_id, text))


def alert_row(conn: Conn) -> dict[str, Any]:
    return conn.execute("SELECT status, attempts, last_error, sent_at FROM alerts").fetchone()


def send_job(conn: Conn) -> dict[str, Any]:
    return conn.execute("SELECT status, attempts FROM jobs WHERE kind = 'send_alert'").fetchone()


def test_alert_is_sent_and_marked(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    add_review(pg_conn, insert_hotel(pg_conn), "r1", "A cockroach on my pillow")
    notifier = FakeNotifier()
    assert process_one(pg_conn, None, "m", notifier=notifier, default_chat_id="chat-1") == "done"
    assert len(notifier.sent) == 1
    chat_id, text = notifier.sent[0]
    assert chat_id == "chat-1"
    assert "SAFETY ALERT: Demo Hotel" in text
    assert "Hygiene / pests" in text
    assert "A cockroach on my pillow" in text
    row = alert_row(pg_conn)
    assert row["status"] == "sent"
    assert row["sent_at"] is not None
    assert row["attempts"] == 1
    assert send_job(pg_conn)["status"] == "succeeded"
    assert process_one(pg_conn, None, "m", notifier=notifier, default_chat_id="chat-1") == "idle"


def test_hotel_chat_id_overrides_the_default(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    hotel = insert_hotel(pg_conn)
    pg_conn.execute("UPDATE hotels SET telegram_chat_id = 'hotel-chat' WHERE id = %s", (hotel,))
    add_review(pg_conn, hotel, "r1", "A cockroach on my pillow")
    notifier = FakeNotifier()
    process_one(pg_conn, None, "m", notifier=notifier, default_chat_id="chat-1")
    assert notifier.sent[0][0] == "hotel-chat"


def test_send_failures_retry_then_mark_the_alert_failed(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    add_review(pg_conn, insert_hotel(pg_conn), "r1", "A cockroach on my pillow")
    pg_conn.execute("UPDATE jobs SET max_attempts = 2 WHERE kind = 'send_alert'")
    notifier = FakeNotifier(failures=2)
    assert process_one(pg_conn, None, "m", notifier=notifier) == "retry"
    row = alert_row(pg_conn)
    assert (row["status"], row["attempts"], row["last_error"]) == ("pending", 1, "boom")
    pg_conn.execute("UPDATE jobs SET run_at = now()")
    assert process_one(pg_conn, None, "m", notifier=notifier) == "failed"
    row = alert_row(pg_conn)
    assert (row["status"], row["attempts"]) == ("failed", 2)
    assert send_job(pg_conn)["status"] == "failed"
    assert notifier.sent == []


def test_alerts_are_sent_before_extractions_and_without_an_llm_client(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    hotel = insert_hotel(pg_conn)
    add_review(pg_conn, hotel, "r1", "A cockroach on my pillow")
    add_review(pg_conn, hotel, "r2", "Lovely staff and a quiet room")
    notifier = FakeNotifier()
    client = FakeClient([FLAGGED])
    assert process_one(pg_conn, client, "m", notifier=notifier) == "done"
    assert len(notifier.sent) == 1
    assert client.calls == 0
    only_alerts = FakeNotifier()
    assert process_one(pg_conn, None, "m", notifier=only_alerts) == "idle"
    queued = pg_conn.execute(
        "SELECT count(*) AS n FROM jobs WHERE kind = 'extract_review' AND status = 'queued'"
    ).fetchone()
    assert queued["n"] == 2


def test_already_sent_alerts_are_not_sent_again(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    add_review(pg_conn, insert_hotel(pg_conn), "r1", "A cockroach on my pillow")
    pg_conn.execute("UPDATE alerts SET status = 'sent', sent_at = now()")
    notifier = FakeNotifier()
    assert process_one(pg_conn, None, "m", notifier=notifier) == "done"
    assert notifier.sent == []


def test_alerts_are_still_sent_during_a_rate_limit_pause(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    hotel = insert_hotel(pg_conn)
    add_review(pg_conn, hotel, "r1", "Lovely staff and a quiet room")
    notifier = FakeNotifier()
    sleeps: list[float] = []
    sent_after: list[float] = []

    def sleep(seconds: float) -> None:
        if not sleeps:
            add_review(pg_conn, hotel, "r2", "Strong smell of gas in the corridor")
            pg_conn.commit()
        elif notifier.sent and not sent_after:
            sent_after.append(sum(sleeps))
        sleeps.append(seconds)

    client = FakeClient([LlmRateLimited(7200.0), FLAGGED])
    run_worker(pg_conn, client, "m", notifier=notifier, stop_when_idle=True, sleep=sleep)
    assert len(notifier.sent) == 1
    assert sent_after[0] < 10.0
