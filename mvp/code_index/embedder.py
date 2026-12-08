"""Text embedders.

``Embedder`` is the interface the index needs. ``VertexEmbedder`` calls Vertex AI
through ``google-genai``, which is in the Docker image but not on the host, so it is
imported only when a ``VertexEmbedder`` is built. ``FakeEmbedder`` is deterministic
and offline, for tests.
"""

import hashlib
import math
import os
from typing import Protocol

from .bm25 import tokenize

# Checked against project ai-sdlc-515307 on 7 December 2026: gemini-embedding-001
# embeds a batch of 100 in one call at location "global" and accepts task types and
# output_dimensionality. gemini-embedding-2 answers a list with ONE vector (it treats
# the list as parts of a single input), so it does not fit the batched calls here.
DEFAULT_MODEL = "gemini-embedding-001"
DEFAULT_DIM = 768
BATCH = 100
MAX_CHARS = 8000  # about 2,000 tokens, the model's input limit; a longer chunk is cut


class Embedder(Protocol):
    name: str  # identifies the vectors; the cache keeps vectors per name

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


def _normalise(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vec))
    return [v / norm for v in vec] if norm else vec


class FakeEmbedder:
    """Hashes tokens into a fixed-size vector. Shared words mean similar vectors, which is
    enough to exercise the index; it knows nothing about meaning."""

    def __init__(self, dim: int = 64):
        self.dim = dim
        self.name = f"fake-{dim}"
        self.calls = 0      # embed_documents calls
        self.embedded = 0   # texts embedded by those calls

    def _vec(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        for token in tokenize(text):
            h = hashlib.sha256(token.encode()).digest()
            vec[int.from_bytes(h[:4], "big") % self.dim] += 1.0 if h[4] & 1 else -1.0
        return _normalise(vec)

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.calls += 1
        self.embedded += len(texts)
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)


class VertexEmbedder:
    """Vertex AI embeddings via google-genai, in batches, with the dev team's retry policy.

    Credentials and project come from the environment the agent already uses
    (GOOGLE_GENAI_USE_VERTEXAI, GOOGLE_CLOUD_PROJECT, GOOGLE_CLOUD_LOCATION,
    GOOGLE_APPLICATION_CREDENTIALS). The model comes from EMBED_MODEL.
    """

    def __init__(self, model: str | None = None, dim: int | None = None, batch: int = BATCH):
        from google import genai  # noqa: PLC0415 - lazy: not installed on the host
        from google.genai import types  # noqa: PLC0415

        self.model = model or os.getenv("EMBED_MODEL", DEFAULT_MODEL)
        self.dim = dim or int(os.getenv("EMBED_DIM", str(DEFAULT_DIM)))
        self.batch = batch
        self.name = f"{self.model}-{self.dim}"
        self._types = types
        # Same values as MODEL_RETRY in mvp/dev_team/agent.py: up to 5 attempts, about
        # 2, 4, 8, 16 s apart, only on transient codes. A 400 or 403 fails at once.
        retry = types.HttpRetryOptions(attempts=5, initial_delay=2.0, exp_base=2.0, max_delay=30.0,
                                       jitter=1.0, http_status_codes=[408, 429, 500, 502, 503, 504])
        self._client = genai.Client(http_options=types.HttpOptions(retry_options=retry))

    def _embed(self, texts: list[str], task: str) -> list[list[float]]:
        config = self._types.EmbedContentConfig(task_type=task, output_dimensionality=self.dim)
        out = []
        for i in range(0, len(texts), self.batch):
            part = [t[:MAX_CHARS] or " " for t in texts[i:i + self.batch]]
            result = self._client.models.embed_content(model=self.model, contents=part, config=config)
            if len(result.embeddings) != len(part):
                raise RuntimeError(f"{self.model} returned {len(result.embeddings)} vectors "
                                   f"for {len(part)} texts; it does not support batched input")
            out.extend(_normalise(list(e.values)) for e in result.embeddings)
        return out

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._embed(texts, "RETRIEVAL_DOCUMENT")

    def embed_query(self, text: str) -> list[float]:
        return self._embed([text], "CODE_RETRIEVAL_QUERY")[0]
