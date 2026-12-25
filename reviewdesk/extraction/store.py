from typing import Any
from uuid import UUID

import psycopg

from reviewdesk.extraction.schema import Extraction

UPSERT_EXTRACTION = """
INSERT INTO extractions
    (review_id, model, prompt_version, topic, severity, llm_safety_flag,
     safety_category, language, summary_en, lexicon_hits)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (review_id, model, prompt_version) DO UPDATE SET
    topic = EXCLUDED.topic,
    severity = EXCLUDED.severity,
    llm_safety_flag = EXCLUDED.llm_safety_flag,
    safety_category = EXCLUDED.safety_category,
    language = EXCLUDED.language,
    summary_en = EXCLUDED.summary_en,
    lexicon_hits = EXCLUDED.lexicon_hits
RETURNING id
"""

FIND_CACHED = """
SELECT e.topic, e.severity, e.llm_safety_flag, e.safety_category, e.language, e.summary_en
FROM extractions e
JOIN reviews r ON r.id = e.review_id
WHERE r.content_hash = %s AND e.model = %s AND e.prompt_version = %s
ORDER BY e.created_at
LIMIT 1
"""


def save_extraction(
    conn: psycopg.Connection[Any],
    review_id: UUID,
    model: str,
    prompt_version: str,
    extraction: Extraction,
    lexicon_hits: list[str],
) -> UUID:
    """Insert or replace the extraction for (review, model, prompt version). Does not commit."""
    row = conn.execute(
        UPSERT_EXTRACTION,
        (
            review_id,
            model,
            prompt_version,
            extraction.topic,
            extraction.severity,
            extraction.safety_flag,
            extraction.safety_category,
            extraction.language,
            extraction.summary_en,
            lexicon_hits,
        ),
    ).fetchone()
    return row["id"]


def find_cached_extraction(
    conn: psycopg.Connection[Any],
    content_hash: str,
    model: str,
    prompt_version: str,
) -> Extraction | None:
    """Return an earlier extraction of a review with identical text, if there is one."""
    row = conn.execute(FIND_CACHED, (content_hash, model, prompt_version)).fetchone()
    if row is None:
        return None
    return Extraction(
        topic=row["topic"],
        severity=row["severity"],
        safety_flag=row["llm_safety_flag"],
        safety_category=row["safety_category"],
        language=row["language"],
        summary_en=row["summary_en"],
    )
