"""Identifier-aware tokenizer and Okapi BM25. Standard library only.

``memberPrice``, ``member_price`` and ``MemberPrice`` all yield ``member`` and
``price``, so a plain-language query finds code whatever its naming style. The whole
identifier is kept as a token too (``member_price``), so an exact name still ranks
above a chance pairing of its parts.
"""

import math
import re
from collections import Counter

_WORD = re.compile(r"[A-Za-z0-9_]+")
# Splits one identifier part: "HTTPServerError2" -> HTTP, Server, Error, 2.
_PART = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")


def tokenize(text: str) -> list[str]:
    tokens = []
    for word in _WORD.findall(text):
        parts = [p.lower() for piece in word.split("_") for p in _PART.findall(piece)]
        tokens.extend(parts)
        whole = word.strip("_").lower()
        if len(parts) > 1 and whole:
            tokens.append(whole)
    return tokens


class BM25:
    """Okapi BM25 over pre-tokenized documents."""

    def __init__(self, docs: list[list[str]], k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.tf = [Counter(d) for d in docs]
        self.lengths = [len(d) for d in docs]
        self.avg = (sum(self.lengths) / len(docs)) if docs else 0.0
        df = Counter(t for counts in self.tf for t in counts)
        n = len(docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def scores(self, query: list[str]) -> list[float]:
        terms = [t for t in set(query) if t in self.idf]
        out = []
        for counts, length in zip(self.tf, self.lengths, strict=True):
            norm = self.k1 * (1 - self.b + self.b * length / self.avg) if self.avg else self.k1
            s = 0.0
            for t in terms:
                f = counts.get(t, 0)
                if f:
                    s += self.idf[t] * f * (self.k1 + 1) / (f + norm)
            out.append(s)
        return out

    def rank(self, query: list[str], k: int | None = None) -> list[int]:
        """Document indexes with a positive score, best first."""
        s = self.scores(query)
        order = sorted((i for i, v in enumerate(s) if v > 0), key=lambda i: -s[i])
        return order[:k] if k else order
