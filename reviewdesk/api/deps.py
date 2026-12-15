import hmac
from collections.abc import Iterator
from typing import Annotated, Any

import psycopg
from fastapi import Depends, Header, HTTPException

from reviewdesk.config import Settings, get_settings
from reviewdesk.db import connect


def require_api_key(
    settings: Annotated[Settings, Depends(get_settings)],
    x_api_key: Annotated[str | None, Header()] = None,
) -> None:
    if x_api_key is None or not hmac.compare_digest(
        x_api_key.encode("utf-8"), settings.api_key.encode("utf-8")
    ):
        raise HTTPException(status_code=401, detail="invalid or missing API key")


def get_db() -> Iterator[psycopg.Connection[dict[str, Any]]]:
    with connect() as conn:
        yield conn
