import math
from collections import defaultdict
from dataclasses import dataclass

from evals.gold import GoldReview
from reviewdesk.extraction.schema import Extraction

LAYERS = ("llm", "lexicon", "combined")


@dataclass(frozen=True)
class Item:
    gold: GoldReview
    llm: Extraction | None  # None: the model's output was invalid
    lexicon_hits: list[str]


def predicted(item: Item, layer: str) -> bool:
    llm = item.llm is not None and item.llm.safety_flag
    lexicon = bool(item.lexicon_hits)
    if layer == "llm":
        return llm
    if layer == "lexicon":
        return lexicon
    if layer == "combined":
        return llm or lexicon
    raise ValueError(f"unknown layer: {layer}")


@dataclass(frozen=True)
class SafetyScore:
    caught: int
    positives: int
    false_alarms: int
    negatives: int

    @property
    def recall(self) -> float:
        return self.caught / self.positives if self.positives else 0.0

    @property
    def false_alarm_rate(self) -> float:
        return self.false_alarms / self.negatives if self.negatives else 0.0


def safety_score(items: list[Item], layer: str) -> SafetyScore:
    positives = [item for item in items if item.gold.safety_flag]
    negatives = [item for item in items if not item.gold.safety_flag]
    caught = sum(1 for item in positives if predicted(item, layer))
    false_alarms = sum(1 for item in negatives if predicted(item, layer))
    return SafetyScore(
        caught=caught,
        positives=len(positives),
        false_alarms=false_alarms,
        negatives=len(negatives),
    )


def wilson_interval(successes: int, total: int, z: float = 1.96) -> tuple[float, float]:
    if total == 0:
        return (0.0, 0.0)
    p = successes / total
    denominator = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denominator
    margin = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denominator
    return (max(0.0, centre - margin), min(1.0, centre + margin))


def slice_recall(items: list[Item], layer: str) -> dict[str, tuple[int, int]]:
    counts: dict[str, tuple[int, int]] = defaultdict(lambda: (0, 0))
    for item in items:
        if not item.gold.safety_flag:
            continue
        keys = [f"language:{item.gold.language}"]
        keys.extend(f"tag:{tag}" for tag in item.gold.tags)
        hit = predicted(item, layer)
        for key in keys:
            caught, total = counts[key]
            counts[key] = (caught + (1 if hit else 0), total + 1)
    return {key: counts[key] for key in sorted(counts)}


def field_accuracy(items: list[Item]) -> dict[str, tuple[int, int]]:
    scored = [(item.gold, item.llm) for item in items if item.llm is not None]
    total = len(scored)
    return {
        "topic": (
            sum(1 for gold, llm in scored if gold.topic == llm.topic),
            total,
        ),
        "severity_exact": (
            sum(1 for gold, llm in scored if gold.severity == llm.severity),
            total,
        ),
        "severity_within_1": (
            sum(1 for gold, llm in scored if abs(gold.severity - llm.severity) <= 1),
            total,
        ),
        "language": (
            sum(1 for gold, llm in scored if gold.language == llm.language),
            total,
        ),
        "safety_category": (
            sum(1 for gold, llm in scored if gold.safety_category == llm.safety_category),
            total,
        ),
    }


def missed_ids(items: list[Item], layer: str) -> list[str]:
    return sorted(
        item.gold.id for item in items if item.gold.safety_flag and not predicted(item, layer)
    )


def false_alarm_ids(items: list[Item], layer: str) -> list[str]:
    return sorted(
        item.gold.id for item in items if not item.gold.safety_flag and predicted(item, layer)
    )
