from typing import Any

import psycopg
import pytest

from reviewdesk.alerts import primary_category
from reviewdesk.extraction.lexicon import LexiconHit
from reviewdesk.llm.client import LlmError
from reviewdesk.migrate import apply_migrations
from reviewdesk.worker import process_one
from tests.test_schema_integration import insert_hotel
from tests.test_worker_integration import FLAGGED, FakeClient, add_review

Conn = psycopg.Connection[dict[str, Any]]

CLEAN = (
    '{"topic":"staff_service","severity":1,"safety_flag":false,"safety_category":"none",'
    '"language":"en","summary_en":"Nice stay."}'
)


def alerts(conn: Conn) -> list[dict[str, Any]]:
    return conn.execute(
        "SELECT id, category, reason, status, extraction_id FROM alerts ORDER BY created_at, id"
    ).fetchall()


def send_jobs(conn: Conn) -> list[dict[str, Any]]:
    return conn.execute("SELECT payload FROM jobs WHERE kind = 'send_alert'").fetchall()


def test_primary_category_prefers_the_most_serious() -> None:
    gas = LexiconHit("gas", "fire_electrical")
    roach = LexiconHit("cockroach", "hygiene")
    theft = LexiconHit("theft", "security_theft")
    assert primary_category([roach, gas]) == "fire_electrical"
    assert primary_category([roach, theft]) == "security_theft"
    assert primary_category([roach]) == "hygiene"
    with pytest.raises(ValueError):
        primary_category([])


@pytest.mark.integration
def test_ingest_raises_a_keyword_alert_immediately(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    hotel = insert_hotel(pg_conn)
    add_review(pg_conn, hotel, "r1", "A cockroach on my pillow")
    add_review(pg_conn, hotel, "r2", "Lovely staff and a quiet room")
    rows = alerts(pg_conn)
    assert len(rows) == 1
    assert (rows[0]["category"], rows[0]["reason"], rows[0]["status"]) == (
        "hygiene",
        "lexicon",
        "pending",
    )
    assert rows[0]["extraction_id"] is None
    jobs = send_jobs(pg_conn)
    assert [j["payload"] for j in jobs] == [{"alert_id": str(rows[0]["id"])}]


@pytest.mark.integration
def test_llm_confirmation_upgrades_the_existing_alert(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    add_review(pg_conn, insert_hotel(pg_conn), "r1", "A cockroach on my pillow")
    assert process_one(pg_conn, FakeClient([FLAGGED]), "m") == "done"
    rows = alerts(pg_conn)
    assert len(rows) == 1
    assert rows[0]["reason"] == "both"
    assert rows[0]["extraction_id"] is not None
    assert len(send_jobs(pg_conn)) == 1


@pytest.mark.integration
def test_llm_only_hazard_raises_an_alert_on_extraction(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    add_review(pg_conn, insert_hotel(pg_conn), "r1", "Something weird crawled on me")
    assert alerts(pg_conn) == []
    assert process_one(pg_conn, FakeClient([FLAGGED]), "m") == "done"
    rows = alerts(pg_conn)
    assert len(rows) == 1
    assert (rows[0]["category"], rows[0]["reason"], rows[0]["status"]) == (
        "hygiene",
        "llm",
        "pending",
    )
    assert len(send_jobs(pg_conn)) == 1


@pytest.mark.integration
def test_keyword_alert_stands_when_the_llm_says_safe(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    add_review(pg_conn, insert_hotel(pg_conn), "r1", "Strong smell of gas in the corridor")
    assert process_one(pg_conn, FakeClient([CLEAN]), "m") == "done"
    rows = alerts(pg_conn)
    assert len(rows) == 1
    assert (rows[0]["category"], rows[0]["reason"]) == ("fire_electrical", "lexicon")
    assert len(send_jobs(pg_conn)) == 1


@pytest.mark.integration
def test_identical_text_alert_is_suppressed(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    hotel = insert_hotel(pg_conn)
    add_review(pg_conn, hotel, "r1", "A cockroach on my pillow")
    add_review(pg_conn, hotel, "r2", "A cockroach on my pillow")
    rows = alerts(pg_conn)
    assert sorted(r["status"] for r in rows) == ["pending", "suppressed"]
    assert len(send_jobs(pg_conn)) == 1


@pytest.mark.integration
def test_llm_failure_still_leaves_the_keyword_alert(pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    add_review(pg_conn, insert_hotel(pg_conn), "r1", "Strong smell of gas in the corridor")
    assert process_one(pg_conn, FakeClient([LlmError("down")]), "m") == "retry"
    rows = alerts(pg_conn)
    assert len(rows) == 1
    assert rows[0]["status"] == "pending"
    assert len(send_jobs(pg_conn)) == 1
