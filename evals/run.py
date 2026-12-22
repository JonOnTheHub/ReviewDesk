import argparse
from dataclasses import dataclass
from typing import Any

from rich.console import Console
from rich.table import Table

from evals.cache import CachedResult, ExtractionCache, cache_key
from evals.gold import GoldReview, load_gold
from evals.metrics import (
    LAYERS,
    Item,
    false_alarm_ids,
    field_accuracy,
    missed_ids,
    safety_score,
    slice_recall,
    wilson_interval,
)
from reviewdesk.config import get_settings
from reviewdesk.extraction.extract import ChatClient, ExtractionInvalid, extract_review
from reviewdesk.extraction.lexicon import find_safety_hits
from reviewdesk.extraction.prompt import PROMPT_VERSION
from reviewdesk.llm.client import GroqClient, LlmError, LlmRateLimited, LlmResult

LAYER_NAMES = {"llm": "LLM", "lexicon": "Keyword list", "combined": "Combined"}


@dataclass
class RunOutcome:
    items: list[Item]
    pending: int
    requests_used: int
    cache_hits: int
    stopped: str | None


class CountingClient:
    def __init__(self, inner: ChatClient | None) -> None:
        self._inner = inner
        self.calls = 0

    def chat_json(self, **kwargs: Any) -> LlmResult:
        assert self._inner is not None
        self.calls += 1
        return self._inner.chat_json(**kwargs)


def run_eval(
    reviews: list[GoldReview],
    client: ChatClient | None,
    model: str,
    cache: ExtractionCache,
    budget: int,
) -> RunOutcome:
    counter = CountingClient(client)
    items: list[Item] = []
    cache_hits = 0
    pending = 0
    stopped: str | None = None
    can_call = client is not None
    for review in reviews:
        key = cache_key(model, PROMPT_VERSION, review.text)
        cached = cache.get(key)
        if cached is not None:
            cache_hits += 1
            extraction = cached.extraction
        else:
            if can_call and counter.calls >= budget:
                can_call = False
                stopped = "request budget reached"
            if not can_call:
                pending += 1
                stopped = stopped or "no LLM calls made (cache only)"
                continue
            try:
                extraction = extract_review(counter, model, review.text)
                cache.put(key, CachedResult(extraction))
            except ExtractionInvalid as exc:
                extraction = None
                cache.put(key, CachedResult(None, str(exc)))
            except LlmRateLimited as exc:
                can_call = False
                stopped = f"rate limited, retry after {exc.retry_after:.0f}s"
                pending += 1
                continue
            except LlmError as exc:
                can_call = False
                stopped = f"LLM error: {exc}"
                pending += 1
                continue
        hits = [hit.label for hit in find_safety_hits(review.text)]
        items.append(Item(gold=review, llm=extraction, lexicon_hits=hits))
    return RunOutcome(items, pending, counter.calls, cache_hits, stopped)


def percent(value: float) -> str:
    return f"{value:.0%}"


def render(outcome: RunOutcome, *, split: str, model: str, console: Console) -> None:
    items = outcome.items
    console.print(
        f"model={model}  prompt={PROMPT_VERSION}  split={split}  scored={len(items)}  "
        f"pending={outcome.pending}  requests={outcome.requests_used}  "
        f"cache hits={outcome.cache_hits}"
    )
    if outcome.stopped:
        console.print(f"[yellow]Stopped: {outcome.stopped}. Re-run later to continue.[/yellow]")
    if not items:
        console.print("No reviews scored yet.")
        return

    safety = Table(title="Safety detection")
    for column in (
        "Layer",
        "Caught",
        "Recall",
        "95% interval",
        "False alarms",
        "False alarm rate",
    ):
        safety.add_column(column)
    for layer in LAYERS:
        score = safety_score(items, layer)
        low, high = wilson_interval(score.caught, score.positives)
        safety.add_row(
            LAYER_NAMES[layer],
            f"{score.caught}/{score.positives}",
            percent(score.recall),
            f"{percent(low)}-{percent(high)}",
            f"{score.false_alarms}/{score.negatives}",
            percent(score.false_alarm_rate),
        )
    console.print(safety)

    slices = Table(title="Safety recall by slice (caught/total)")
    for column in ("Slice", "LLM", "Combined"):
        slices.add_column(column)
    llm_slices = slice_recall(items, "llm")
    combined_slices = slice_recall(items, "combined")
    for key, (_, total) in combined_slices.items():
        slices.add_row(
            key,
            f"{llm_slices[key][0]}/{total}",
            f"{combined_slices[key][0]}/{total}",
        )
    console.print(slices)

    accuracy = Table(title="Field accuracy (valid LLM outputs only)")
    for column in ("Field", "Correct", "Accuracy"):
        accuracy.add_column(column)
    for name, (correct, total) in field_accuracy(items).items():
        accuracy.add_row(
            name,
            f"{correct}/{total}",
            percent(correct / total) if total else "-",
        )
    console.print(accuracy)

    console.print(f"LLM misses: {', '.join(missed_ids(items, 'llm')) or 'none'}")
    console.print(f"Combined misses: {', '.join(missed_ids(items, 'combined')) or 'none'}")
    console.print(f"LLM false alarms: {', '.join(false_alarm_ids(items, 'llm')) or 'none'}")
    console.print(
        f"Combined false alarms: {', '.join(false_alarm_ids(items, 'combined')) or 'none'}"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score extraction against the gold set.")
    parser.add_argument("--split", choices=["dev", "test", "all"], default="dev")
    parser.add_argument("--budget", type=int, default=80, help="max LLM requests this run")
    args = parser.parse_args(argv)
    settings = get_settings()
    console = Console()
    if not settings.groq_model_extract:
        console.print("GROQ_MODEL_EXTRACT is not set.")
        return 2
    client: GroqClient | None = None
    if args.budget > 0:
        if not settings.groq_api_key:
            console.print("GROQ_API_KEY is not set (use --budget 0 to score from the cache only).")
            return 2
        client = GroqClient(settings.groq_api_key)
    reviews = [r for r in load_gold() if args.split == "all" or r.split == args.split]
    outcome = run_eval(reviews, client, settings.groq_model_extract, ExtractionCache(), args.budget)
    render(outcome, split=args.split, model=settings.groq_model_extract, console=console)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
