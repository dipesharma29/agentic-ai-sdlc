"""Split a repository into searchable chunks. Standard library only.

Python files are split with ``ast`` along top-level functions and classes, so a hit
points at a whole definition. Whatever is left at module level (imports, constants,
``if __name__ == "__main__":``) becomes one more chunk. A class longer than
``MAX_CLASS_LINES`` is split further: each method is its own chunk and the rest of
the class body is one.

Every other text file is cut into ``WINDOW``-line windows overlapping by ``OVERLAP``
lines, so a match near a window edge is still seen with its context.

Each chunk is a dict: ``path`` (repo-relative, POSIX), ``start`` and ``end`` (1-based,
inclusive line numbers), ``text`` and ``sha`` (SHA-256 of the text, the cache key for
its embedding).
"""

import ast
import hashlib
from pathlib import Path

# Same set as mvp/dev_team/tools.py, which cannot be imported here without its
# TARGET_REPO side effects. tests/test_code_index.py checks the two stay equal.
SKIP_DIRS = {".git", "node_modules", "target", "build", "dist", "__pycache__", ".venv",
             ".pytest_cache", ".ruff_cache", ".mypy_cache", ".tox"}
WINDOW = 60
OVERLAP = 10
MAX_CLASS_LINES = 80
MAX_FILE_BYTES = 1_000_000  # bigger than this is data or generated, not code to read


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _chunk(path: str, lines: list[str], start: int, end: int) -> dict:
    text = "\n".join(lines[start - 1:end])
    return {"path": path, "start": start, "end": end, "text": text, "sha": sha(text)}


def read_text(file: Path) -> str | None:
    """The file's text, or None if it is binary, too big or unreadable."""
    try:
        if file.stat().st_size > MAX_FILE_BYTES:
            return None
        data = file.read_bytes()
    except OSError:
        return None
    if b"\0" in data[:8192]:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def iter_files(root: Path):
    """Yield (relative POSIX path, text) for every readable text file under root."""
    root = Path(root)
    for file in sorted(root.rglob("*")):
        rel = file.relative_to(root)
        if SKIP_DIRS & set(rel.parts) or not file.is_file():
            continue
        text = read_text(file)
        if text is not None:
            yield rel.as_posix(), text


def chunk_windows(path: str, text: str, window: int = WINDOW, overlap: int = OVERLAP) -> list[dict]:
    lines = text.splitlines()
    chunks = []
    step = window - overlap
    start = 1
    while start <= len(lines):
        end = min(start + window - 1, len(lines))
        if any(line.strip() for line in lines[start - 1:end]):
            chunks.append(_chunk(path, lines, start, end))
        if end == len(lines):
            break
        start += step
    return chunks


def _span(node: ast.AST) -> tuple[int, int]:
    """First and last line of a definition, decorators included."""
    first = min([node.lineno, *(d.lineno for d in getattr(node, "decorator_list", []))])
    return first, node.end_lineno


def _remainder(path: str, lines: list[str], start: int, end: int, taken: set[int]) -> dict | None:
    """The lines in start..end not covered by another chunk, as one chunk."""
    rest = [n for n in range(start, end + 1) if n not in taken and lines[n - 1].strip()]
    if not rest:
        return None
    text = "\n".join(lines[n - 1] for n in rest)
    return {"path": path, "start": rest[0], "end": rest[-1], "text": text, "sha": sha(text)}


def chunk_python(path: str, text: str) -> list[dict]:
    """Function and class chunks, plus the module-level remainder. Falls back to windows
    when the file does not parse."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return chunk_windows(path, text)
    lines = text.splitlines()
    defs = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
    chunks, taken = [], set()
    for node in tree.body:
        if not isinstance(node, defs):
            continue
        first, last = _span(node)
        taken.update(range(first, last + 1))
        methods = [n for n in node.body if isinstance(n, defs)] if isinstance(node, ast.ClassDef) else []
        if last - first + 1 <= MAX_CLASS_LINES or not methods:
            chunks.append(_chunk(path, lines, first, last))
            continue
        inner = set()
        for method in methods:
            m_first, m_last = _span(method)
            inner.update(range(m_first, m_last + 1))
            chunks.append(_chunk(path, lines, m_first, m_last))
        rest = _remainder(path, lines, first, last, inner)
        if rest:
            chunks.append(rest)
    rest = _remainder(path, lines, 1, len(lines), taken)
    if rest:
        chunks.append(rest)
    return sorted(chunks, key=lambda c: (c["start"], c["end"]))


def chunk_file(path: str, text: str) -> list[dict]:
    return chunk_python(path, text) if path.endswith(".py") else chunk_windows(path, text)


def chunk_repo(root: Path) -> list[dict]:
    return [c for path, text in iter_files(root) for c in chunk_file(path, text)]
