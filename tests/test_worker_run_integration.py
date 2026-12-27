from typing import Any

import psycopg
import pytest

from reviewdesk.extraction.prompt import PROMPT_VERSION
from reviewdesk.llm.client import CallRecord, LlmRateLimited
from reviewdesk.migrate import apply_migrations
from reviewdesk.worker import make_call_logger, process_one, run_worker
from tests.test_schema_integration import insert_hotel, insert_review
from tests.test_worker_integration import FLAGGED, FakeClient, add_review, count

pytestmark = pytest.mark.integration

Conn = psycopg.Connection[dict[str, Any]]


class FakeSleep:
    def __init__(self) -> None:
        self.sleeps: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.sleeps.append(seconds)


def test_run_worker_drains_the_queue_then_stops(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    hotel = insert_hotel(pg_conn)
    add_review(pg_conn, hotel, "r1", "A cockroach on my pillow")
    add_review(pg_conn, hotel, "r2", "A cockroach on my pillow")
    add_review(pg_conn, hotel, "r3", "Strong smell of gas in the corridor")
    client, sleeper = FakeClient([FLAGGED, FLAGGED]), FakeSleep()
    run_worker(pg_conn, client, "m", stop_when_idle=True, sleep=sleeper)
    assert count(pg_conn, "extractions") == 3
    assert client.calls == 2
    assert sleeper.sleeps == []
    done = pg_conn.execute("SELECT count(*) AS n FROM jobs WHERE status = 'succeeded'").fetchone()
    assert done["n"] == 3


def test_run_worker_pauses_when_rate_limited(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    hotel = insert_hotel(pg_conn)
    add_review(pg_conn, hotel, "r1", "A cockroach on my pillow")
    add_review(pg_conn, hotel, "r2", "Strong smell of gas in the corridor")
    client, sleeper = FakeClient([LlmRateLimited(7200.0), FLAGGED]), FakeSleep()
    run_worker(pg_conn, client, "m", stop_when_idle=True, sleep=sleeper)
    assert sum(sleeper.sleeps) == 300.0
    assert count(pg_conn, "extractions") == 1
    queued = pg_conn.execute(
        "SELECT count(*) AS n FROM jobs WHERE status = 'queued' AND kind = 'extract_review'"
    ).fetchone()
    assert queued["n"] == 1


def test_process_one_records_the_review_in_the_logging_context(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    add_review(pg_conn, insert_hotel(pg_conn), "r1", "A cockroach on my pillow")
    context: dict[str, Any] = {}
    assert process_one(pg_conn, FakeClient([FLAGGED]), "m", context) == "done"
    review_id = pg_conn.execute("SELECT id FROM reviews").fetchone()["id"]
    assert context["review_id"] == str(review_id)


def test_call_logger_writes_llm_calls(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    review_id = insert_review(pg_conn, insert_hotel(pg_conn))
    ok = CallRecord("m", "ok", 1, 120, 100, 40, None)
    limited = CallRecord("m", "rate_limited", 2, 30, None, None, "429 too many requests")
    make_call_logger(pg_conn, {"review_id": str(review_id)})(ok)
    make_call_logger(pg_conn, {})(limited)
    make_call_logger(pg_conn, {"review_id": "not-a-uuid"})(limited)
    rows = pg_conn.execute(
        "SELECT review_id, purpose, prompt_version, outcome, latency_ms, prompt_tokens, error "
        "FROM llm_calls"
    ).fetchall()
    assert len(rows) == 3
    first = [r for r in rows if r["outcome"] == "ok"][0]
    assert first["review_id"] == review_id
    assert first["purpose"] == "extract"
    assert first["prompt_version"] == PROMPT_VERSION
    assert (first["latency_ms"], first["prompt_tokens"], first["error"]) == (120, 100, None)
    unlinked = [r for r in rows if r["outcome"] == "rate_limited"]
    assert [r["review_id"] for r in unlinked] == [None, None]
    assert unlinked[0]["error"] == "429 too many requests"
