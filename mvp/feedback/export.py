"""Export the feedback store as JSON lines: one decision per line, id included.

This is the hand-over format for a move to Firestore: each line is one document,
and its ``id`` is the document id. Run from ``mvp/``::

    python -m feedback.export --out feedback.jsonl

Without ``--out`` the lines go to standard output. The database is the one
``FEEDBACK_DB`` names, or ``mvp/data/feedback.db``.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import TextIO

from .store import Decision, FeedbackStore, SqliteFeedbackStore


def write_jsonl(store: FeedbackStore, out: TextIO) -> int:
    """Write every decision in store to out, one JSON object per line. Return the count.

    Args:
        store: The store to read.
        out: An open text stream.
    """
    count = 0
    for decision in store.all():
        out.write(json.dumps(decision.to_document(), ensure_ascii=False, sort_keys=True) + "\n")
        count += 1
    return count


def read_jsonl(path: str | Path) -> list[Decision]:
    """Read a JSON-lines export back into Decisions. Blank lines are skipped.

    Args:
        path: The file ``write_jsonl`` produced.
    """
    with open(path, encoding="utf-8") as f:
        return [Decision.from_document(json.loads(line)) for line in f if line.strip()]


def round_trip(source: FeedbackStore, target: FeedbackStore, path: str | Path) -> list[Decision]:
    """Export source to path, import the file into target, and return what was imported.

    Ids and timestamps are kept, so the target holds the same documents. This is the
    path a Firestore move takes, with a Firestore store as the target.

    Args:
        source: The store to export.
        target: The store to load into. Should start empty: a repeated id is refused.
        path: The JSON-lines file to write and read.
    """
    with open(path, "w", encoding="utf-8") as f:
        write_jsonl(source, f)
    decisions = read_jsonl(path)
    for decision in decisions:
        target.record(decision)
    return decisions


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point. Return the process exit code.

    Args:
        argv: Arguments without the program name. Defaults to ``sys.argv[1:]``.
    """
    parser = argparse.ArgumentParser(prog="python -m feedback.export", description=__doc__.splitlines()[0])
    parser.add_argument("--out", help="file to write (default: standard output)")
    parser.add_argument("--db", help="database file (default: FEEDBACK_DB or mvp/data/feedback.db)")
    args = parser.parse_args(argv)

    store = SqliteFeedbackStore(args.db)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            count = write_jsonl(store, f)
        print(f"Exported {count} decision(s) from {store.path} to {args.out}", file=sys.stderr)
    else:
        write_jsonl(store, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
