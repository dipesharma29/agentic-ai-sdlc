"""Recall@5 of the current search against BM25 and the hybrid index.

Each case in the eval set is a query and the file(s) that answer it. A case counts
as found when any expected file is among the first five distinct files a method
returns. Three methods are compared:

- ``search_code``: the agents' current tool (poc/fix_agent/tools.py), keyword grep,
  ranked by how many words a line matches, first 30 lines as the agent sees them;
- ``bm25``: this index, keyword ranking only;
- ``hybrid``: this index, BM25 and embeddings fused with RRF.

Inside the container (Vertex embeddings)::

    docker exec poc-fix-agent-1 python -m code_index.eval

On the host, with the offline FakeEmbedder (it measures the plumbing, not meaning)::

    cd poc; python -m code_index.eval --fake
"""

import argparse
import importlib.util
import json
import os
from pathlib import Path

from .embedder import FakeEmbedder
from .index import CodeIndex

POC = Path(__file__).resolve().parents[1]
DEFAULT_REPO = os.getenv("TARGET_REPO", str(POC / "workspace" / "agentic-ai-sdlc"))
DEFAULT_SET = Path(__file__).with_name("eval_set.json")
TOP = 5


def _distinct(paths: list[str]) -> list[str]:
    return list(dict.fromkeys(paths))


def search_code_files(repo: Path):
    """The current tool, loaded from its path against this repo (its import needs no ADK)."""
    os.environ["TARGET_REPO"] = str(repo)
    spec = importlib.util.spec_from_file_location("eval_tools", POC / "fix_agent" / "tools.py")
    tools = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tools)

    def files(query: str) -> list[str]:
        matches = tools.search_code(query).get("matches", [])
        return _distinct(m.split(":", 1)[0] for m in matches)
    return files


def run(repo: Path, cases: list[dict], index: CodeIndex) -> dict:
    methods = {
        "search_code": search_code_files(repo),
        "bm25": lambda q: _distinct(r["path"] for r in index.search(q, k=40, mode="keyword")),
        "hybrid": lambda q: _distinct(r["path"] for r in index.search(q, k=40)),
    }
    found = {name: 0 for name in methods}
    rows = []
    for case in cases:
        row = {"query": case["query"]}
        for name, method in methods.items():
            top = method(case["query"])[:TOP]
            hit = any(e in top for e in case["expected"])
            found[name] += hit
            row[name] = hit
        rows.append(row)
    return {"cases": len(cases), "found": found, "rows": rows}


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--repo", default=DEFAULT_REPO)
    p.add_argument("--set", default=str(DEFAULT_SET), help="JSON list of {query, expected}")
    p.add_argument("--fake", action="store_true", help="offline FakeEmbedder instead of Vertex AI")
    args = p.parse_args(argv)

    repo = Path(args.repo).resolve()
    cases = json.loads(Path(args.set).read_text(encoding="utf-8"))
    index = CodeIndex(repo, embedder=FakeEmbedder() if args.fake else None)
    print("index:", json.dumps(index.build()))
    result = run(repo, cases, index)

    names = list(result["found"])
    print(f"\n{'query':60} " + " ".join(f"{n:>11}" for n in names))
    for row in result["rows"]:
        print(f"{row['query'][:60]:60} " + " ".join(f"{'hit' if row[n] else '-':>11}" for n in names))
    print(f"\nrecall@{TOP} over {result['cases']} queries"
          + (" (FakeEmbedder: hybrid is not meaningful)" if args.fake else ""))
    for n in names:
        hits, total = result["found"][n], result["cases"]
        print(f"  {n:12} {hits / total:.2f}  ({hits}/{total})")


if __name__ == "__main__":
    main()
