"""Tests for poc/code_index, the hybrid code-search index.

Offline: every test uses FakeEmbedder and a throwaway git repository, so nothing here
needs google-genai or credentials. Run from the repository root::

    python -m unittest discover -s poc/tests -q
"""

import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

POC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(POC))

from code_index import chunker  # noqa: E402
from code_index.bm25 import BM25, tokenize  # noqa: E402
from code_index.embedder import FakeEmbedder  # noqa: E402
from code_index.fuse import rrf  # noqa: E402
from code_index.index import CodeIndex, cosine  # noqa: E402

PRICING = '''"""Price rules."""

import math

RATE = 18


def member_price(price, discount):
    """Price after the member discount."""
    return price * (100 - discount) // 100


@staticmethod
def format_inr(amount):
    return f"Rs {amount}"


class Cart:
    def total(self):
        return 0


if __name__ == "__main__":
    print(member_price(100, 10))
'''


def git(repo, *args):
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


class ChunkerTests(unittest.TestCase):
    def test_python_split_into_definitions_and_remainder(self):
        chunks = chunker.chunk_python("pricing.py", PRICING)
        spans = [(c["start"], c["end"]) for c in chunks]
        # remainder (docstring, import, RATE, __main__) starts at line 1, ends at the last line
        self.assertEqual(spans, [(1, 24), (8, 10), (13, 15), (18, 20)])
        self.assertTrue(chunks[1]["text"].startswith("def member_price"))
        self.assertTrue(chunks[2]["text"].startswith("@staticmethod"), "decorator belongs to its function")
        remainder = chunks[0]["text"]
        self.assertIn("import math", remainder)
        self.assertIn('if __name__ == "__main__":', remainder)
        self.assertNotIn("def member_price", remainder)

    def test_long_class_is_split_by_method(self):
        body = "".join(f"    def m{i}(self):\n" + "        x = 1\n" * 20 + "\n" for i in range(5))
        text = "class Big:\n    NAME = 'big'\n\n" + body
        chunks = chunker.chunk_python("big.py", text)
        starts = [c["text"].splitlines()[0] for c in chunks]
        self.assertEqual(starts, ["class Big:", *(f"    def m{i}(self):" for i in range(5))])
        self.assertIn("NAME = 'big'", chunks[0]["text"])

    def test_unparsable_python_falls_back_to_windows(self):
        chunks = chunker.chunk_python("bad.py", "def broken(:\n" * 70)
        self.assertEqual([(c["start"], c["end"]) for c in chunks], [(1, 60), (51, 70)])

    def test_text_windows_overlap(self):
        text = "\n".join(f"line {i}" for i in range(1, 131))
        spans = [(c["start"], c["end"]) for c in chunker.chunk_windows("notes.md", text)]
        self.assertEqual(spans, [(1, 60), (51, 110), (101, 130)])

    def test_short_file_is_one_window(self):
        spans = [(c["start"], c["end"]) for c in chunker.chunk_windows("a.txt", "a\nb\nc")]
        self.assertEqual(spans, [(1, 3)])

    def test_sha_is_content_hash(self):
        a = chunker.chunk_windows("a.txt", "same text")[0]
        b = chunker.chunk_windows("b.txt", "same text")[0]
        self.assertEqual(a["sha"], b["sha"])
        self.assertEqual(set(a), {"path", "start", "end", "text", "sha"})

    def test_skips_binaries_and_skip_dirs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "keep.txt").write_text("hello", encoding="utf-8")
            (root / "image.png").write_bytes(b"\x89PNG\0\0binary")
            for d in ("node_modules", ".git", "__pycache__"):
                (root / d).mkdir()
                (root / d / "x.txt").write_text("hidden", encoding="utf-8")
            self.assertEqual([p for p, _ in chunker.iter_files(root)], ["keep.txt"])

    def test_skip_dirs_match_the_agent_tools(self):
        spec = importlib.util.spec_from_file_location("tools_for_skip_dirs", POC / "fix_agent" / "tools.py")
        tools = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tools)
        self.assertEqual(chunker.SKIP_DIRS, tools.SKIP_DIRS)


class TokenizerTests(unittest.TestCase):
    def test_camel_and_snake_case_split(self):
        self.assertEqual(tokenize("memberPrice"), ["member", "price", "memberprice"])
        self.assertEqual(tokenize("member_price"), ["member", "price", "member_price"])
        self.assertEqual(tokenize("MemberPrice"), ["member", "price", "memberprice"])

    def test_acronyms_and_digits(self):
        self.assertEqual(tokenize("HTTPServerError2"), ["http", "server", "error", "2", "httpservererror2"])

    def test_plain_words_lowercased_without_duplicates(self):
        self.assertEqual(tokenize("Add GST, then round."), ["add", "gst", "then", "round"])


class BM25Tests(unittest.TestCase):
    def test_ranks_more_relevant_document_first(self):
        docs = [tokenize(t) for t in (
            "def format_inr(amount): digit grouping for rupees",
            "def member_price(price, discount): apply member discount to price",
            "def render(page): write html",
        )]
        bm = BM25(docs)
        self.assertEqual(bm.rank(tokenize("member discount price")), [1])
        self.assertEqual(bm.rank(tokenize("price"))[0], 1)

    def test_rare_term_outweighs_common_term(self):
        docs = [tokenize(t) for t in ("price price tax", "price gst", "price", "price")]
        bm = BM25(docs)
        self.assertEqual(bm.rank(tokenize("price gst"))[0], 1)

    def test_no_match_scores_zero(self):
        bm = BM25([tokenize("alpha beta")])
        self.assertEqual(bm.rank(tokenize("gamma")), [])
        self.assertEqual(BM25([]).rank(["x"]), [])


class FuseTests(unittest.TestCase):
    def test_item_in_both_lists_wins(self):
        fused = rrf([["a", "b", "c"], ["b", "d", "e"]])
        self.assertEqual([item for item, _ in fused][:2], ["b", "a"])
        self.assertAlmostEqual(dict(fused)["b"], 1 / 62 + 1 / 61)
        self.assertAlmostEqual(dict(fused)["a"], 1 / 61)

    def test_k_is_60_and_order_is_deterministic(self):
        fused = rrf([["x", "y"], ["y", "x"]])
        self.assertEqual([i for i, _ in fused], ["x", "y"])
        self.assertAlmostEqual(fused[0][1], 1 / 61 + 1 / 62)

    def test_cosine(self):
        self.assertAlmostEqual(cosine([1, 0], [1, 0]), 1.0)
        self.assertAlmostEqual(cosine([1, 0], [0, 2]), 0.0)
        self.assertEqual(cosine([0, 0], [1, 1]), 0.0)


class IndexTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.repo = self.tmp / "repo"
        self.cache = self.tmp / "cache"
        (self.repo / "src").mkdir(parents=True)
        (self.repo / "src" / "pricing.py").write_text(PRICING, encoding="utf-8")
        (self.repo / "README.md").write_text("Clinic site. Builds the services page.\n", encoding="utf-8")
        git(self.repo, "init", "-q")
        git(self.repo, "-c", "user.email=t@t", "-c", "user.name=t", "add", ".")
        git(self.repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "init")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def commit(self, msg="change"):
        git(self.repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qam", msg)

    def index(self, embedder=None):
        return CodeIndex(self.repo, embedder=embedder or FakeEmbedder(), cache_dir=self.cache)

    def test_search_returns_fused_results(self):
        hits = self.index().search("member discount price", k=3)
        self.assertEqual(hits[0]["path"], "src/pricing.py")
        self.assertEqual((hits[0]["start"], hits[0]["end"]), (8, 10))
        self.assertEqual(set(hits[0]), {"path", "start", "end", "snippet", "score"})
        self.assertTrue(hits[0]["snippet"].startswith("def member_price"))
        self.assertLessEqual(len(hits), 3)

    def test_keyword_and_semantic_modes(self):
        idx = self.index()
        self.assertEqual(idx.search("format_inr", mode="keyword")[0]["start"], 13)
        self.assertTrue(idx.search("format inr", mode="semantic"))
        with self.assertRaises(ValueError):
            idx.search("x", mode="other")

    def test_cache_reused_for_same_commit(self):
        first = self.index().build()
        self.assertFalse(first["from_snapshot"])
        self.assertEqual(first["embedded"], first["chunks"])

        fake = FakeEmbedder()
        second = self.index(fake).build()
        self.assertTrue(second["from_snapshot"])
        self.assertEqual(second["embedded"], 0)
        self.assertEqual(fake.calls, 0, "nothing re-embedded")
        self.assertEqual(second["chunks"], first["chunks"])

    def test_incremental_rebuild_embeds_only_changed_chunks(self):
        self.index().build()
        path = self.repo / "src" / "pricing.py"
        path.write_text(PRICING.replace('return f"Rs {amount}"', 'return f"INR {amount}"'),
                        encoding="utf-8")
        fake = FakeEmbedder()
        dirty = self.index(fake).build()
        self.assertTrue(dirty["dirty"])
        self.assertFalse(dirty["from_snapshot"])
        self.assertEqual(dirty["embedded"], 1, "only format_inr changed")
        self.assertEqual(fake.embedded, 1)

        self.commit()
        fake = FakeEmbedder()
        clean = self.index(fake).build()
        self.assertFalse(clean["dirty"])
        self.assertFalse(clean["from_snapshot"], "new commit, new snapshot")
        self.assertEqual(clean["embedded"], 0, "its vector was cached while dirty")

    def test_different_embedder_gets_its_own_vectors(self):
        self.index().build()
        other = self.index(FakeEmbedder(dim=32)).build()
        self.assertEqual(other["embedded"], other["chunks"])

    def test_search_sees_changes_after_rebuild(self):
        idx = self.index()
        idx.build()
        (self.repo / "src" / "tax.py").write_text("def add_gst(amount):\n    return amount\n",
                                                  encoding="utf-8")
        self.assertNotIn("src/tax.py", [h["path"] for h in idx.search("add gst")])
        idx.build()
        self.assertEqual(idx.search("add gst")[0]["path"], "src/tax.py")

    def test_works_outside_git(self):
        plain = self.tmp / "plain"
        plain.mkdir()
        (plain / "a.py").write_text("def hello():\n    return 1\n", encoding="utf-8")
        stats = CodeIndex(plain, embedder=FakeEmbedder(), cache_dir=self.cache).build()
        self.assertIsNone(stats["commit"])
        self.assertEqual(stats["chunks"], 1)

    def test_cache_dir_from_environment(self):
        os.environ["CODE_INDEX_DIR"] = str(self.tmp / "envcache")
        try:
            idx = CodeIndex(self.repo, embedder=FakeEmbedder())
        finally:
            del os.environ["CODE_INDEX_DIR"]
        self.assertEqual(idx.db_path.parent, self.tmp / "envcache")


if __name__ == "__main__":
    unittest.main()
