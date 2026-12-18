"""The console's backend: /api/* over the audit trails, the feedback store and ADK, plus
the built frontend at /.

Runs are driven here, not in the browser: starting a task or answering a gate opens ADK's
/run_sse in a background thread that reads it to the end, so closing the browser never
stops a run. The UI polls. See console/SPEC.md for the contract.

    uvicorn console.server:app --host 0.0.0.0 --port 8090      # from mvp/
"""

import os
import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse

from . import feedback_view, runs, topology
from .adk_client import AdkClient, AdkError

IMAGE_WEB_DIR = Path("/opt/console-web")
LOCAL_WEB_DIR = Path(__file__).resolve().parent / "web" / "dist"
NO_BUILD = ("The console's frontend is not built.\n\n"
            "Build it with:  cd mvp/console/web && npm ci && npm run build\n"
            "or develop with: npm run dev (Vite proxies /api to this server on port 8090).\n"
            "The API is up: try /api/health.\n")


def web_dir() -> Path | None:
    """Where the built frontend is: CONSOLE_WEB_DIR, else the image's copy, else web/dist."""
    configured = os.getenv("CONSOLE_WEB_DIR")
    for candidate in ([Path(configured)] if configured else []) + [IMAGE_WEB_DIR, LOCAL_WEB_DIR]:
        if (candidate / "index.html").is_file():
            return candidate
    return None


# What an open run is doing, for the message that refuses a second run.
OPEN_WHAT = {"running": "running", "story": "waiting at the story review",
             "architecture": "waiting at the architecture review", "pr": "waiting at the PR review"}


def _ttl_hours(value: str | None) -> float:
    """GATE_TTL_HOURS as a positive number of hours; anything else is the default."""
    try:
        hours = float(value) if value else runs.GATE_TTL_HOURS
    except ValueError:
        return runs.GATE_TTL_HOURS
    return hours if hours > 0 else runs.GATE_TTL_HOURS


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _spawn(target: Callable[[], None]) -> None:
    threading.Thread(target=target, daemon=True).start()


class Console:
    """The backend's state: which runs this process is driving, and which gate calls it
    has answered (an answer is never sent twice: ADK would replay the run). A call stays
    "answered" only once ADK may have it: if the answer's stream fails before ADK sent a
    single event, it is forgotten, so the gate can be answered again (ADK is asked first)."""

    def __init__(self, client: AdkClient, audit_dir: Path | None, feedback_db: Path | None,
                 prices_path: Path | None, spawn: Callable[[Callable[[], None]], None]):
        self.client = client
        self.audit_dir = audit_dir
        self.feedback_db = feedback_db
        self.prices_path = prices_path
        self.spawn = spawn
        self.lock = threading.RLock()  # re-entrant: tests drive a run inside answer()
        self.gate_ttl_hours = _ttl_hours(os.getenv("GATE_TTL_HOURS"))
        self.clock: Callable[[], datetime] = lambda: datetime.now(UTC)  # tests set it
        self.driving: dict[str, dict] = {}
        self.answered: set[str] = set()
        # An older trail's messages from ADK, for its replay: (trail length, messages).
        self.adk_messages: dict[str, tuple[int, list[dict]]] = {}

    # ------------------------------------------------------------ helpers

    def prices(self) -> dict:
        return runs.load_prices(self.prices_path)

    def trails(self) -> dict[str, Path]:
        return runs.trails(self.audit_dir or runs.audit_dir())

    def records(self, run_id: str) -> list[dict]:
        path = self.trails().get(run_id)
        return runs.load_trail(path) if path else []

    def info(self, run_id: str) -> dict:
        return self.driving.get(run_id) or {}

    def drive(self, run_id: str, user: str, parts: list[dict], call_id: str | None = None) -> None:
        """Read one /run_sse to its end, keeping the outcome for the UI.

        call_id is the gate this stream answers. If the stream fails before ADK sent any
        event (refused, unreachable, an HTTP error), ADK may never have received the answer,
        so the call is no longer counted as answered: the gate can be answered again, and
        ADK's session (which shows an answer once it has one) still prevents a double answer.
        """
        received = False
        try:
            for event in self.client.run_sse(user, run_id, parts):
                received = True
                if isinstance(event, dict) and event.get("error"):
                    self.driving[run_id]["last_error"] = str(event["error"])
        except AdkError as e:
            self.driving[run_id]["last_error"] = str(e)
        except Exception as e:  # noqa: BLE001  a broken stream must still end "driving"
            self.driving[run_id]["last_error"] = f"{type(e).__name__}: {e}"
        finally:
            with self.lock:
                if call_id and not received:
                    self.answered.discard(call_id)
                self.driving[run_id]["driving"] = False
                self.driving[run_id]["ended_at"] = _now()

    def start_driving(self, run_id: str, user: str, parts: list[dict], call_id: str | None = None,
                      **extra) -> None:
        previous = self.driving.get(run_id, {})
        self.driving[run_id] = {**previous, **extra, "driving": True, "last_error": None,
                                "user": user}
        self.spawn(lambda: self.drive(run_id, user, parts, call_id))

    def gate_for(self, run_id: str, records: list[dict], adk_ok: bool) -> tuple[dict | None, dict | None]:
        """(open gate, ADK session) for one run. ADK is the truth when it knows the session;
        otherwise the trail's own view of the gate (with no call_id)."""
        if self.info(run_id).get("driving"):
            return None, None
        if adk_ok:
            try:
                found = self.client.find_session(run_id)
            except AdkError:
                found = None
            if found:
                return runs.gate_from_session(found[1]), found[1]
        return runs.gate_from_trail(records), None

    def expired(self, records: list[dict], session: dict | None) -> bool:
        """Whether a run's open gate has waited longer than GATE_TTL_HOURS."""
        return runs.gate_expired(records, session, self.clock(), self.gate_ttl_hours)

    def summarise(self, run_id: str, records: list[dict], gate, session, full=False) -> dict:
        info = self.info(run_id)
        # An expired gate is shown as no gate: it cannot be answered (see answer()).
        expired = bool(gate) and not info.get("driving") and self.expired(records, session)
        if expired:
            gate = None
        gate = runs.with_rounds(gate, records)
        live = {"gate": gate, "driving": bool(info.get("driving")),
                "task": info.get("task") or (runs.session_task(session) if session else ""),
                "started_at": info.get("started_at") or (runs.session_started(session) if session else None)}
        out = (runs.detail if full else runs.summary)(run_id, records, self.prices(), live)
        out["last_error"] = info.get("last_error")
        if out["last_error"] and out["status"] == "finished" and not records:
            out["status"] = "failed"
        if expired:
            out["status"] = "expired"
        return out

    # ------------------------------------------------------------ queries

    def list_runs(self) -> list[dict]:
        trails = self.trails()
        adk_ids: set[str] = set()
        adk_ok = True
        try:
            adk_ids = {s["id"] for _, s in self.client.list_sessions()}
        except AdkError:
            adk_ok = False
        out = []
        for run_id in sorted(set(trails) | adk_ids | set(self.driving)):
            records = runs.load_trail(trails[run_id]) if run_id in trails else []
            gate = session = None
            # Ask ADK only about runs that may be at a gate or have no trail: a poll every
            # two seconds must not fetch every session ever run.
            maybe_waiting = (not records or runs.trail_gate(records)
                             or runs.status(records) == "running")
            if run_id in adk_ids and maybe_waiting:
                gate, session = self.gate_for(run_id, records, adk_ok)
            elif not self.info(run_id).get("driving"):
                gate = runs.gate_from_trail(records)
            if not records and run_id not in self.driving and not (session and session.get("events")):
                continue  # an empty session nobody ran
            out.append(self.summarise(run_id, records, gate, session))
        return sorted(out, key=lambda r: str(r.get("started_at") or ""), reverse=True)

    def run_detail(self, run_id: str, upto: int | None = None) -> dict:
        records = self.records(run_id)
        if upto is not None:
            return self.replay(run_id, records, upto)
        gate, session = self.gate_for(run_id, records, adk_ok=True)
        if not records and session is None and run_id not in self.driving:
            raise HTTPException(404, f"No run {run_id}: no audit trail and no ADK session")
        out = self.summarise(run_id, records, gate, session, full=True)
        # A trail written before model_call records carried text: ADK's session has the
        # replies. Not while driving: gate_for did not fetch the session, and a run driven now
        # writes the current trail format, so a poll never fetches a whole session for it.
        if records and not runs.has_message_text(records) and session is not None:
            out["messages"] = runs.session_messages(session)
            out["messages_source"] = "adk"
        return out

    def older_trail_messages(self, run_id: str, records: list[dict]) -> list[dict] | None:
        """ADK's messages for a trail without reply text, cached per trail length (a replay
        asks once per step); None when ADK does not have them."""
        cached = self.adk_messages.get(run_id)
        if cached and cached[0] == len(records):
            return cached[1]
        session = self.session_or_none(run_id)
        if session is None:
            return None
        found = runs.session_messages(session)
        self.adk_messages[run_id] = (len(records), found)
        return found

    def session_or_none(self, run_id: str) -> dict | None:
        try:
            found = self.client.find_session(run_id)
        except AdkError:
            return None
        return found[1] if found else None

    def replay(self, run_id: str, records: list[dict], upto: int) -> dict:
        """The run as it stood at seq <= upto (1..max_seq; a larger value is the whole trail),
        from the trail: no driving state, and no gate to answer (a gate the trail shows
        waiting still sets the status). The one ADK lookup is for an older trail without
        reply text: its messages come from the ADK session, those sent by then."""
        if not records:
            raise HTTPException(404, f"No run {run_id}: no audit trail to replay")
        last = runs.max_seq(records)
        upto = min(upto, last)
        part = runs.upto(records, upto)
        now = part[-1].get("ts") if part else None
        live = {"gate": runs.gate_from_trail(part), "driving": False, "now": now}
        out = runs.detail(run_id, part, self.prices(), live)
        out.update(gate=None, last_error=None, max_seq=last, upto=upto)
        if not runs.has_message_text(records):
            found = self.older_trail_messages(run_id, records)
            if found is not None:
                out["messages"] = runs.messages_until(found, now)
                out["messages_source"] = "adk"
        return out

    def all_trails(self) -> dict[str, list[dict]]:
        return {run_id: runs.load_trail(path) for run_id, path in self.trails().items()}

    # ------------------------------------------------------------ commands

    def open_run(self) -> tuple[str, str] | None:
        """(run id, what it is doing) for a run that still holds the team's one clone: one
        this console is driving, or one whose gate ADK can still resume and that has not
        expired. A gate known only from a trail cannot be resumed, so it holds nothing."""
        for run_id, info in self.driving.items():
            if info.get("driving"):
                return run_id, "running"
        try:
            sessions = self.client.list_sessions()
        except AdkError:
            return None  # start() then reports ADK unreachable
        trails = self.trails()
        for _, s in sessions:
            run_id = s.get("id")
            records = runs.load_trail(trails[run_id]) if run_id in trails else []
            if records and not runs.trail_gate(records):
                continue  # the trail shows no gate waiting: no need to ask ADK
            session = self.session_or_none(run_id)
            gate = runs.gate_from_session(session) if session else None
            if gate and not self.expired(records, session):
                return run_id, gate["kind"]
        return None

    def start(self, task: str) -> str:
        with self.lock:
            busy = self.open_run()
            if busy:
                run_id, doing = busy
                raise HTTPException(409, f"Run {run_id} is still open ({OPEN_WHAT.get(doing, doing)}). "
                                         "Answer or reject it before starting another run: every run "
                                         "works in the same clone of the repository.")
            return self._start(task)

    def _start(self, task: str) -> str:
        run_id = "s-" + uuid.uuid4().hex[:8]
        try:
            self.client.create_session(run_id)
        except AdkError as e:
            raise HTTPException(502, f"ADK unreachable: {e}") from e
        self.start_driving(run_id, self.client.user, [{"text": task}], task=task, started_at=_now())
        return run_id

    def answer(self, run_id: str, body: dict) -> None:
        action = body.get("action")
        if action not in runs.ACTIONS:
            raise HTTPException(422, f"action must be one of {', '.join(runs.ACTIONS)}")
        with self.lock:
            if self.info(run_id).get("driving"):
                raise HTTPException(409, "The run is still going: no gate is open yet")
            try:
                found = self.client.find_session(run_id)
            except AdkError as e:
                raise HTTPException(502, f"ADK unreachable: {e}") from e
            if not found:
                if self.records(run_id):
                    raise HTTPException(409, "No gate is pending: ADK does not know this session")
                raise HTTPException(404, f"No run {run_id}")
            user, session = found
            records = self.records(run_id)
            gate = runs.with_rounds(runs.gate_from_session(session), records)
            if not gate:
                raise HTTPException(409, "No gate is pending in this run")
            if self.expired(records, session):
                raise HTTPException(409, f"This gate expired: nobody answered it for more than "
                                         f"{self.gate_ttl_hours:g} hours, and other runs may have "
                                         "used the clone since. Start a new run instead.")
            if body.get("call_id") and body["call_id"] != gate["call_id"]:
                raise HTTPException(409, "The gate changed since the page loaded: reload it")
            if gate["call_id"] in self.answered:
                raise HTTPException(409, "This gate was already answered")
            try:
                part = runs.answer_part(gate, action, body.get("comment") or "",
                                        body.get("edited_story") or "", body.get("decisions"))
            except ValueError as e:
                raise HTTPException(422, str(e)) from e
            self.answered.add(gate["call_id"])
            self.start_driving(run_id, user, [part], call_id=gate["call_id"])


def create_app(client: AdkClient | None = None, audit_dir: str | os.PathLike | None = None,
               feedback_db: str | os.PathLike | None = None, prices_path: str | os.PathLike | None = None,
               spawn: Callable[[Callable[[], None]], None] = _spawn) -> FastAPI:
    """The FastAPI app. Arguments exist for tests; by default everything comes from the
    environment (ADK_URL, CONSOLE_USER, ADK_USERS, AUDIT_DIR, FEEDBACK_DB, CONSOLE_WEB_DIR)."""
    console = Console(client or AdkClient(), Path(audit_dir) if audit_dir else None,
                      Path(feedback_db) if feedback_db else None,
                      Path(prices_path) if prices_path else None, spawn)
    app = FastAPI(title="AI DLC console", docs_url="/api/docs", openapi_url="/api/openapi.json",
                  redoc_url=None)
    app.state.console = console
    app.state.graph = topology.graph  # GET /api/graph; tests put a fake here

    @app.get("/api/health")
    def health() -> dict:
        target = os.getenv("TARGET_REPO") or ""
        return {"adk": "up" if console.client.health() else "down", "adk_url": console.client.base,
                "target_repo": Path(target).name if target else None,
                "github_repo": os.getenv("GITHUB_REPO") or None,
                "audit_dir": str(console.audit_dir or runs.audit_dir()),
                "feedback_db": str(console.feedback_db or feedback_view.db_path()),
                "user": console.client.user}

    @app.get("/api/runs")
    def list_runs() -> list[dict]:
        return console.list_runs()

    @app.post("/api/runs", status_code=201)
    def start_run(body: dict = Body(...)) -> dict:  # noqa: B008  FastAPI's own idiom
        task = body.get("task") if isinstance(body, dict) else None
        if not isinstance(task, str) or not task.strip():
            raise HTTPException(422, "task is required")
        return {"id": console.start(task.strip())}

    @app.get("/api/runs/{run_id}")
    def run_detail(run_id: str, upto: str | None = Query(None)) -> dict:  # noqa: B008
        seq = None
        if upto is not None:
            try:
                seq = int(upto)
            except ValueError:
                seq = -1
            if seq < 1:
                raise HTTPException(422, "upto must be a whole number of 1 or more (a seq in the trail)")
        return console.run_detail(run_id, seq)

    @app.get("/api/graph")
    def team_graph() -> dict:
        return app.state.graph()

    # /answer is the name in REVIEW_GATES_SPEC.md; /gate is kept for older clients.
    @app.post("/api/runs/{run_id}/answer", status_code=202)
    @app.post("/api/runs/{run_id}/gate", status_code=202)
    def answer_gate(run_id: str, body: dict = Body(...)) -> dict:  # noqa: B008
        if not isinstance(body, dict):
            raise HTTPException(422, "body must be a JSON object")
        console.answer(run_id, body)
        return {"id": run_id, "status": "running"}

    @app.get("/api/stories")
    def stories() -> list[dict]:
        return runs.all_stories(console.all_trails())

    @app.get("/api/feedback")
    def feedback(gate: str | None = Query(None)) -> list[dict]:  # noqa: B008
        try:
            return feedback_view.decisions(console.feedback_db, gate, console.all_trails())
        except ValueError as e:
            raise HTTPException(422, str(e)) from e

    @app.patch("/api/feedback/{decision_id}")
    def feedback_lesson(decision_id: str, body: dict = Body(...)) -> dict:  # noqa: B008
        """Switch one decision on or off as a lesson for later runs: {"lesson": bool}."""
        lesson = body.get("lesson") if isinstance(body, dict) else None
        if not isinstance(lesson, bool):
            raise HTTPException(422, "body must be {\"lesson\": true or false}")
        if not feedback_view.set_lesson(console.feedback_db, decision_id, lesson):
            raise HTTPException(404, "No such decision")
        row = next((r for r in feedback_view.decisions(console.feedback_db, None, console.all_trails())
                    if r["id"] == decision_id), None)
        if row is None:
            raise HTTPException(404, "No such decision")
        return row

    @app.get("/api/usage")
    def usage() -> dict:
        return runs.usage_report(console.all_trails(), console.prices())

    @app.get("/api/prices")
    def prices() -> dict:
        return console.prices()

    @app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    def unknown_api(rest: str):
        return JSONResponse({"detail": f"No such API: /api/{rest}"}, status_code=404)

    @app.get("/{path:path}", include_in_schema=False)
    def frontend(path: str):
        root = web_dir()
        if root is None:
            return PlainTextResponse(NO_BUILD)
        root = root.resolve()
        wanted = (root / path).resolve() if path else root / "index.html"
        if path and wanted.is_file() and wanted.is_relative_to(root):
            return FileResponse(wanted)
        return FileResponse(root / "index.html")

    return app


app = create_app()
