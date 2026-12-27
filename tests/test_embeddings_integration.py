from datetime import UTC, datetime
from typing import Any

import psycopg
import pytest

from reviewdesk.brief import compute_stats
from reviewdesk.clustering import load_items
from reviewdesk.migrate import apply_migrations
from reviewdesk.worker import process_one
from tests.test_schema_integration import insert_hotel
from tests.test_worker_integration import FLAGGED, FakeClient, add_review

pytestmark = pytest.mark.integration

Conn = psycopg.Connection[dict[str, Any]]


class FakeEmbedder:
    model_name = "fake-embedder"

    def __init__(self) -> None:
        self.texts: list[str] = []

    def embed(self, text: str) -> list[float]:
        self.texts.append(text)
        return [1.0] + [0.0] * 383


def test_extraction_queues_an_embedding_of_the_summary(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    add_review(pg_conn, insert_hotel(pg_conn), "r1", "A cockroach on my pillow")
    embedder = FakeEmbedder()
    assert process_one(pg_conn, FakeClient([FLAGGED]), "m") == "done"
    assert process_one(pg_conn, None, "m", embedder=embedder) == "done"
    summary = pg_conn.execute("SELECT summary_en FROM extractions").fetchone()["summary_en"]
    assert embedder.texts == [summary]
    row = pg_conn.execute("SELECT model, vector_dims(embedding) AS dims FROM embeddings").fetchone()
    assert (row["model"], row["dims"]) == ("fake-embedder", 384)


def test_embed_jobs_wait_when_there_is_no_embedder(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    add_review(pg_conn, insert_hotel(pg_conn), "r1", "Lovely staff and a quiet room")
    assert process_one(pg_conn, FakeClient([FLAGGED]), "m") == "done"
    assert process_one(pg_conn, FakeClient([]), "m") == "idle"
    row = pg_conn.execute("SELECT status FROM jobs WHERE kind = 'embed_review'").fetchone()
    assert row["status"] == "queued"


def test_load_items_returns_embedded_reviews_in_the_window(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    hotel = insert_hotel(pg_conn)
    add_review(pg_conn, hotel, "r1", "A cockroach on my pillow")
    assert process_one(pg_conn, FakeClient([FLAGGED]), "m") == "done"
    assert process_one(pg_conn, None, "m", embedder=FakeEmbedder()) == "done"
    start, end = datetime(2026, 12, 1, tzinfo=UTC), datetime(2026, 12, 2, tzinfo=UTC)
    items = load_items(pg_conn, hotel, start, end)
    assert len(items) == 1
    assert len(items[0].vector) == 384
    assert load_items(pg_conn, hotel, end, datetime(2026, 12, 9, tzinfo=UTC)) == []


def test_compute_stats_counts_the_week_and_the_week_before(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    hotel = insert_hotel(pg_conn)
    add_review(pg_conn, hotel, "r1", "A cockroach on my pillow")
    add_review(pg_conn, hotel, "r2", "Lovely staff and a quiet room")
    assert process_one(pg_conn, FakeClient([FLAGGED]), "m") == "done"
    start, end = datetime(2026, 11, 30, tzinfo=UTC), datetime(2026, 12, 7, tzinfo=UTC)
    stats = compute_stats(pg_conn, hotel, start, end)
    assert (stats.total, stats.analysed, stats.safety, stats.previous_complaints) == (2, 1, 1, 0)
    later = compute_stats(pg_conn, hotel, end, datetime(2026, 12, 14, tzinfo=UTC))
    assert later.total == 0
