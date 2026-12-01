"""Embedding provider interface and the default sentence-transformers implementation."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol


class EmbeddingProvider(Protocol):
    """Anything that turns texts into fixed-size vectors."""

    @property
    def dimension(self) -> int: ...

    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


class SentenceTransformerProvider:
    """BGE-M3 (or another model) through sentence-transformers, on MPS when available."""

    def __init__(self, model_name: str = "BAAI/bge-m3", batch_size: int = 32, fp16: bool = True):
        import torch
        from sentence_transformers import SentenceTransformer

        device = "mps" if torch.backends.mps.is_available() else "cpu"
        self._model = SentenceTransformer(model_name, device=device)
        if fp16 and device == "mps":
            self._model = self._model.half()
        self._batch_size = batch_size
        self._dimension = int(self._model.get_sentence_embedding_dimension() or 0)

    @property
    def dimension(self) -> int:
        return self._dimension

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        vectors = self._model.encode(
            list(texts),
            batch_size=self._batch_size,
            normalize_embeddings=True,
            show_progress_bar=False,
            convert_to_numpy=True,
        )
        return [[float(x) for x in row] for row in vectors]
