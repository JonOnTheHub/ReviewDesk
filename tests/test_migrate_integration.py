import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg import sql

from reviewdesk.db import connect
from reviewdesk.migrate import apply_migrations

pytestmark = pytest.mark.integration


@pytest.fixture
def pg_conn() -> Iterator[psycopg.Connection[dict[str, Any]]]:
    conn = connect()
    schema = "t_" + uuid.uuid4().hex[:12]
    conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    conn.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
    conn.commit()
    try:
        yield conn
    finally:
        conn.rollback()
        conn.execute("SET search_path TO public")
        conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
        conn.commit()
        conn.close()


def table_exists(conn: psycopg.Connection[dict[str, Any]], name: str) -> bool:
    return conn.execute("SELECT to_regclass(%s) IS NOT NULL AS present", (name,)).fetchone()[
        "present"
    ]


def test_apply_is_idempotent(pg_conn: psycopg.Connection[dict[str, Any]], tmp_path: Path) -> None:
    (tmp_path / "001_a.sql").write_text("CREATE TABLE a (id int);", encoding="utf-8")
    (tmp_path / "002_b.sql").write_text("CREATE TABLE b (id int);", encoding="utf-8")
    assert apply_migrations(pg_conn, tmp_path) == ["001_a", "002_b"]
    assert table_exists(pg_conn, "a")
    assert table_exists(pg_conn, "b")
    assert apply_migrations(pg_conn, tmp_path) == []


def test_failed_migration_rolls_back(
    pg_conn: psycopg.Connection[dict[str, Any]], tmp_path: Path
) -> None:
    (tmp_path / "001_ok.sql").write_text("CREATE TABLE ok (id int);", encoding="utf-8")
    (tmp_path / "002_bad.sql").write_text(
        "CREATE TABLE c (id int); SELECT * FROM does_not_exist;", encoding="utf-8"
    )
    with pytest.raises(psycopg.Error):
        apply_migrations(pg_conn, tmp_path)
    versions = [
        r["version"]
        for r in pg_conn.execute(
            "SELECT version FROM schema_migrations ORDER BY version"
        ).fetchall()
    ]
    assert versions == ["001_ok"]
    assert table_exists(pg_conn, "ok")
    assert not table_exists(pg_conn, "c")
