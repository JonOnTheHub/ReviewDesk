from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from reviewdesk.api.deps import get_db
from reviewdesk.api.main import app
from reviewdesk.config import Settings, get_settings

URL = "/v1/reviews/csv?hotel=demo-hotel"
HEADERS = {"X-API-Key": "test-key"}


@pytest.fixture
def client() -> Iterator[TestClient]:
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, api_key="test-key", max_request_bytes=200
    )
    app.dependency_overrides[get_db] = lambda: object()
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_missing_or_wrong_key_rejected(client: TestClient) -> None:
    assert client.post(URL, content=b"x").status_code == 401
    assert client.post(URL, content=b"x", headers={"X-API-Key": "nope"}).status_code == 401


def test_body_too_large_rejected(client: TestClient) -> None:
    assert client.post(URL, content=b"x" * 201, headers=HEADERS).status_code == 413


def test_bad_csv_returns_400(client: TestClient) -> None:
    r = client.post(URL, content=b"external_id,body\nr1,Nice\n", headers=HEADERS)
    assert r.status_code == 400
    assert "missing required columns" in r.json()["detail"]
