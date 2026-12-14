import typing
import uuid

import psycopg
import psycopg.errors
import pytest

from reviewdesk.migrate import apply_migrations

pytestmark = pytest.mark.integration

Conn = psycopg.Connection[dict[str, typing.Any]]


def table_exists(conn: Conn, name: str) -> bool:
    return conn.execute("SELECT to_regclass(%s) IS NOT NULL AS present", (name,)).fetchone()[
        "present"
    ]


def insert_hotel(conn: Conn) -> uuid.UUID:
    row = conn.execute(
        "INSERT INTO hotels (slug, name) VALUES (%s, %s) RETURNING id",
        ("demo-hotel", "Demo Hotel"),
    ).fetchone()
    return row["id"]


def insert_review(
    conn: Conn,
    hotel_id: uuid.UUID,
    external_id: str = "r1",
    rating: int | None = None,
    rating_max: int | None = None,
) -> uuid.UUID:
    row = conn.execute(
        "INSERT INTO reviews "
        "(hotel_id, source, external_id, body, rating, rating_max, reviewed_at, content_hash) "
        "VALUES (%s, %s, %s, %s, %s, %s, now(), %s) RETURNING id",
        (
            hotel_id,
            "csv",
            external_id,
            "Synthetic review text.",
            rating,
            rating_max,
            "a" * 64,
        ),
    ).fetchone()
    return row["id"]


def insert_extraction(
    conn: Conn,
    review_id: uuid.UUID,
    llm_safety_flag: bool = False,
    safety_category: str = "none",
    severity: int = 3,
    lexicon_hits: list[str] | None = None,
) -> None:
    conn.execute(
        "INSERT INTO extractions "
        "(review_id, model, prompt_version, topic, severity, llm_safety_flag, "
        "safety_category, language, summary_en, lexicon_hits) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (
            review_id,
            "test-model",
            "v1",
            "cleanliness",
            severity,
            llm_safety_flag,
            safety_category,
            "en",
            "Short summary.",
            lexicon_hits or [],
        ),
    )


def test_migrations_create_core_tables(pg_conn: Conn) -> None:
    applied = apply_migrations(pg_conn)
    assert "002_core_tables" in applied
    assert table_exists(pg_conn, "hotels")
    assert table_exists(pg_conn, "reviews")
    assert table_exists(pg_conn, "extractions")


def test_duplicate_review_rejected(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    hotel = insert_hotel(pg_conn)
    insert_review(pg_conn, hotel, "r1")
    with pytest.raises(psycopg.errors.UniqueViolation):
        with pg_conn.transaction():
            insert_review(pg_conn, hotel, "r1")


def test_rating_pair_enforced(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    hotel = insert_hotel(pg_conn)
    with pytest.raises(psycopg.errors.CheckViolation):
        with pg_conn.transaction():
            insert_review(pg_conn, hotel, "a", rating=4, rating_max=None)
    with pytest.raises(psycopg.errors.CheckViolation):
        with pg_conn.transaction():
            insert_review(pg_conn, hotel, "b", rating=6, rating_max=5)
    with pytest.raises(psycopg.errors.CheckViolation):
        with pg_conn.transaction():
            insert_review(pg_conn, hotel, "c", rating=None, rating_max=5)
    insert_review(pg_conn, hotel, "d", rating=4, rating_max=5)


def test_severity_range_enforced(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    hotel = insert_hotel(pg_conn)
    review = insert_review(pg_conn, hotel)
    with pytest.raises(psycopg.errors.CheckViolation):
        with pg_conn.transaction():
            insert_extraction(pg_conn, review, severity=6)
    with pytest.raises(psycopg.errors.CheckViolation):
        with pg_conn.transaction():
            insert_extraction(pg_conn, review, severity=0)


def test_safety_flag_is_generated(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    hotel = insert_hotel(pg_conn)
    r1 = insert_review(pg_conn, hotel, "r1")
    r2 = insert_review(pg_conn, hotel, "r2")
    r3 = insert_review(pg_conn, hotel, "r3")
    insert_extraction(pg_conn, r1)
    insert_extraction(pg_conn, r2, lexicon_hits=["cockroach"])
    insert_extraction(pg_conn, r3, llm_safety_flag=True, safety_category="hygiene")
    flag1 = pg_conn.execute(
        "SELECT safety_flag FROM extractions WHERE review_id = %s", (r1,)
    ).fetchone()["safety_flag"]
    flag2 = pg_conn.execute(
        "SELECT safety_flag FROM extractions WHERE review_id = %s", (r2,)
    ).fetchone()["safety_flag"]
    flag3 = pg_conn.execute(
        "SELECT safety_flag FROM extractions WHERE review_id = %s", (r3,)
    ).fetchone()["safety_flag"]
    assert flag1 is False
    assert flag2 is True
    assert flag3 is True


def test_flag_category_mismatch_rejected(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    hotel = insert_hotel(pg_conn)
    r1 = insert_review(pg_conn, hotel, "r1")
    r2 = insert_review(pg_conn, hotel, "r2")
    with pytest.raises(psycopg.errors.CheckViolation):
        with pg_conn.transaction():
            insert_extraction(pg_conn, r1, llm_safety_flag=True, safety_category="none")
    with pytest.raises(psycopg.errors.CheckViolation):
        with pg_conn.transaction():
            insert_extraction(pg_conn, r2, llm_safety_flag=False, safety_category="hygiene")


def test_hotel_delete_cascades(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    hotel = insert_hotel(pg_conn)
    review = insert_review(pg_conn, hotel)
    insert_extraction(pg_conn, review)
    pg_conn.execute("DELETE FROM hotels WHERE id = %s", (hotel,))
    reviews_n = pg_conn.execute("SELECT count(*) AS n FROM reviews").fetchone()["n"]
    extractions_n = pg_conn.execute("SELECT count(*) AS n FROM extractions").fetchone()["n"]
    assert reviews_n == 0
    assert extractions_n == 0
