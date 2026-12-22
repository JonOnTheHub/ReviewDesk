import pytest

from evals.gold import GoldReview
from evals.metrics import (
    Item,
    false_alarm_ids,
    field_accuracy,
    missed_ids,
    safety_score,
    slice_recall,
    wilson_interval,
)
from reviewdesk.extraction.schema import Extraction


def extraction(flag: bool, **overrides: object) -> Extraction:
    data: dict[str, object] = {
        "topic": "cleanliness",
        "severity": 3,
        "safety_flag": flag,
        "safety_category": "hygiene" if flag else "none",
        "language": "en",
        "summary_en": "x",
    }
    data.update(overrides)
    return Extraction(**data)


def item(
    gold_id: str,
    flag: bool,
    llm: Extraction | None,
    hits: list[str] | None = None,
    *,
    language: str = "en",
    tags: list[str] | None = None,
    topic: str = "cleanliness",
    severity: int = 3,
) -> Item:
    gold = GoldReview(
        id=gold_id,
        split="dev",
        text="text",
        language=language,
        gloss_en="gloss",
        topic=topic,
        severity=severity,
        safety_flag=flag,
        safety_category="hygiene" if flag else "none",
        tags=tags or [],
    )
    return Item(gold=gold, llm=llm, lexicon_hits=hits or [])


def test_safety_score_per_layer() -> None:
    items = [
        item("g001", True, extraction(True)),
        item("g002", True, extraction(False), ["gas"]),
        item("g003", True, extraction(False)),
        item("g004", False, extraction(True)),
        item("g005", False, extraction(False), ["mold"]),
    ]
    llm = safety_score(items, "llm")
    assert (llm.caught, llm.positives, llm.false_alarms, llm.negatives) == (1, 3, 1, 2)
    lexicon = safety_score(items, "lexicon")
    assert (lexicon.caught, lexicon.false_alarms) == (1, 1)
    combined = safety_score(items, "combined")
    assert (combined.caught, combined.positives, combined.false_alarms) == (2, 3, 2)
    assert combined.recall == pytest.approx(2 / 3)
    assert combined.false_alarm_rate == pytest.approx(1.0)
    assert missed_ids(items, "combined") == ["g003"]
    assert false_alarm_ids(items, "llm") == ["g004"]


def test_invalid_llm_output_counts_as_a_miss() -> None:
    items = [item("g001", True, None), item("g002", True, None, ["theft"])]
    assert safety_score(items, "llm").caught == 0
    assert safety_score(items, "combined").caught == 1
    assert missed_ids(items, "llm") == ["g001", "g002"]


def test_slice_recall() -> None:
    items = [
        item("g001", True, extraction(True), tags=["hidden_safety"]),
        item("g002", True, extraction(False), language="pcm", tags=["sarcasm"]),
        item("g003", True, extraction(True)),
        item("g004", False, extraction(True)),
    ]
    assert slice_recall(items, "combined") == {
        "language:en": (2, 2),
        "language:pcm": (0, 1),
        "tag:hidden_safety": (1, 1),
        "tag:sarcasm": (0, 1),
    }


def test_field_accuracy_ignores_invalid_outputs() -> None:
    items = [
        item("g001", False, extraction(False)),
        item(
            "g002",
            False,
            extraction(False, topic="noise", severity=4, language="pcm"),
            language="en",
        ),
        item("g003", True, None),
    ]
    assert field_accuracy(items) == {
        "topic": (1, 2),
        "severity_exact": (1, 2),
        "severity_within_1": (2, 2),
        "language": (1, 2),
        "safety_category": (2, 2),
    }


def test_wilson_interval() -> None:
    assert wilson_interval(0, 0) == (0.0, 0.0)
    low, high = wilson_interval(22, 24)
    assert 0.73 < low < 0.76
    assert 0.96 < high < 0.99
    assert wilson_interval(10, 10)[1] == 1.0
