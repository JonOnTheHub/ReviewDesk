import pytest

from evals.gold import load_gold
from reviewdesk.extraction.lexicon import find_safety_hits, normalize


def labels(text: str) -> list[str]:
    return [hit.label for hit in find_safety_hits(text)]


@pytest.mark.parametrize(
    ("text", "label", "category"),
    [
        ("There was a cockroach on my pillow.", "cockroach", "hygiene"),
        ("We got food poisoning after dinner.", "food_poisoning", "food_safety"),
        ("I got an electric shock from the tap.", "electric_shock", "fire_electrical"),
        ("Strong smell of gas in the corridor.", "gas", "fire_electrical"),
        ("The door has no lock.", "lock_problem", "security_theft"),
        ("The balcony railing was loose.", "loose_railing", "structural"),
        ("Cockroaches everywhere. Never again.", "cockroach", "hygiene"),
    ],
)
def test_detects_hazards(text: str, label: str, category: str) -> None:
    hits = find_safety_hits(text)
    assert [(h.label, h.category) for h in hits if h.label == label] == [(label, category)]


@pytest.mark.parametrize(
    "text",
    [
        "No cockroaches, no mold, no weird smells.",
        "I was nervous about bedbugs but found none at all.",
        "Honestly worried about food poisoning but I was fine all week.",
        "Didn't see any cockroaches during our stay.",
        "The smoke detector beeped all night.",
        "The view was sick and the pizza was the bomb.",
        "The hotel is next to the fire station.",
        "This hotel na fire! Everything sharp.",
    ],
)
def test_ignores_negated_and_slang(text: str) -> None:
    assert labels(text) == []


def test_negation_does_not_hide_real_hazards() -> None:
    assert "cockroach" in labels("Not clean, cockroaches everywhere")
    assert "cockroach" in labels("No problems except cockroaches")
    assert "smoke" in labels("Smoke came out of the socket")
    assert "felt_sick" in labels("I was sick all night")


def test_accent_stripping() -> None:
    assert normalize("Ẹ ṣé, ọ̀rọ̀ Yàrá") == "e se, oro yara"
    assert "collapse" in labels("The bed náà ṣẹ́ lulẹ̀ when my son jumped on it")


def test_lexicon_on_gold_set() -> None:
    reviews = load_gold()
    positives = [r for r in reviews if r.safety_flag]
    negatives = [r for r in reviews if not r.safety_flag]
    caught = sum(1 for r in positives if find_safety_hits(r.text))
    false_alarms = sum(1 for r in negatives if find_safety_hits(r.text))
    assert caught / len(positives) >= 0.9
    assert false_alarms <= 2
