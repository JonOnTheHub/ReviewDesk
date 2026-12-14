import json
from collections import Counter
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from reviewdesk.taxonomy import Language, SafetyCategory, Topic

GOLD_DIR = Path(__file__).resolve().parent.parent / "data" / "gold"

Tag = Literal["sarcasm", "hidden_safety", "near_duplicate", "hard_negative", "injection"]


class GoldReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^g\d{3}$")
    split: Literal["dev", "test"]
    text: str = Field(min_length=1, max_length=10000)
    language: Language
    gloss_en: str | None = None
    topic: Topic
    severity: int = Field(ge=1, le=5)
    safety_flag: bool
    safety_category: SafetyCategory
    tags: list[Tag] = Field(default_factory=list)
    dup_group: str | None = None

    @model_validator(mode="after")
    def check_rules(self) -> "GoldReview":
        if self.safety_flag != (self.safety_category != "none"):
            raise ValueError("safety_flag must match safety_category")
        if self.language in ("pcm", "yo", "mixed") and not (
            self.gloss_en and self.gloss_en.strip()
        ):
            raise ValueError("gloss_en is required for non-English reviews")
        if "hidden_safety" in self.tags and not self.safety_flag:
            raise ValueError("hidden_safety tag requires safety_flag")
        if "hard_negative" in self.tags and self.safety_flag:
            raise ValueError("hard_negative tag conflicts with safety_flag")
        if ("near_duplicate" in self.tags) != (self.dup_group is not None):
            raise ValueError("near_duplicate tag must match presence of dup_group")
        return self


def load_gold(directory: Path = GOLD_DIR) -> list[GoldReview]:
    reviews: list[GoldReview] = []
    for path in sorted(directory.glob("*.jsonl")):
        text = path.read_text(encoding="utf-8")
        for lineno, line in enumerate(text.splitlines(), start=1):
            if not line.strip():
                continue
            try:
                data = json.loads(line)
                reviews.append(GoldReview.model_validate(data))
            except (json.JSONDecodeError, ValidationError) as exc:
                raise ValueError(f"{path.name}:{lineno}: {exc}") from exc
    id_counts = Counter(review.id for review in reviews)
    for review_id, count in id_counts.items():
        if count > 1:
            raise ValueError(f"duplicate gold id: {review_id}")
    group_counts = Counter(review.dup_group for review in reviews if review.dup_group is not None)
    for group, count in group_counts.items():
        if count < 2:
            raise ValueError(f"dup_group with a single member: {group}")
    return reviews
