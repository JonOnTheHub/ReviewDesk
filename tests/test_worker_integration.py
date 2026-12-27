import uuid
from datetime import UTC, datetime
from typing import Any

import psycopg
import pytest
from psycopg.types.json import Jsonb

from reviewdesk.extraction.prompt import PROMPT_VERSION
from reviewdesk.ingest import ingest_reviews
from reviewdesk.llm.client import LlmError, LlmRateLimited, LlmResult
from reviewdesk.migrate import apply_migrations
from reviewdesk.review import IncomingReview
from reviewdesk.worker import claim_job, process_one, requeue_stale
from tests.test_schema_integration import insert_hotel

pytestmark = pytest.mark.integration

Conn = psycopg.Connection[dict[str, Any]]

FLAGGED = (
    '{"topic":"cleanliness","severity":4,"safety_flag":true,"safety_category":"hygiene",'
    '"language":"en","summary_en":"A cockroach was on the pillow."}'
)
BAD_FLAG = (
    '{"topic":"cleanliness","severity":4,"safety_flag":true,"safety_category":"none",'
    '"language":"en","summary_en":"x"}'
)


class FakeClient:
    def __init__(self, outcomes: list[Any]) -> None:
        self.outcomes = list(outcomes)
        self.calls = 0

    def chat_json(self, **kwargs: Any) -> LlmResult:
        self.calls += 1
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return LlmResult(
            content=outcome,
            model=kwargs["model"],
            mode="strict",
            latency_ms=0,
            prompt_tokens=None,
            completion_tokens=None,
        )


def add_review(conn: Conn, hotel: uuid.UUID, external_id: str, body: str) -> None:
    review = IncomingReview(
        source="csv",
        external_id=external_id,
        body=body,
        reviewed_at=datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
    )
    ingest_reviews(conn, hotel, [review])


def job_row(conn: Conn) -> dict[str, Any]:
    return conn.execute(
        "SELECT * FROM jobs WHERE kind = 'extract_review' ORDER BY created_at LIMIT 1"
    ).fetchone()


def count(conn: Conn, table: str) -> int:
    queries = {
        "extractions": "SELECT count(*) AS n FROM extractions",
        "jobs": "SELECT count(*) AS n FROM jobs",
    }
    return conn.execute(queries[table]).fetchone()["n"]


def test_claim_skips_future_and_unhandled_jobs(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    hotel = insert_hotel(pg_conn)
    add_review(pg_conn, hotel, "r1", "A cockroach on my pillow")
    pg_conn.execute(
        "INSERT INTO jobs (hotel_id, kind, run_at) "
        "VALUES (%s, 'extract_review', now() + interval '1 hour')",
        (hotel,),
    )
    pg_conn.execute("INSERT INTO jobs (hotel_id, kind) VALUES (%s, 'send_alert')", (hotel,))
    job = claim_job(pg_conn)
    assert job is not None
    assert job.kind == "extract_review"
    assert job.attempts == 1
    row = pg_conn.execute("SELECT status, locked_at FROM jobs WHERE id = %s", (job.id,)).fetchone()
    assert row["status"] == "running"
    assert row["locked_at"] is not None
    assert claim_job(pg_conn) is None


def test_process_one_extracts_and_finishes(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    add_review(pg_conn, insert_hotel(pg_conn), "r1", "A cockroach on my pillow")
    client = FakeClient([FLAGGED])
    assert process_one(pg_conn, client, "m") == "done"
    row = pg_conn.execute(
        "SELECT model, prompt_version, llm_safety_flag, safety_flag, lexicon_hits FROM extractions"
    ).fetchone()
    assert row["model"] == "m"
    assert row["prompt_version"] == PROMPT_VERSION
    assert row["llm_safety_flag"] is True
    assert row["safety_flag"] is True
    assert row["lexicon_hits"] == ["cockroach"]
    assert job_row(pg_conn)["status"] == "succeeded"
    assert process_one(pg_conn, client, "m") == "idle"


def test_identical_text_reuses_cached_extraction(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    hotel = insert_hotel(pg_conn)
    add_review(pg_conn, hotel, "r1", "A cockroach on my pillow")
    add_review(pg_conn, hotel, "r2", "A cockroach on my pillow")
    client = FakeClient([FLAGGED])
    assert process_one(pg_conn, client, "m") == "done"
    assert process_one(pg_conn, client, "m") == "done"
    assert client.calls == 1
    assert count(pg_conn, "extractions") == 2


def test_rate_limit_postpones_without_using_an_attempt(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    add_review(pg_conn, insert_hotel(pg_conn), "r1", "A cockroach on my pillow")
    client = FakeClient([LlmRateLimited(7200.0)])
    assert process_one(pg_conn, client, "m") == "rate_limited"
    row = job_row(pg_conn)
    assert row["status"] == "queued"
    assert row["attempts"] == 0
    later = pg_conn.execute(
        "SELECT run_at > now() + interval '1 hour' AS later FROM jobs WHERE kind = 'extract_review'"
    ).fetchone()["later"]
    assert later is True
    assert count(pg_conn, "extractions") == 0
    assert process_one(pg_conn, client, "m") == "idle"
    assert client.calls == 1


def test_transient_errors_retry_then_fail(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    add_review(pg_conn, insert_hotel(pg_conn), "r1", "A cockroach on my pillow")
    client = FakeClient([LlmError("down"), LlmError("down"), LlmError("down")])
    assert process_one(pg_conn, client, "m") == "retry"
    row = job_row(pg_conn)
    assert (row["status"], row["attempts"], row["last_error"]) == ("queued", 1, "down")
    pg_conn.execute("UPDATE jobs SET run_at = now()")
    assert process_one(pg_conn, client, "m") == "retry"
    pg_conn.execute("UPDATE jobs SET run_at = now()")
    assert process_one(pg_conn, client, "m") == "failed"
    row = job_row(pg_conn)
    assert (row["status"], row["attempts"]) == ("failed", 3)
    assert "down" in row["last_error"]


def test_invalid_output_fails_permanently(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    add_review(pg_conn, insert_hotel(pg_conn), "r1", "A cockroach on my pillow")
    client = FakeClient([BAD_FLAG, BAD_FLAG])
    assert process_one(pg_conn, client, "m") == "failed"
    row = job_row(pg_conn)
    assert (row["status"], row["attempts"]) == ("failed", 1)
    assert "safety_flag must match" in row["last_error"]
    assert count(pg_conn, "extractions") == 0


def test_missing_review_fails_permanently(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    hotel = insert_hotel(pg_conn)
    pg_conn.execute(
        "INSERT INTO jobs (hotel_id, kind, payload) VALUES (%s, 'extract_review', %s)",
        (hotel, Jsonb({"review_id": str(uuid.uuid4())})),
    )
    assert process_one(pg_conn, FakeClient([]), "m") == "failed"
    row = job_row(pg_conn)
    assert row["status"] == "failed"
    assert row["last_error"] == "review not found"


def test_requeue_stale_recovers_crashed_jobs(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    hotel = insert_hotel(pg_conn)
    insert = (
        "INSERT INTO jobs (hotel_id, kind, status, locked_at, attempts) "
        "VALUES (%s, 'extract_review', 'running', now() - make_interval(secs => %s), %s)"
    )
    pg_conn.execute(insert, (hotel, 3600, 1))
    pg_conn.execute(insert, (hotel, 3600, 3))
    pg_conn.execute(insert, (hotel, 5, 1))
    assert requeue_stale(pg_conn, 600.0) == 1
    rows = pg_conn.execute(
        "SELECT status, attempts, last_error FROM jobs ORDER BY attempts, status"
    ).fetchall()
    summary = sorted((r["status"], r["attempts"]) for r in rows)
    assert summary == [("failed", 3), ("queued", 1), ("running", 1)]
    failed = [r for r in rows if r["status"] == "failed"][0]
    assert failed["last_error"] == "worker crashed"
