from datetime import UTC, datetime
from typing import Any

import psycopg
import pytest

from reviewdesk.migrate import apply_migrations
from reviewdesk.weekly import enqueue_due_briefs
from reviewdesk.worker import process_one
from tests.test_alert_sender_integration import FakeNotifier
from tests.test_schema_integration import insert_hotel
from tests.test_worker_integration import FLAGGED, FakeClient, add_review

pytestmark = pytest.mark.integration

Conn = psycopg.Connection[dict[str, Any]]

# add_review dates reviews Tuesday 2026-12-01, so their brief is due Monday 2026-12-07.
DUE = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)


def hotel_with_review(conn: Conn) -> Any:
    apply_migrations(conn)
    hotel = insert_hotel(conn)
    add_review(conn, hotel, "r1", "Lovely staff and a quiet room")
    return hotel


def test_brief_is_queued_once_from_monday_8am_local(pg_conn: Conn) -> None:
    hotel = hotel_with_review(pg_conn)
    pg_conn.execute("UPDATE hotels SET timezone = 'Africa/Lagos' WHERE id = %s", (hotel,))
    assert enqueue_due_briefs(pg_conn, datetime(2026, 12, 7, 6, 30, tzinfo=UTC)) == 0
    assert enqueue_due_briefs(pg_conn, datetime(2026, 12, 7, 7, 30, tzinfo=UTC)) == 1
    assert enqueue_due_briefs(pg_conn, DUE) == 0


def test_brief_is_saved_and_a_failed_send_is_retried(pg_conn: Conn) -> None:
    hotel_with_review(pg_conn)
    assert enqueue_due_briefs(pg_conn, DUE) == 1
    notifier = FakeNotifier(failures=1)
    assert process_one(pg_conn, None, "m", notifier=notifier) == "retry"
    saved = pg_conn.execute("SELECT lines, delivered_at FROM briefs").fetchone()
    assert len(saved["lines"]) == 3
    assert saved["delivered_at"] is None
    pg_conn.execute("UPDATE jobs SET run_at = now() WHERE kind = 'generate_brief'")
    assert process_one(pg_conn, None, "m", notifier=notifier) == "done"
    assert notifier.sent[0][1].splitlines()[1:] == ["Week of 2026-11-30", *saved["lines"]]
    delivered = pg_conn.execute("SELECT delivered_at FROM briefs").fetchone()["delivered_at"]
    assert delivered is not None


def test_brief_waits_for_ready_extractions(pg_conn: Conn) -> None:
    hotel_with_review(pg_conn)
    enqueue_due_briefs(pg_conn, DUE)
    pg_conn.execute(
        "UPDATE jobs SET run_at = now() - interval '1 hour' WHERE kind <> 'extract_review'"
    )
    client = FakeClient([FLAGGED])
    assert process_one(pg_conn, client, "m", notifier=FakeNotifier()) == "done"
    assert client.calls == 1
