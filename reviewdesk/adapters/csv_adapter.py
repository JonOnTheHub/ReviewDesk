import csv
import io

from pydantic import ValidationError

from reviewdesk.adapters.base import ParseResult, RowError
from reviewdesk.review import IncomingReview

REQUIRED_COLUMNS = ("external_id", "body", "reviewed_at")
OPTIONAL_COLUMNS = ("rating", "rating_max")


class CsvAdapter:
    def __init__(self, source: str = "csv") -> None:
        self.source = source

    def parse(self, data: bytes) -> ParseResult:
        if not data.strip():
            raise ValueError("empty file")
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ValueError("file is not valid UTF-8") from exc
        reader = csv.DictReader(io.StringIO(text, newline=""))
        if reader.fieldnames is None:
            raise ValueError("empty file")
        columns = {name.strip().lower(): name for name in reader.fieldnames if name is not None}
        missing = [c for c in REQUIRED_COLUMNS if c not in columns]
        if missing:
            raise ValueError("missing required columns: " + ", ".join(missing))
        result = ParseResult()
        try:
            for row_number, row in enumerate(reader, start=1):
                record: dict[str, str] = {"source": self.source}
                for column in REQUIRED_COLUMNS + OPTIONAL_COLUMNS:
                    original = columns.get(column)
                    if original is None:
                        continue
                    value = row.get(original)
                    if value is None:
                        continue
                    value = value.strip()
                    if column in OPTIONAL_COLUMNS and value == "":
                        continue
                    record[column] = value
                try:
                    result.reviews.append(IncomingReview.model_validate(record))
                except ValidationError as exc:
                    message = "; ".join(
                        ".".join(str(part) for part in error["loc"]) + ": " + error["msg"]
                        for error in exc.errors()
                    )
                    result.errors.append(RowError(row_number, message))
        except csv.Error as exc:
            raise ValueError(f"invalid CSV: {exc}") from exc
        return result
