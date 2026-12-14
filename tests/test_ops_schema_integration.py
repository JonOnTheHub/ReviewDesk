import datetime
import typing
import uuid

import psycopg
import psycopg.errors
import pytest
from psycopg.types.json import Jsonb

from reviewdesk.migrate import apply_migrations
from tests.test_schema_integration import (
    insert_extraction,
    insert_hotel,
    insert_review,
    table_exists,
)

pytestmark = pytest.mark.integration

Conn = psycopg.Connection[dict[str, typing.Any]]


def insert_job(
    conn: Conn,
    hotel_id: uuid.UUID,
    kind: str = "extract_review",
    dedupe_key: str | None = None,
    status: str = "queued",
    locked: bool = False,
) -> None:
    conn.execute(
        "INSERT INTO jobs (hotel_id, kind, dedupe_key, status, locked_at) "
        "VALUES (%s, %s, %s, %s, %s)",
        (
            hotel_id,
            kind,
            dedupe_key,
            status,
            datetime.datetime.now(datetime.UTC) if locked else None,
        ),
    )


def insert_alert(
    conn: Conn,
    hotel_id: uuid.UUID,
    review_id: uuid.UUID,
    category: str = "hygiene",
    status: str = "pending",
    sent: bool = False,
    extraction_id: uuid.UUID | None = None,
) -> None:
    conn.execute(
        "INSERT INTO alerts "
        "(hotel_id, review_id, extraction_id, category, reason, status, sent_at) "
        "VALUES (%s, %s, %s, %s, 'llm', %s, %s)",
        (
            hotel_id,
            review_id,
            extraction_id,
            category,
            status,
            datetime.datetime.now(datetime.UTC) if sent else None,
        ),
    )


def insert_llm_call(
    conn: Conn,
    review_id: uuid.UUID | None = None,
    outcome: str = "ok",
    latency_ms: int = 120,
) -> None:
    conn.execute(
        "INSERT INTO llm_calls "
        "(review_id, purpose, model, prompt_version, outcome, latency_ms) "
        "VALUES (%s, 'extract', 'test-model', 'v1', %s, %s)",
        (review_id, outcome, latency_ms),
    )


def insert_brief(
    conn: Conn,
    hotel_id: uuid.UUID,
    week_start: datetime.date,
    lines: typing.Any,
) -> None:
    conn.execute(
        "INSERT INTO briefs (hotel_id, week_start, lines) VALUES (%s, %s, %s)",
        (hotel_id, week_start, Jsonb(lines)),
    )


def count_rows(conn: Conn, table: str) -> int:
    queries = {
        "jobs": "SELECT count(*) AS n FROM jobs",
        "alerts": "SELECT count(*) AS n FROM alerts",
        "briefs": "SELECT count(*) AS n FROM briefs",
        "llm_calls": "SELECT count(*) AS n FROM llm_calls",
    }
    return conn.execute(queries[table]).fetchone()["n"]


def test_ops_migration_creates_tables(pg_conn: Conn) -> None:
    applied = apply_migrations(pg_conn)
    assert "003_ops_tables" in applied
    assert table_exists(pg_conn, "jobs")
    assert table_exists(pg_conn, "alerts")
    assert table_exists(pg_conn, "llm_calls")
    assert table_exists(pg_conn, "briefs")


def test_job_defaults_and_dedupe(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    hotel = insert_hotel(pg_conn)
    row = pg_conn.execute(
        "INSERT INTO jobs (hotel_id, kind, dedupe_key) VALUES (%s, %s, %s) "
        "RETURNING status, attempts, max_attempts",
        (hotel, "extract_review", "rev-1"),
    ).fetchone()
    assert (row["status"], row["attempts"], row["max_attempts"]) == ("queued", 0, 3)
    with pytest.raises(psycopg.errors.UniqueViolation):
        with pg_conn.transaction():
            insert_job(pg_conn, hotel, "extract_review", "rev-1")
    insert_job(pg_conn, hotel, "embed_review", "rev-1")
    insert_job(pg_conn, hotel, "extract_review", None)
    insert_job(pg_conn, hotel, "extract_review", None)


def test_job_checks(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    hotel = insert_hotel(pg_conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        with pg_conn.transaction():
            insert_job(pg_conn, hotel, kind="bogus")
    with pytest.raises(psycopg.errors.CheckViolation):
        with pg_conn.transaction():
            insert_job(pg_conn, hotel, status="bogus")
    with pytest.raises(psycopg.errors.CheckViolation):
        with pg_conn.transaction():
            insert_job(pg_conn, hotel, status="running", locked=False)
    insert_job(pg_conn, hotel, status="running", locked=True)


def test_alert_constraints(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    hotel = insert_hotel(pg_conn)
    r1 = insert_review(pg_conn, hotel, "r1")
    r2 = insert_review(pg_conn, hotel, "r2")
    r3 = insert_review(pg_conn, hotel, "r3")
    insert_alert(pg_conn, hotel, r1)
    with pytest.raises(psycopg.errors.UniqueViolation):
        with pg_conn.transaction():
            insert_alert(pg_conn, hotel, r1)
    with pytest.raises(psycopg.errors.CheckViolation):
        with pg_conn.transaction():
            insert_alert(pg_conn, hotel, r2, category="none")
    with pytest.raises(psycopg.errors.CheckViolation):
        with pg_conn.transaction():
            insert_alert(pg_conn, hotel, r2, status="sent", sent=False)
    insert_alert(pg_conn, hotel, r3, status="sent", sent=True)


def test_alert_survives_extraction_delete(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    hotel = insert_hotel(pg_conn)
    review = insert_review(pg_conn, hotel)
    insert_extraction(pg_conn, review)
    ext_id = pg_conn.execute(
        "SELECT id FROM extractions WHERE review_id = %s", (review,)
    ).fetchone()["id"]
    insert_alert(pg_conn, hotel, review, extraction_id=ext_id)
    pg_conn.execute("DELETE FROM extractions WHERE id = %s", (ext_id,))
    row = pg_conn.execute(
        "SELECT extraction_id FROM alerts WHERE review_id = %s", (review,)
    ).fetchone()
    assert row is not None
    assert row["extraction_id"] is None


def test_llm_call_checks(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    insert_llm_call(pg_conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        with pg_conn.transaction():
            insert_llm_call(pg_conn, outcome="weird")
    with pytest.raises(psycopg.errors.CheckViolation):
        with pg_conn.transaction():
            insert_llm_call(pg_conn, latency_ms=-1)


def test_brief_constraints(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    hotel = insert_hotel(pg_conn)
    monday = datetime.date(2026, 12, 14)
    tuesday = datetime.date(2026, 12, 15)
    next_monday = datetime.date(2026, 12, 21)
    insert_brief(pg_conn, hotel, monday, ["a", "b", "c"])
    with pytest.raises(psycopg.errors.UniqueViolation):
        with pg_conn.transaction():
            insert_brief(pg_conn, hotel, monday, ["a", "b", "c"])
    with pytest.raises(psycopg.errors.CheckViolation):
        with pg_conn.transaction():
            insert_brief(pg_conn, hotel, tuesday, ["a"])
    with pytest.raises(psycopg.errors.CheckViolation):
        with pg_conn.transaction():
            insert_brief(pg_conn, hotel, next_monday, ["a", "b", "c", "d"])
    with pytest.raises(psycopg.errors.CheckViolation):
        with pg_conn.transaction():
            insert_brief(pg_conn, hotel, next_monday, [])
    with pytest.raises(psycopg.errors.CheckViolation):
        with pg_conn.transaction():
            insert_brief(pg_conn, hotel, next_monday, {"a": 1})


def test_hotel_delete_cascades_ops(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    hotel = insert_hotel(pg_conn)
    review = insert_review(pg_conn, hotel)
    insert_job(pg_conn, hotel)
    insert_alert(pg_conn, hotel, review)
    insert_brief(pg_conn, hotel, datetime.date(2026, 12, 14), ["a"])
    insert_llm_call(pg_conn, review_id=review)
    pg_conn.execute("DELETE FROM hotels WHERE id = %s", (hotel,))
    assert count_rows(pg_conn, "jobs") == 0
    assert count_rows(pg_conn, "alerts") == 0
    assert count_rows(pg_conn, "briefs") == 0
    assert count_rows(pg_conn, "llm_calls") == 1
    row = pg_conn.execute("SELECT review_id FROM llm_calls").fetchone()
    assert row["review_id"] is None
