from dataclasses import dataclass
from typing import Any
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from reviewdesk.alerts import primary_category, raise_alert
from reviewdesk.extraction.lexicon import find_safety_hits
from reviewdesk.review import IncomingReview, content_hash

INSERT_REVIEW = """
INSERT INTO reviews
    (hotel_id, source, external_id, body, rating, rating_max, reviewed_at, content_hash)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (hotel_id, source, external_id) DO NOTHING
RETURNING id
"""

INSERT_JOB = """
INSERT INTO jobs (hotel_id, kind, payload, dedupe_key)
VALUES (%s, 'extract_review', %s, %s)
ON CONFLICT (kind, dedupe_key) WHERE dedupe_key IS NOT NULL DO NOTHING
"""


@dataclass(frozen=True)
class IngestResult:
    inserted: int
    duplicates: int


def ingest_reviews(
    conn: psycopg.Connection[Any], hotel_id: UUID, reviews: list[IncomingReview]
) -> IngestResult:
    """Insert reviews idempotently, queue extraction and raise keyword alerts. Does not commit."""
    inserted = 0
    duplicates = 0
    for review in reviews:
        row = conn.execute(
            INSERT_REVIEW,
            (
                hotel_id,
                review.source,
                review.external_id,
                review.body,
                review.rating,
                review.rating_max,
                review.reviewed_at,
                content_hash(review.body),
            ),
        ).fetchone()
        if row is None:
            duplicates += 1
            continue
        review_id = row["id"]
        conn.execute(
            INSERT_JOB,
            (hotel_id, Jsonb({"review_id": str(review_id)}), str(review_id)),
        )
        hits = find_safety_hits(review.body)
        if hits:
            raise_alert(conn, hotel_id, review_id, primary_category(hits), "lexicon")
        inserted += 1
    return IngestResult(inserted=inserted, duplicates=duplicates)
