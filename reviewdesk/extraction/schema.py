from pydantic import BaseModel, ConfigDict, Field, model_validator

from reviewdesk.taxonomy import Language, SafetyCategory, Topic


class Extraction(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    topic: Topic
    severity: int = Field(ge=1, le=5)
    safety_flag: bool
    safety_category: SafetyCategory
    language: Language
    summary_en: str = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def check_flag_matches_category(self) -> "Extraction":
        if self.safety_flag != (self.safety_category != "none"):
            raise ValueError("safety_flag must match safety_category")
        return self
