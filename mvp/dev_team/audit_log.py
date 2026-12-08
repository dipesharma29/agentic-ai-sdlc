"""The audit trail's storage and redaction, with no ADK in sight.

One JSON object per line, one file per session, under AUDIT_DIR (default mvp/runs/,
git-ignored). audit.py, the ADK plugin, decides *what* to record; this module decides
*how*: every record is timestamped, numbered, redacted and size-capped before it is
written. Standard library only, so CI tests it with nothing installed.
"""

import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path

DEFAULT_DIR = Path(__file__).resolve().parents[1] / "runs"
MAX_STRING = 1500
MAX_ITEMS = 50
REDACTED = "***"
# Keys whose values are never written, whatever they hold.
SECRET_KEY = re.compile(r"token|secret|password|passwd|authorization|api[_-]?key|credential",
                        re.IGNORECASE)
# Values that look like credentials, wherever they appear.
SECRET_VALUE = re.compile(r"(gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}"
                          r"|Bearer\s+[A-Za-z0-9._\-]+|AIza[0-9A-Za-z_\-]{30,}"
                          r"|-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----)")
# Keys SECRET_KEY would match that hold counts, not secrets.
NOT_SECRET = frozenset({"prompt_tokens", "output_tokens", "total_tokens"})
SAFE_ID = re.compile(r"[^A-Za-z0-9_.-]")


def _known_secrets() -> list[str]:
    """Secret values from this process's environment, so they are removed even when they
    appear inside ordinary text, such as a git error message."""
    values = [os.getenv("GITHUB_TOKEN", ""), os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "")]
    return [v for v in values if len(v) >= 8]


def redact(value, secrets: list[str] | None = None):
    """A copy of value that is safe to write: secret keys and values masked, long strings
    and long lists cut, anything else turned into text.

    Args:
        value: any JSON-like value (dict, list, str, number, bool, None) or other object.
        secrets: exact secret strings to mask; defaults to those in the environment.
    """
    secrets = _known_secrets() if secrets is None else secrets
    if isinstance(value, dict):
        return {str(k): (REDACTED if SECRET_KEY.search(str(k)) and str(k) not in NOT_SECRET
                         else redact(v, secrets))
                for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        items = [redact(v, secrets) for v in value[:MAX_ITEMS]]
        if len(value) > MAX_ITEMS:
            items.append(f"... {len(value) - MAX_ITEMS} more")
        return items
    if value is None or isinstance(value, (bool, int, float)):
        return value
    text = str(value)
    for secret in secrets:
        text = text.replace(secret, REDACTED)
    text = SECRET_VALUE.sub(REDACTED, text)
    if len(text) > MAX_STRING:
        text = f"{text[:MAX_STRING]}... [{len(text) - MAX_STRING} more characters]"
    return text


class AuditLog:
    """Appends redacted records to <dir>/<session_id>.jsonl. Writing never raises: an audit
    failure is printed once and the run goes on."""

    def __init__(self, directory: str | os.PathLike | None = None):
        self.dir = Path(directory or os.getenv("AUDIT_DIR") or DEFAULT_DIR)
        self._seq: dict[str, int] = {}
        self._warned = False

    def path(self, session_id: str) -> Path:
        """The log file for one session. The id is reduced to safe characters."""
        return self.dir / f"{SAFE_ID.sub('_', session_id or 'unknown')}.jsonl"

    def write(self, session_id: str, event: str, **fields) -> dict | None:
        """Append one record and return it as written.

        Args:
            session_id: the ADK session the record belongs to.
            event: what happened, e.g. "tool_call" or "human_decision".
            **fields: the details; redacted before writing.
        """
        seq = self._seq.get(session_id, 0) + 1
        self._seq[session_id] = seq
        record = {"ts": datetime.now(UTC).isoformat(timespec="milliseconds"), "seq": seq,
                  "event": event, **redact(fields)}
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            with self.path(session_id).open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
        except OSError as e:
            if not self._warned:
                print(f"audit log: could not write to {self.dir}: {e}")
                self._warned = True
            return None
        return record


def read(path: str | os.PathLike) -> list[dict]:
    """All records of one session's log, in order. Lines that are not JSON are skipped.

    Args:
        path: a .jsonl file written by AuditLog.
    """
    records = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return records
