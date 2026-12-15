from dataclasses import dataclass, field
from typing import Protocol

from reviewdesk.review import IncomingReview


@dataclass(frozen=True)
class RowError:
    row: int  # 1-based data row number (the header line is not counted)
    message: str


@dataclass
class ParseResult:
    reviews: list[IncomingReview] = field(default_factory=list)
    errors: list[RowError] = field(default_factory=list)


class SourceAdapter(Protocol):
    def parse(self, data: bytes) -> ParseResult: ...
