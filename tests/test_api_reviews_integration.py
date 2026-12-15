from collections.abc import Iterator
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from reviewdesk.api.deps import get_db
from reviewdesk.api.main import app
from reviewdesk.config import Settings, get_settings
from reviewdesk.migrate import apply_migrations
from tests.test_ingest_integration import count
from tests.test_schema_integration import insert_hotel

pytestmark = pytest.mark.integration

Conn = psycopg.Connection[dict[str, Any]]

URL = "/v1/reviews/csv?hotel=demo-hotel"
HEADERS = {"X-API-Key": "test-key"}
CSV = (
    "external_id,body,reviewed_at\n"
    "r1,Nice room,2026-12-01\n"
    "r2,Dirty bathroom,2026-12-02\n"
    "r3,,2026-12-03\n"
)


@pytest.fixture
def client(pg_conn: Conn) -> Iterator[TestClient]:
    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None, api_key="test-key")
    app.dependency_overrides[get_db] = lambda: pg_conn
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_upload_ingests_and_is_idempotent(client: TestClient, pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    hotel = insert_hotel(pg_conn)
    r = client.post(URL, content=CSV.encode("utf-8"), headers=HEADERS)
    assert r.status_code == 200
    body = r.json()
    assert body["inserted"] == 2
    assert body["duplicates"] == 0
    assert [e["row"] for e in body["errors"]] == [3]
    assert (
        count(
            pg_conn,
            "SELECT count(*) AS n FROM reviews WHERE hotel_id = %s",
            (hotel,),
        )
        == 2
    )
    assert (
        count(
            pg_conn,
            "SELECT count(*) AS n FROM jobs WHERE hotel_id = %s",
            (hotel,),
        )
        == 2
    )
    again = client.post(URL, content=CSV.encode("utf-8"), headers=HEADERS)
    assert again.status_code == 200
    body = again.json()
    assert body["inserted"] == 0
    assert body["duplicates"] == 2


def test_unknown_hotel_returns_404(client: TestClient, pg_conn: Conn) -> None:
    apply_migrations(pg_conn)
    r = client.post("/v1/reviews/csv?hotel=nope", content=CSV.encode("utf-8"), headers=HEADERS)
    assert r.status_code == 404
