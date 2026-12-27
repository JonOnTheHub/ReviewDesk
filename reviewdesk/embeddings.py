import logging
from typing import Protocol

logger = logging.getLogger(__name__)


class Embedder(Protocol):
    model_name: str

    def embed(self, text: str) -> list[float]: ...


class LocalEmbedder:
    def __init__(self, model_name: str) -> None:
        # Imported here because it is a heavy optional dependency (the "ml" extra).
        from sentence_transformers import SentenceTransformer

        self.model_name = model_name
        self._model = SentenceTransformer(model_name, device="cpu")

    def embed(self, text: str) -> list[float]:
        return self._model.encode(text, normalize_embeddings=True).tolist()


def load_embedder(model_name: str) -> Embedder | None:
    try:
        return LocalEmbedder(model_name)
    except ImportError:
        logger.warning("sentence-transformers is not installed; embedding is disabled")
        return None
