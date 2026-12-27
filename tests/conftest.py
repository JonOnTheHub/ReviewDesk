import uuid
from collections.abc import Iterator
from typing import Any

import psycopg
import pytest
from psycopg import sql

from reviewdesk.db import connect


@pytest.fixture
def pg_conn() -> Iterator[psycopg.Connection[dict[str, Any]]]:
    conn = connect()
    schema = "t_" + uuid.uuid4().hex[:12]
    conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    conn.execute(sql.SQL("SET search_path TO {}, public").format(sql.Identifier(schema)))
    conn.commit()
    try:
        yield conn
    finally:
        conn.rollback()
        conn.execute("SET search_path TO public")
        conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
        conn.commit()
        conn.close()
