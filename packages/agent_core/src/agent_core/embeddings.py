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


_STOPWORDS = frozenset(
    [
        "a",
        "an",
        "the",
        "of",
        "in",
        "on",
        "for",
        "to",
        "is",
        "was",
        "are",
        "were",
        "be",
        "by",
        "at",
        "and",
        "or",
        "with",
        "do",
        "does",
        "did",
        "me",
        "my",
        "we",
        "you",
        "i",
        "it",
        "this",
        "that",
        "what",
        "which",
        "how",
        "de",
        "da",
        "do",
        "das",
        "dos",
        "em",
        "no",
        "na",
        "nos",
        "nas",
        "o",
        "os",
        "as",
        "um",
        "uma",
        "para",
        "por",
        "e",
        "ou",
        "com",
        "que",
        "se",
        "qual",
        "foi",
    ]
)


class HashingEmbedder:
    """Dependency-free bag-of-words embedding (hashed, L2 normalized). It is the offline
    fallback for the intent router and the few-shot retrieval when the multilingual model is not
    loaded, and the provider used by unit tests. It matches shared words, not meaning."""

    def __init__(self, dimension: int = 512) -> None:
        self._dimension = dimension

    @property
    def dimension(self) -> int:
        return self._dimension

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        import hashlib
        import re
        import unicodedata

        out = []
        for text in texts:
            plain = "".join(
                c
                for c in unicodedata.normalize("NFKD", text.lower())
                if not unicodedata.combining(c)
            )
            vector = [0.0] * self._dimension
            for word in re.findall(r"[a-z0-9]+", plain):
                if word in _STOPWORDS:
                    continue
                digest = hashlib.md5(word.encode(), usedforsecurity=False).digest()  # noqa: S324
                vector[int.from_bytes(digest[:4], "little") % self._dimension] += 1.0
            norm = sum(x * x for x in vector) ** 0.5 or 1.0
            out.append([x / norm for x in vector])
        return out


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))
