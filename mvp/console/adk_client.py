"""A small client for ADK's REST API, the same calls as mvp/call_agent.py.

Standard library only. Every failure to reach ADK, or an answer ADK refuses, raises
AdkError, which the server turns into a 502 "ADK unreachable" (or a clear 4xx) instead of
a stack trace. A session ADK does not know is None, not an error.
"""

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator

APP = "dev_team"
NOT_FOUND = 404
DOWN_SECONDS = 5.0


class AdkError(Exception):
    """ADK could not be reached, or answered with an error."""


class AdkClient:
    """Talks to one ADK server for one app, on behalf of several ADK users.

    Args:
        base_url: e.g. http://dev-team:8000. Defaults to ADK_URL, else http://localhost:8000.
        users: the ADK users whose sessions the console shows; the first one starts new
            runs. Defaults to CONSOLE_USER first, then ADK_USERS ("console,user,dipesh").
        timeout: seconds for an ordinary request.
        stream_timeout: the longest silence allowed inside a running stream (a slow test run).
    """

    def __init__(self, base_url: str | None = None, users: list[str] | None = None,
                 timeout: float = 5.0, stream_timeout: float = 900.0, app: str = APP):
        self.base = (base_url or os.getenv("ADK_URL") or "http://localhost:8000").rstrip("/")
        if users is None:
            first = os.getenv("CONSOLE_USER") or "console"
            rest = (os.getenv("ADK_USERS") or "console,user,dipesh").split(",")
            users = [first, *[u.strip() for u in rest if u.strip() and u.strip() != first]]
        self.users = users
        self.app = app
        self.timeout = timeout
        self.stream_timeout = stream_timeout
        self._owner: dict[str, str] = {}
        self._listed: tuple[float, list[tuple[str, dict]]] = (0.0, [])
        # After ADK fails to answer, fail fast for a few seconds instead of waiting out a
        # timeout on every call of every poll.
        self._down_until = 0.0
        self._down_reason = ""

    @property
    def user(self) -> str:
        """The user new runs are started as."""
        return self.users[0]

    # ------------------------------------------------------------ plumbing

    def _request(self, method: str, path: str, body=None, timeout: float | None = None):
        if time.monotonic() < self._down_until:
            raise AdkError(self._down_reason)
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, method=method, data=data,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as r:
                raw = r.read()
        except urllib.error.HTTPError as e:
            if e.code == NOT_FOUND:
                return None
            detail = e.read().decode("utf-8", "replace")[:300]
            raise AdkError(f"ADK answered {e.code} for {method} {path}: {detail}") from e
        except (urllib.error.URLError, OSError, ValueError) as e:
            self._down_reason = f"ADK unreachable at {self.base}: {getattr(e, 'reason', e)}"
            self._down_until = time.monotonic() + DOWN_SECONDS
            raise AdkError(self._down_reason) from e
        try:
            return json.loads(raw or b"null")
        except json.JSONDecodeError as e:
            raise AdkError(f"ADK sent something that is not JSON for {method} {path}") from e

    def _session_path(self, user: str, session_id: str = "") -> str:
        quote = urllib.parse.quote
        path = f"/apps/{quote(self.app)}/users/{quote(user)}/sessions"
        return f"{path}/{quote(session_id)}" if session_id else path

    # ------------------------------------------------------------ calls

    def health(self) -> bool:
        """True if ADK answers its app list."""
        try:
            self._request("GET", "/list-apps", timeout=min(self.timeout, 2.0))
        except AdkError:
            return False
        return True

    def list_sessions(self, max_age: float = 3.0) -> list[tuple[str, dict]]:
        """(user, session) for every session of every console user, without events.
        Cached for max_age seconds, because the UI polls."""
        stamp, cached = self._listed
        if time.monotonic() - stamp < max_age:
            return cached
        out = []
        for user in self.users:
            for s in self._request("GET", self._session_path(user)) or []:
                if isinstance(s, dict) and s.get("id"):
                    self._owner[s["id"]] = user
                    out.append((user, s))
        self._listed = (time.monotonic(), out)
        return out

    def get_session(self, user: str, session_id: str) -> dict | None:
        """One session with its events and state, or None if ADK does not know it."""
        session = self._request("GET", self._session_path(user, session_id))
        return session if isinstance(session, dict) else None

    def find_session(self, session_id: str) -> tuple[str, dict] | None:
        """(user, session) for a session of any console user, or None."""
        known = self._owner.get(session_id)
        for user in ([known] if known else []) + [u for u in self.users if u != known]:
            session = self.get_session(user, session_id)
            if session is not None:
                self._owner[session_id] = user
                return user, session
        return None

    def create_session(self, session_id: str, user: str | None = None) -> dict:
        """Create an empty session for the user (default: the console user)."""
        user = user or self.user
        session = self._request("POST", self._session_path(user, session_id), {})
        self._owner[session_id] = user
        self._listed = (0.0, [])
        return session or {}

    def run_sse(self, user: str, session_id: str, parts: list[dict]) -> Iterator[dict]:
        """Run the team and yield each event as ADK streams it. The run lasts only while
        this stream is read, so read it to the end."""
        body = {"app_name": self.app, "user_id": user, "session_id": session_id,
                "new_message": {"role": "user", "parts": parts}}
        req = urllib.request.Request(self.base + "/run_sse", method="POST", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json",
                                              "Accept": "text/event-stream"})
        try:
            with urllib.request.urlopen(req, timeout=self.stream_timeout) as r:
                for raw in r:
                    line = raw.decode("utf-8", "replace").strip()
                    if not line.startswith("data:"):
                        continue
                    try:
                        yield json.loads(line[5:])
                    except json.JSONDecodeError:
                        continue
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:300]
            raise AdkError(f"ADK answered {e.code} for /run_sse: {detail}") from e
        except (urllib.error.URLError, OSError) as e:
            raise AdkError(f"ADK unreachable at {self.base}: {getattr(e, 'reason', e)}") from e
