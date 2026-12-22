from pathlib import Path

from evals.cache import CachedResult, ExtractionCache, cache_key
from reviewdesk.extraction.schema import Extraction


def make_extraction() -> Extraction:
    return Extraction(
        topic="cleanliness",
        severity=4,
        safety_flag=True,
        safety_category="hygiene",
        language="pcm",
        summary_en="A cockroach was on the pillow.",
    )


def test_cache_key_depends_on_model_prompt_and_text() -> None:
    base = cache_key("m", "v1", "text")
    assert base == cache_key("m", "v1", "text")
    assert len(base) == 64
    assert base != cache_key("other", "v1", "text")
    assert base != cache_key("m", "v2", "text")
    assert base != cache_key("m", "v1", "other text")


def test_cache_roundtrip_and_reload(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "cache.jsonl"
    cache = ExtractionCache(path)
    assert cache.get("a") is None
    cache.put("a", CachedResult(make_extraction()))
    cache.put("b", CachedResult(None, "safety_flag must match safety_category"))
    reloaded = ExtractionCache(path)
    first = reloaded.get("a")
    second = reloaded.get("b")
    assert first is not None
    assert first.extraction == make_extraction()
    assert second is not None
    assert second.extraction is None
    assert second.error == "safety_flag must match safety_category"
    assert reloaded.get("missing") is None
    assert len(path.read_text(encoding="utf-8").splitlines()) == 2
