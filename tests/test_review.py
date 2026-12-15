import unicodedata
from datetime import datetime

import pytest
from pydantic import ValidationError

from reviewdesk.review import IncomingReview, content_hash


def make(**overrides: object) -> IncomingReview:
    return IncomingReview(
        **{
            "source": "csv",
            "external_id": "r1",
            "body": "Nice room",
            "reviewed_at": datetime(2026, 12, 1, 10, 0),
        }
        | overrides
    )


def test_reviewed_at_normalized_to_utc() -> None:
    r = make()
    assert r.reviewed_at.tzinfo is not None
    assert r.reviewed_at.utcoffset().total_seconds() == 0
    assert r.reviewed_at.hour == 10

    r = make(reviewed_at="2026-12-01T10:00:00+01:00")
    assert r.reviewed_at.hour == 9
    assert r.reviewed_at.utcoffset().total_seconds() == 0

    r = make(body="  Nice room  ")
    assert r.body == "Nice room"


def test_invalid_fields_rejected() -> None:
    with pytest.raises(ValidationError):
        make(body="   ")
    with pytest.raises(ValidationError):
        make(body="x" * 10001)
    with pytest.raises(ValidationError):
        make(source="CSV Export")
    with pytest.raises(ValidationError):
        make(external_id="")
    with pytest.raises(ValidationError):
        make(guest_name="Ada")


def test_rating_rules() -> None:
    make(rating=4, rating_max=5)
    make()
    with pytest.raises(ValidationError):
        make(rating=4)
    with pytest.raises(ValidationError):
        make(rating_max=5)
    with pytest.raises(ValidationError):
        make(rating=6, rating_max=5)
    with pytest.raises(ValidationError):
        make(rating=-1, rating_max=5)
    with pytest.raises(ValidationError):
        make(rating=1000, rating_max=1000)
    with pytest.raises(ValidationError):
        make(rating=float("nan"), rating_max=5)


def test_content_hash() -> None:
    assert content_hash("Room  was DIRTY\n") == content_hash("room was dirty")

    text = "Yàrá náà mọ́ tónítóní"
    assert content_hash(unicodedata.normalize("NFC", text)) == content_hash(
        unicodedata.normalize("NFD", text)
    )

    assert content_hash("room was dirty") != content_hash("room was clean")

    digest = content_hash("x")
    assert len(digest) == 64
    assert all(c in "0123456789abcdef" for c in digest)
