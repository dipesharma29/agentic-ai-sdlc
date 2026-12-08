"""The hybrid index: chunks, BM25 and embeddings for one repository, cached on disk.

Cache: one sqlite3 file per repository under ``poc/workspace/.index/`` (or
``$CODE_INDEX_DIR``), holding

- ``vectors``: one embedding per (chunk sha, embedder name). A chunk whose text has not
  changed is never embedded twice, whatever commit or file it appears in. This is what
  makes rebuilds incremental.
- ``snapshots``: the chunk list for a commit. With a clean working tree at a commit
  already indexed, nothing is read from the repository at all.

An uncommitted change (the agent's own edits, mid-task) is always rescanned, and
only its new chunks are embedded; no snapshot is saved for a dirty tree.

Search ranks chunks twice, by BM25 and by cosine similarity to the query embedding,
and fuses the two rankings with RRF.
"""

import json
import math
import os
import sqlite3
import subprocess
import time
from array import array
from contextlib import closing
from pathlib import Path

from . import chunker
from .bm25 import BM25, tokenize
from .embedder import Embedder, VertexEmbedder
from .fuse import rrf

DEFAULT_CACHE = Path(__file__).resolve().parents[1] / "workspace" / ".index"
CANDIDATES = 50      # how deep each ranking goes before fusion
SNIPPET_LINES = 15
KEEP_SNAPSHOTS = 20

SCHEMA = """
CREATE TABLE IF NOT EXISTS vectors (sha TEXT, model TEXT, vec BLOB, PRIMARY KEY (sha, model));
CREATE TABLE IF NOT EXISTS snapshots (commit_id TEXT PRIMARY KEY, chunks TEXT, built REAL);
"""


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def _git(repo: Path, *args: str) -> str | None:
    try:
        r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, timeout=30,
                           check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


class CodeIndex:
    def __init__(self, repo: str | Path, embedder: Embedder | None = None,
                 cache_dir: str | Path | None = None):
        self.repo = Path(repo).resolve()
        self._embedder = embedder
        cache = Path(cache_dir or os.getenv("CODE_INDEX_DIR") or DEFAULT_CACHE)
        cache.mkdir(parents=True, exist_ok=True)
        self.db_path = cache / f"{self.repo.name}-{chunker.sha(str(self.repo))[:8]}.sqlite"
        self.chunks: list[dict] = []
        self.vectors: list[list[float]] = []
        self.bm25: BM25 | None = None

    @property
    def embedder(self) -> Embedder:
        if self._embedder is None:
            self._embedder = VertexEmbedder()
        return self._embedder

    def _state(self) -> tuple[str | None, bool]:
        """(HEAD commit or None, whether the working tree has uncommitted changes)."""
        head = _git(self.repo, "rev-parse", "HEAD")
        status = _git(self.repo, "status", "--porcelain")
        if head is None or status is None:
            return None, True
        return head.strip(), bool(status.strip())

    def build(self) -> dict:
        """Load or (re)build the index for the repository as it is now. Returns counts."""
        started = time.monotonic()
        commit, dirty = self._state()
        model = self.embedder.name
        with closing(sqlite3.connect(self.db_path)) as db, db:
            db.executescript(SCHEMA)
            row = None
            if commit and not dirty:
                row = db.execute("SELECT chunks FROM snapshots WHERE commit_id = ?", (commit,)).fetchone()
            chunks = json.loads(row[0]) if row else chunker.chunk_repo(self.repo)
            if commit and not dirty and not row:
                db.execute("INSERT OR REPLACE INTO snapshots VALUES (?, ?, ?)",
                           (commit, json.dumps(chunks), time.time()))
                db.execute("DELETE FROM snapshots WHERE commit_id NOT IN (SELECT commit_id FROM "
                           "snapshots ORDER BY built DESC LIMIT ?)", (KEEP_SNAPSHOTS,))

            shas = sorted({c["sha"] for c in chunks})
            have = {}
            for i in range(0, len(shas), 500):  # stay under sqlite's parameter limit
                part = shas[i:i + 500]
                marks = ",".join("?" * len(part))
                query = f"SELECT sha, vec FROM vectors WHERE model = ? AND sha IN ({marks})"
                for sha, blob in db.execute(query, (model, *part)):
                    have[sha] = array("f", blob).tolist()
            missing = [s for s in shas if s not in have]
            if missing:
                text = {c["sha"]: c["text"] for c in chunks}
                new = self.embedder.embed_documents([text[s] for s in missing])
                for sha, vec in zip(missing, new, strict=True):
                    have[sha] = vec
                db.executemany("INSERT OR REPLACE INTO vectors VALUES (?, ?, ?)",
                               [(s, model, array("f", have[s]).tobytes()) for s in missing])

        self.chunks = chunks
        self.vectors = [have[c["sha"]] for c in chunks]
        self.bm25 = BM25([tokenize(f'{c["path"]}\n{c["text"]}') for c in chunks])
        return {"commit": commit, "dirty": dirty, "from_snapshot": bool(row), "chunks": len(chunks),
                "embedded": len(missing), "reused": len(shas) - len(missing),
                "seconds": round(time.monotonic() - started, 2)}

    def keyword_ranking(self, query: str, depth: int = CANDIDATES) -> list[int]:
        return self.bm25.rank(tokenize(query), depth)

    def vector_ranking(self, query: str, depth: int = CANDIDATES) -> list[int]:
        q = self.embedder.embed_query(query)
        sims = [cosine(q, v) for v in self.vectors]
        return sorted(range(len(sims)), key=lambda i: -sims[i])[:depth]

    def search(self, query: str, k: int = 8, mode: str = "hybrid") -> list[dict]:
        """Top k chunks for a plain-language or keyword query.

        mode: "hybrid" (BM25 and embeddings, fused), "keyword" (BM25 only) or
        "semantic" (embeddings only). Builds the index on first use; call ``build()``
        again to pick up later changes to the repository.
        """
        if self.bm25 is None:
            self.build()
        if not self.chunks:
            return []
        rankings = []
        if mode in ("hybrid", "keyword"):
            rankings.append(self.keyword_ranking(query))
        if mode in ("hybrid", "semantic"):
            rankings.append(self.vector_ranking(query))
        if not rankings:
            raise ValueError(f"mode must be hybrid, keyword or semantic, not {mode!r}")
        results = []
        for i, score in rrf(rankings)[:k]:
            c = self.chunks[i]
            snippet = "\n".join(c["text"].splitlines()[:SNIPPET_LINES])
            results.append({"path": c["path"], "start": c["start"], "end": c["end"],
                            "snippet": snippet, "score": round(score, 5)})
        return results
