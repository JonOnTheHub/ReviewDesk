from typing import Any
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from reviewdesk.extraction.lexicon import LexiconHit

CATEGORY_PRIORITY = (
    "fire_electrical",
    "health",
    "food_safety",
    "security_theft",
    "structural",
    "hygiene",
)

DUPLICATE_ALERT = """
SELECT 1
FROM reviews me
JOIN reviews other
    ON other.hotel_id = me.hotel_id AND other.content_hash = me.content_hash AND other.id <> me.id
JOIN alerts a ON a.review_id = other.id
WHERE me.id = %s AND a.status IN ('pending', 'sent') AND a.created_at > now() - interval '7 days'
LIMIT 1
"""

INSERT_ALERT = """
INSERT INTO alerts (hotel_id, review_id, extraction_id, category, reason, status)
VALUES (%s, %s, %s, %s, %s, %s)
ON CONFLICT (review_id) DO NOTHING
RETURNING id
"""

UPDATE_ALERT = """
UPDATE alerts
SET extraction_id = COALESCE(extraction_id, %s),
    reason = CASE WHEN reason = %s THEN reason ELSE 'both' END
WHERE review_id = %s
"""

INSERT_SEND_JOB = """
INSERT INTO jobs (hotel_id, kind, payload, dedupe_key, max_attempts)
VALUES (%s, 'send_alert', %s, %s, 10)
ON CONFLICT (kind, dedupe_key) WHERE dedupe_key IS NOT NULL DO NOTHING
"""


def primary_category(hits: list[LexiconHit]) -> str:
    """Pick the most serious category among keyword hits."""
    categories = {hit.category for hit in hits}
    for category in CATEGORY_PRIORITY:
        if category in categories:
            return category
    raise ValueError("no keyword hits")


def raise_alert(
    conn: psycopg.Connection[Any],
    hotel_id: UUID,
    review_id: UUID,
    category: str,
    reason: str,
    extraction_id: UUID | None = None,
) -> str:
    """Record an alert for a review and queue its send job. Does not commit.

    Returns created, updated (the review already had an alert) or suppressed (identical text
    already alerted within 7 days).
    """
    duplicate = conn.execute(DUPLICATE_ALERT, (review_id,)).fetchone() is not None
    status = "suppressed" if duplicate else "pending"
    row = conn.execute(
        INSERT_ALERT, (hotel_id, review_id, extraction_id, category, reason, status)
    ).fetchone()
    if row is None:
        conn.execute(UPDATE_ALERT, (extraction_id, reason, review_id))
        return "updated"
    if duplicate:
        return "suppressed"
    alert_id = str(row["id"])
    conn.execute(INSERT_SEND_JOB, (hotel_id, Jsonb({"alert_id": alert_id}), alert_id))
    return "created"
