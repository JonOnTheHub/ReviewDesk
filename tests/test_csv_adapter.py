import pytest

from reviewdesk.adapters.csv_adapter import CsvAdapter


def test_parses_valid_rows() -> None:
    text = (
        "external_id,body,reviewed_at,rating,rating_max\n"
        "r1,Nice room,2026-12-01T10:00:00Z,4,5\n"
        'r2,"Room was dirty,\nsmelly",2026-12-02,,\n'
    )
    result = CsvAdapter().parse(text.encode("utf-8"))
    assert result.errors == []
    assert [r.external_id for r in result.reviews] == ["r1", "r2"]
    assert result.reviews[0].source == "csv"
    assert result.reviews[0].rating == 4
    assert result.reviews[0].rating_max == 5
    assert result.reviews[1].body == "Room was dirty,\nsmelly"
    assert result.reviews[1].rating is None
    assert result.reviews[1].rating_max is None
    assert result.reviews[1].reviewed_at.utcoffset().total_seconds() == 0


def test_header_bom_and_unknown_columns() -> None:
    data = b"\xef\xbb\xbf" + (
        b"External_ID , BODY,Reviewed_At,guest_name\nr1,Nice,2026-12-01,Ada Lovelace\n"
    )
    result = CsvAdapter(source="booking").parse(data)
    assert result.errors == []
    assert len(result.reviews) == 1
    assert result.reviews[0].source == "booking"
    assert "Ada" not in result.reviews[0].model_dump_json()


def test_bad_rows_reported_not_fatal() -> None:
    text = (
        "external_id,body,reviewed_at\n"
        "r1,Nice room,2026-12-01\n"
        "r2,,2026-12-01\n"
        "r3,Fine,yesterday\n"
        "r4,Good,2026-12-02\n"
    )
    result = CsvAdapter().parse(text.encode("utf-8"))
    assert [r.external_id for r in result.reviews] == ["r1", "r4"]
    assert [e.row for e in result.errors] == [2, 3]
    assert "body" in result.errors[0].message
    assert "reviewed_at" in result.errors[1].message


def test_missing_required_column_raises() -> None:
    with pytest.raises(ValueError, match="missing required columns: reviewed_at"):
        CsvAdapter().parse(b"external_id,body\nr1,Nice\n")


def test_empty_and_non_utf8_input() -> None:
    with pytest.raises(ValueError, match="empty file"):
        CsvAdapter().parse(b"   \n")
    with pytest.raises(ValueError, match="UTF-8"):
        CsvAdapter().parse(b"\xff\xfe\x00")
