import logging
import re
from pathlib import Path
from typing import Any

import psycopg

from reviewdesk.config import get_settings
from reviewdesk.db import connect

logger = logging.getLogger(__name__)

MIGRATIONS_DIR = Path(__file__).parent / "migrations"
FILENAME_RE = re.compile(r"^(\d{3})_[a-z0-9_]+\.sql$")
LOCK_KEY = 727274


def discover(directory: Path = MIGRATIONS_DIR) -> list[tuple[str, str]]:
    selected: list[tuple[str, str]] = []
    seen_prefixes: dict[str, str] = {}
    for path in sorted(directory.glob("*.sql")):
        name = path.name
        match = FILENAME_RE.match(name)
        if match is None:
            raise ValueError(f"bad migration filename: {name}")
        prefix = match.group(1)
        if prefix in seen_prefixes:
            raise ValueError(f"duplicate migration number: {prefix}")
        seen_prefixes[prefix] = name
        version = name[: -len(".sql")]
        selected.append((version, path.read_text(encoding="utf-8")))
    return selected


def apply_migrations(conn: psycopg.Connection[Any], directory: Path = MIGRATIONS_DIR) -> list[str]:
    migrations = discover(directory)
    conn.execute("SELECT pg_advisory_lock(%s)", (LOCK_KEY,))
    conn.commit()
    applied_versions: list[str] = []
    try:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations "
            "(version text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
        )
        conn.commit()
        applied = {
            row["version"]
            for row in conn.execute("SELECT version FROM schema_migrations").fetchall()
        }
        conn.commit()
        for version, sql_text in migrations:
            if version in applied:
                continue
            try:
                conn.execute(sql_text)
                conn.execute("INSERT INTO schema_migrations (version) VALUES (%s)", (version,))
                conn.commit()
            except Exception:
                conn.rollback()
                logger.exception("migration failed: %s", version)
                raise
            logger.info("applied migration %s", version)
            applied_versions.append(version)
    finally:
        conn.rollback()
        conn.execute("SELECT pg_advisory_unlock(%s)", (LOCK_KEY,))
        conn.commit()
    if not applied_versions:
        logger.info("no pending migrations")
    return applied_versions


def main() -> None:
    logging.basicConfig(
        level=get_settings().log_level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    with connect() as conn:
        apply_migrations(conn)


if __name__ == "__main__":
    main()
