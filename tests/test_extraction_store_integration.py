from typing import Any

import psycopg
import pytest

from reviewdesk.extraction.schema import Extraction
from reviewdesk.extraction.store import find_cached_extraction, save_extraction
from reviewdesk.migrate import apply_migrations
from tests.test_schema_integration import insert_hotel, insert_review

pytestmark = pytest.mark.integration

Conn = psycopg.Connection[dict[str, Any]]


def make_extraction(flag: bool = True, severity: int = 4) -> Extraction:
    return Extraction(
        topic="cleanliness",
        severity=severity,
        safety_flag=flag,
        safety_category="hygiene" if flag else "none",
        language="en",
        summary_en="A cockroach was on the pillow.",
    )


def test_save_extraction_inserts_then_upserts(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    review = insert_review(pg_conn, insert_hotel(pg_conn))
    first_id = save_extraction(pg_conn, review, "m", "v1", make_extraction(), ["cockroach"])
    row = pg_conn.execute(
        "SELECT topic, llm_safety_flag, safety_flag, lexicon_hits FROM extractions WHERE id = %s",
        (first_id,),
    ).fetchone()
    assert row["topic"] == "cleanliness"
    assert row["llm_safety_flag"] is True
    assert row["safety_flag"] is True
    assert row["lexicon_hits"] == ["cockroach"]
    second_id = save_extraction(pg_conn, review, "m", "v1", make_extraction(False, 1), [])
    assert second_id == first_id
    count = pg_conn.execute("SELECT count(*) AS n FROM extractions").fetchone()["n"]
    assert count == 1
    row = pg_conn.execute(
        "SELECT severity, safety_flag FROM extractions WHERE id = %s", (first_id,)
    ).fetchone()
    assert row["severity"] == 1
    assert row["safety_flag"] is False


def test_lexicon_hit_alone_sets_the_combined_flag(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    review = insert_review(pg_conn, insert_hotel(pg_conn))
    saved_id = save_extraction(pg_conn, review, "m", "v1", make_extraction(False, 2), ["gas"])
    row = pg_conn.execute(
        "SELECT llm_safety_flag, safety_flag FROM extractions WHERE id = %s", (saved_id,)
    ).fetchone()
    assert row["llm_safety_flag"] is False
    assert row["safety_flag"] is True


def test_find_cached_extraction_matches_identical_text(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    hotel = insert_hotel(pg_conn)
    first = insert_review(pg_conn, hotel, "r1")
    insert_review(pg_conn, hotel, "r2")
    save_extraction(pg_conn, first, "m", "v1", make_extraction(), [])
    same_hash = "a" * 64
    assert find_cached_extraction(pg_conn, same_hash, "m", "v1") == make_extraction()
    assert find_cached_extraction(pg_conn, same_hash, "m", "v2") is None
    assert find_cached_extraction(pg_conn, same_hash, "other", "v1") is None
    assert find_cached_extraction(pg_conn, "b" * 64, "m", "v1") is None
