from typing import Any

import psycopg
from psycopg.rows import dict_row

from reviewdesk.config import get_settings


def connect() -> psycopg.Connection[dict[str, Any]]:
    """Open a new connection using Settings.database_url. Rows are dicts. Not autocommit."""
    return psycopg.connect(get_settings().database_url, row_factory=dict_row)
