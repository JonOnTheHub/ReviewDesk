import io
from pathlib import Path
from typing import Any

from rich.console import Console

from evals.cache import ExtractionCache, cache_key
from evals.gold import GoldReview
from evals.run import render, run_eval
from reviewdesk.extraction.prompt import PROMPT_VERSION
from reviewdesk.llm.client import LlmRateLimited, LlmResult

FLAGGED = (
    '{"topic":"cleanliness","severity":4,"safety_flag":true,"safety_category":"hygiene",'
    '"language":"en","summary_en":"A cockroach was on the pillow."}'
)
CLEAN = (
    '{"topic":"staff_service","severity":1,"safety_flag":false,"safety_category":"none",'
    '"language":"en","summary_en":"Nice stay."}'
)
BAD_FLAG = (
    '{"topic":"cleanliness","severity":4,"safety_flag":true,"safety_category":"none",'
    '"language":"en","summary_en":"x"}'
)


class FakeClient:
    def __init__(self, outcomes: list[Any]) -> None:
        self.outcomes = list(outcomes)

    def chat_json(self, **kwargs: Any) -> LlmResult:
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return LlmResult(
            content=outcome,
            model=kwargs["model"],
            mode="strict",
            latency_ms=0,
            prompt_tokens=None,
            completion_tokens=None,
        )


def review(gold_id: str, text: str, flag: bool) -> GoldReview:
    return GoldReview(
        id=gold_id,
        split="dev",
        text=text,
        language="en",
        topic="cleanliness",
        severity=4 if flag else 1,
        safety_flag=flag,
        safety_category="hygiene" if flag else "none",
    )


REVIEWS = [
    review("g001", "A cockroach on my pillow", True),
    review("g002", "Nice room and friendly staff", False),
    review("g003", "Something weird crawled on me", True),
]


def test_run_scores_and_caches(tmp_path: Path) -> None:
    cache = ExtractionCache(tmp_path / "cache.jsonl")
    first = run_eval(REVIEWS, FakeClient([FLAGGED, CLEAN, FLAGGED]), "m", cache, budget=10)
    assert (first.requests_used, first.cache_hits, first.pending) == (3, 0, 0)
    assert first.stopped is None
    assert [i.gold.id for i in first.items] == ["g001", "g002", "g003"]
    assert first.items[0].lexicon_hits == ["cockroach"]
    assert first.items[2].lexicon_hits == []
    again = run_eval(REVIEWS, FakeClient([]), "m", ExtractionCache(tmp_path / "cache.jsonl"), 10)
    assert (again.requests_used, again.cache_hits, again.pending) == (0, 3, 0)
    assert [i.llm for i in again.items] == [i.llm for i in first.items]


def test_budget_leaves_reviews_pending(tmp_path: Path) -> None:
    cache = ExtractionCache(tmp_path / "cache.jsonl")
    outcome = run_eval(REVIEWS, FakeClient([FLAGGED, CLEAN]), "m", cache, budget=2)
    assert (outcome.requests_used, outcome.pending, len(outcome.items)) == (2, 1, 2)
    assert outcome.stopped == "request budget reached"


def test_rate_limit_stops_without_caching_the_failure(tmp_path: Path) -> None:
    cache = ExtractionCache(tmp_path / "cache.jsonl")
    client = FakeClient([FLAGGED, LlmRateLimited(7200.0)])
    outcome = run_eval(REVIEWS, client, "m", cache, budget=10)
    assert len(outcome.items) == 1
    assert outcome.pending == 2
    assert outcome.stopped == "rate limited, retry after 7200s"
    saved = ExtractionCache(tmp_path / "cache.jsonl")
    assert saved.get(cache_key("m", PROMPT_VERSION, REVIEWS[0].text)) is not None
    assert saved.get(cache_key("m", PROMPT_VERSION, REVIEWS[1].text)) is None


def test_invalid_output_is_cached_and_scored_as_a_miss(tmp_path: Path) -> None:
    path = tmp_path / "cache.jsonl"
    only = REVIEWS[:1]
    first = run_eval(only, FakeClient([BAD_FLAG, BAD_FLAG]), "m", ExtractionCache(path), budget=10)
    assert first.items[0].llm is None
    assert first.requests_used == 2
    again = run_eval(only, FakeClient([]), "m", ExtractionCache(path), budget=10)
    assert again.items[0].llm is None
    assert (again.requests_used, again.cache_hits) == (0, 1)


def test_render_prints_the_scorecard(tmp_path: Path) -> None:
    cache = ExtractionCache(tmp_path / "cache.jsonl")
    outcome = run_eval(REVIEWS, FakeClient([FLAGGED, CLEAN, FLAGGED]), "m", cache, budget=10)
    buffer = io.StringIO()
    render(outcome, split="dev", model="m", console=Console(file=buffer, width=120))
    text = buffer.getvalue()
    assert "Combined" in text
    assert "Recall" in text
    assert "LLM misses: none" in text
