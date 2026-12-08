"""Reciprocal Rank Fusion. Standard library only.

RRF uses ranks, not scores, so BM25 scores and cosine similarities need no
normalising before they are combined: score(d) = sum over lists of 1 / (k + rank).
k = 60 is the value from the original paper (Cormack et al., 2009).
"""

from collections import defaultdict
from collections.abc import Hashable, Iterable


def rrf(rankings: Iterable[Iterable[Hashable]], k: int = 60) -> list[tuple[Hashable, float]]:
    """Fuse ranked lists (best first) into one list of (item, score), best first.

    Ties keep the order in which items were first seen, so the result is deterministic.
    """
    scores: dict[Hashable, float] = defaultdict(float)
    for ranking in rankings:
        for rank, item in enumerate(ranking, 1):
            scores[item] += 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda kv: -kv[1])
