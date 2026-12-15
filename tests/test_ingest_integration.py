from datetime import UTC, datetime
from typing import Any

import psycopg
import pytest

from reviewdesk.ingest import IngestResult, ingest_reviews
from reviewdesk.migrate import apply_migrations
from reviewdesk.review import IncomingReview, content_hash
from tests.test_schema_integration import insert_hotel

pytestmark = pytest.mark.integration

Conn = psycopg.Connection[dict[str, Any]]


def make_review(external_id: str, source: str = "csv") -> IncomingReview:
    return IncomingReview(
        source=source,
        external_id=external_id,
        body=f"Review {external_id}",
        reviewed_at=datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
    )


def count(conn: Conn, sql: str, params: tuple[Any, ...]) -> int:
    return conn.execute(sql, params).fetchone()["n"]


def test_ingest_inserts_reviews_and_enqueues_jobs(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    hotel = insert_hotel(pg_conn)
    result = ingest_reviews(pg_conn, hotel, [make_review("r1"), make_review("r2")])
    assert result == IngestResult(inserted=2, duplicates=0)
    assert (
        count(
            pg_conn,
            "SELECT count(*) AS n FROM reviews WHERE hotel_id = %s",
            (hotel,),
        )
        == 2
    )
    assert (
        count(
            pg_conn,
            "SELECT count(*) AS n FROM jobs j JOIN reviews r "
            "ON j.payload->>'review_id' = r.id::text "
            "WHERE j.kind = 'extract_review' AND j.status = 'queued' "
            "AND j.hotel_id = %s",
            (hotel,),
        )
        == 2
    )
    row = pg_conn.execute(
        "SELECT content_hash FROM reviews WHERE hotel_id = %s AND external_id = %s",
        (hotel, "r1"),
    ).fetchone()
    assert row["content_hash"] == content_hash("Review r1")


def test_ingest_is_idempotent(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    hotel = insert_hotel(pg_conn)
    batch = [make_review("r1"), make_review("r2")]
    ingest_reviews(pg_conn, hotel, batch)
    second = ingest_reviews(pg_conn, hotel, batch)
    assert second == IngestResult(inserted=0, duplicates=2)
    third = ingest_reviews(pg_conn, hotel, batch + [make_review("r3")])
    assert third == IngestResult(inserted=1, duplicates=2)
    assert (
        count(
            pg_conn,
            "SELECT count(*) AS n FROM reviews WHERE hotel_id = %s",
            (hotel,),
        )
        == 3
    )
    assert (
        count(
            pg_conn,
            "SELECT count(*) AS n FROM jobs WHERE hotel_id = %s",
            (hotel,),
        )
        == 3
    )


def test_source_is_part_of_identity(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    hotel = insert_hotel(pg_conn)
    result = ingest_reviews(
        pg_conn, hotel, [make_review("r1", "csv"), make_review("r1", "booking")]
    )
    assert result == IngestResult(inserted=2, duplicates=0)
