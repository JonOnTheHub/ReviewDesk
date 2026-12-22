import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from reviewdesk.extraction.schema import Extraction

CACHE_PATH = Path(__file__).resolve().parent / ".cache" / "extractions.jsonl"


def cache_key(model: str, prompt_version: str, text: str) -> str:
    return hashlib.sha256(f"{model}\n{prompt_version}\n{text}".encode()).hexdigest()


@dataclass(frozen=True)
class CachedResult:
    extraction: Extraction | None  # None means the model's output stayed invalid
    error: str | None = None


class ExtractionCache:
    def __init__(self, path: Path = CACHE_PATH) -> None:
        self.path = path
        self._records: dict[str, CachedResult] = {}
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                data = json.loads(line)
                raw = data["extraction"]
                extraction = Extraction.model_validate(raw) if raw is not None else None
                self._records[data["key"]] = CachedResult(extraction, data.get("error"))

    def get(self, key: str) -> CachedResult | None:
        return self._records.get(key)

    def put(self, key: str, result: CachedResult) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        record = {
            "key": key,
            "extraction": result.extraction.model_dump() if result.extraction else None,
            "error": result.error,
        }
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        self._records[key] = result
