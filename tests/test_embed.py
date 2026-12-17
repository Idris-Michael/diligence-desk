"""nomic-embed-text needs its task prefixes, and a wrong-sized or truncated vector must fail loud
rather than land quietly in the index."""

from __future__ import annotations

import json

import httpx
import pytest

from diligence_desk.embed import HashEmbedder, OllamaEmbedder


def _embedder(dim: int, returned_dim: int, seen: list[dict[str, object]]) -> OllamaEmbedder:
    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content)
        seen.append(body)
        return httpx.Response(200, json={"embeddings": [[0.1] * returned_dim for _ in body["input"]]})

    e = OllamaEmbedder("http://ollama", "nomic-embed-text", dim, batch=2)
    e.client = httpx.Client(transport=httpx.MockTransport(handler))
    return e


def test_documents_and_queries_get_their_prefixes_and_are_batched() -> None:
    seen: list[dict[str, object]] = []
    e = _embedder(4, 4, seen)
    assert len(e.documents(["a", "b", "c"])) == 3
    e.query("which contracts need consent?")
    assert [b["input"] for b in seen] == [
        ["search_document: a", "search_document: b"],
        ["search_document: c"],
        ["search_query: which contracts need consent?"],
    ]
    assert all(b["truncate"] is False for b in seen)


def test_wrong_dimension_fails_loud() -> None:
    with pytest.raises(ValueError, match="expected 1 of dim 768"):
        _embedder(768, 384, []).query("x")


def test_hash_embedder_is_deterministic_and_never_zero() -> None:
    h = HashEmbedder(16)
    assert h.query("change of control") == h.documents(["change of control"])[0]
    assert any(h.query(""))
