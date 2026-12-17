"""Embeddings. nomic-embed-text is trained with task prefixes, so documents and queries get theirs here,
in one place. `HashEmbedder` is for CI and smoke tests only: word hashes, no meaning, measures nothing."""

from __future__ import annotations

import hashlib
from typing import Protocol

import httpx

from diligence_desk.config import Settings

DOC_PREFIX = "search_document: "
QUERY_PREFIX = "search_query: "


class Embedder(Protocol):
    dim: int

    def documents(self, texts: list[str]) -> list[list[float]]: ...
    def query(self, text: str) -> list[float]: ...


class OllamaEmbedder:
    def __init__(self, url: str, model: str, dim: int, batch: int = 32, timeout_s: float = 120) -> None:
        self.url, self.model, self.dim, self.batch = url.rstrip("/"), model, dim, batch
        self.client = httpx.Client(timeout=timeout_s)

    def _embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), self.batch):
            # truncate=False: an over-long chunk is an error, not a silently shortened vector.
            res = self.client.post(
                f"{self.url}/api/embed",
                json={"model": self.model, "input": texts[i : i + self.batch], "truncate": False},
            )
            res.raise_for_status()
            vecs: list[list[float]] = res.json()["embeddings"]
            if len(vecs) != len(texts[i : i + self.batch]) or any(len(v) != self.dim for v in vecs):
                raise ValueError(
                    f"Ollama returned {len(vecs)} vectors of dim {len(vecs[0]) if vecs else 0}, "
                    f"expected {len(texts[i : i + self.batch])} of dim {self.dim}"
                )
            out += vecs
        return out

    def documents(self, texts: list[str]) -> list[list[float]]:
        return self._embed([DOC_PREFIX + t for t in texts])

    def query(self, text: str) -> list[float]:
        return self._embed([QUERY_PREFIX + text])[0]


class HashEmbedder:
    def __init__(self, dim: int = 768) -> None:
        self.dim = dim

    def _vec(self, text: str) -> list[float]:
        v = [0.0] * self.dim
        for word in text.lower().split():
            v[int(hashlib.sha256(word.encode()).hexdigest(), 16) % self.dim] += 1.0
        v[0] += 1e-3  # never the zero vector: cosine distance would be undefined
        return v

    def documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    def query(self, text: str) -> list[float]:
        return self._vec(text)


def make_embedder(settings: Settings) -> Embedder:
    if settings.embed_provider == "hash":
        return HashEmbedder(settings.embed_dim)
    return OllamaEmbedder(settings.ollama_url, settings.embed_model, settings.embed_dim)
