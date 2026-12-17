import pytest
from pydantic import ValidationError

from evals.gold import load_gold
from reviewdesk.extraction.schema import Extraction


def payload(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "topic": "cleanliness",
        "severity": 4,
        "safety_flag": True,
        "safety_category": "hygiene",
        "language": "en",
        "summary_en": "Cockroach in the bathroom.",
    }
    data.update(overrides)
    return data


def test_valid_json_parses() -> None:
    raw = (
        '{"topic":"cleanliness","severity":4,"safety_flag":true,'
        '"safety_category":"hygiene","language":"en",'
        '"summary_en":"Cockroach in the bathroom."}'
    )
    e = Extraction.model_validate_json(raw)
    assert e.topic == "cleanliness"
    assert e.severity == 4
    assert e.safety_flag is True
    assert e.safety_category == "hygiene"
    assert e.language == "en"


def test_flag_category_mismatch_rejected() -> None:
    with pytest.raises(ValidationError):
        Extraction(**payload(safety_flag=True, safety_category="none"))
    with pytest.raises(ValidationError):
        Extraction(**payload(safety_flag=False, safety_category="hygiene"))
    Extraction(**payload(safety_flag=False, safety_category="none"))


def test_bad_values_rejected() -> None:
    with pytest.raises(ValidationError):
        Extraction(**payload(topic="weather"))
    with pytest.raises(ValidationError):
        Extraction(**payload(severity=0))
    with pytest.raises(ValidationError):
        Extraction(**payload(severity=6))
    with pytest.raises(ValidationError):
        Extraction(**payload(language="fr"))
    with pytest.raises(ValidationError):
        Extraction(**payload(summary_en=""))
    with pytest.raises(ValidationError):
        Extraction(**payload(summary_en="x" * 501))
    with pytest.raises(ValidationError):
        Extraction(**payload(confidence=0.9))


def test_missing_field_rejected() -> None:
    data = payload()
    del data["language"]
    with pytest.raises(ValidationError):
        Extraction(**data)


def test_gold_labels_fit_schema_and_schema_is_closed() -> None:
    for review in load_gold():
        Extraction(
            topic=review.topic,
            severity=review.severity,
            safety_flag=review.safety_flag,
            safety_category=review.safety_category,
            language=review.language,
            summary_en=(review.gloss_en or review.text)[:500],
        )
    schema = Extraction.model_json_schema()
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == set(schema["properties"])
