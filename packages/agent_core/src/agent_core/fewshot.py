"""Few-shot example retrieval for prompts. Examples come from data/eval/sql_examples.jsonl, which
is built from the dev split only, so retrieval never leaks test questions into prompts."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .config import REPO_ROOT
from .embeddings import EmbeddingProvider, HashingEmbedder, cosine

EXAMPLES_FILE = REPO_ROOT / "data" / "eval" / "sql_examples.jsonl"


class FewShotStore:
    def __init__(
        self, examples: list[dict[str, Any]], provider: EmbeddingProvider | None = None
    ) -> None:
        self.examples = examples
        self.provider = provider or HashingEmbedder()
        self._vectors = self.provider.embed([e["question"] for e in examples]) if examples else []

    @classmethod
    def from_file(
        cls, path: Path = EXAMPLES_FILE, provider: EmbeddingProvider | None = None
    ) -> FewShotStore:
        if not path.is_file():
            return cls([], provider)
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
        return cls(rows, provider)

    def retrieve(self, question: str, k: int = 3) -> list[dict[str, Any]]:
        if not self.examples:
            return []
        query = self.provider.embed([question])[0]
        scored = sorted(((cosine(query, v), i) for i, v in enumerate(self._vectors)), reverse=True)
        return [self.examples[i] for _, i in scored[:k]]

    @staticmethod
    def render(examples: list[dict[str, Any]]) -> str:
        """Renders retrieved examples for the {{examples}} slot of a prompt."""
        if not examples:
            return ""
        blocks = [
            f"Example question: {e['question']}\nExample answer: {json.dumps(e['spec'], separators=(',', ':'))}"
            for e in examples
            if "spec" in e
        ]
        return "Examples:\n" + "\n\n".join(blocks)
