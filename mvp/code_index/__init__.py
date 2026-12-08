"""Hybrid code search: BM25 keywords plus embeddings, fused with Reciprocal Rank Fusion.

Everything here except ``embedder.VertexEmbedder`` runs on the standard library, and
that one imports ``google.genai`` only when it is constructed. So the package (and its
tests, with ``FakeEmbedder``) imports anywhere, including the Windows host where ADK
cannot be installed.

    from code_index import CodeIndex
    hits = CodeIndex("/app/poc/workspace/agentic-ai-sdlc").search("where is GST added")
"""

from .embedder import Embedder, FakeEmbedder, VertexEmbedder
from .index import CodeIndex

__all__ = ["CodeIndex", "Embedder", "FakeEmbedder", "VertexEmbedder"]
