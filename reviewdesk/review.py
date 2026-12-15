import hashlib
import unicodedata
from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def content_hash(body: str) -> str:
    """Return a stable SHA-256 hex digest of the whitespace-normalized, NFC, lowercased body."""
    normalized = " ".join(unicodedata.normalize("NFC", body).lower().split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


class IncomingReview(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    source: str = Field(pattern=r"^[a-z0-9_]{1,50}$")
    external_id: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=10000)
    rating: float | None = Field(default=None, ge=0, le=999, allow_inf_nan=False)
    rating_max: float | None = Field(default=None, gt=0, le=999, allow_inf_nan=False)
    reviewed_at: datetime

    @field_validator("reviewed_at")
    @classmethod
    def to_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    @model_validator(mode="after")
    def check_rating_pair(self) -> "IncomingReview":
        if self.rating is None and self.rating_max is None:
            return self
        if self.rating is None or self.rating_max is None:
            raise ValueError("rating and rating_max must be given together")
        if self.rating > self.rating_max:
            raise ValueError("rating must not exceed rating_max")
        return self
