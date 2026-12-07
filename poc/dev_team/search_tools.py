"""semantic_search: the hybrid code index (poc/code_index/) as an agent tool.

search_code finds exact words. semantic_search finds code by meaning ("where is the
member discount applied") by fusing BM25 keyword ranking with Vertex AI embeddings.
Agents get both: identifiers are best found exactly, intent is best found by meaning.

The index is cached per commit and rebuilt incrementally, so only changed code is
embedded again. Any failure (no embedding access, a quota error) comes back as an
error dict that points the agent at search_code; the tool never raises.
"""

import functools
import logging

from code_index.index import CodeIndex

from fix_agent import tools

log = logging.getLogger(__name__)
MAX_RESULTS = 15


@functools.cache
def _index() -> CodeIndex:
    """One index per process, for the repository the agents work on."""
    return CodeIndex(tools.REPO)


def semantic_search(query: str, max_results: int = 8) -> dict:
    """Find code by meaning, for a question in plain words. Returns the best matching
    pieces of code (whole functions or classes where it can) with their file and line
    range. Use search_code instead for an exact name, string or identifier.

    Args:
        query: what you are looking for, in plain words, e.g. 'where the member discount
            is applied to a price'.
        max_results: how many pieces to return, at most 15.
    """
    if not query.strip():
        return {"status": "error", "message": "Give a query in plain words."}
    try:
        index = _index()
        build = index.build()  # picks up uncommitted edits; unchanged code is not re-embedded
        hits = index.search(query, k=max(1, min(int(max_results), MAX_RESULTS)))
    except Exception as e:  # noqa: BLE001 - a dead end would end the agent's turn
        log.exception("semantic_search failed")
        return {"status": "error", "message": f"Semantic search is unavailable ({type(e).__name__}). "
                                              "Use search_code with keywords instead."}
    if not hits:
        return {"status": "success", "matches": [], "searched": tools._repo_id()}
    return {"status": "success", "chunks_indexed": build["chunks"],
            "matches": [{"location": f"{h['path']}:{h['start']}-{h['end']}",
                         "snippet": h["snippet"]} for h in hits]}
