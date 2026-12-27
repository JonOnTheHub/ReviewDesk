from datetime import date

from reviewdesk.adapters.csv_adapter import CsvAdapter
from reviewdesk.simulate import REVIEWS, build_csv


def test_batch_parses_with_one_repeat_and_one_broken_row() -> None:
    parsed = CsvAdapter().parse(build_csv(date(2026, 12, 27)).encode())
    assert len(parsed.reviews) == len(REVIEWS) + 1
    assert len(parsed.errors) == 1
    assert len({r.external_id for r in parsed.reviews}) == len(REVIEWS)
    days = [r.reviewed_at.date() for r in parsed.reviews]
    assert min(days) >= date(2026, 12, 14) and max(days) <= date(2026, 12, 20)
