# Dashboard: contract

The main screen of the console, at `/`, in the spirit of Google ADK's dev UI: send a
prompt, watch a node graph of the team light up, see tokens and cost climb live. Every
existing page (Runs, run detail, Stories, Feedback, Usage) stays. Read SPEC.md and
DESIGN.md first; this file only adds to them.

## Layout

```
| Left 340px              | Centre: node graph           | Right 300px            |
| run picker              | pan/zoom, fit to view        | tokens in/out, cost    |
| stream (chat style)     | agents + tool chips          | cumulative token line  |
| gate card "Needs you"   | loop frames with rounds      | by agent, by model     |
| prompt box (Ctrl+Enter) | replay bar (finished runs)   | round N of M, tests    |
```

- At 1280 px wide, all three columns fit at 100% zoom. Below 1280 px the right panel folds
  under the stream; below 1024 px the columns stack.
- The URL is `/?run=<id>`. With no id, the dashboard follows the newest run (from
  `GET /api/runs`), and switches to a new one when it appears. Starting a task from the
  prompt box (`POST /api/runs`) switches to the new run.
- An open gate shows as a card in the stream ("Story review needs you, round 1 of 2", plus
  a one-line summary) and as the amber square in the graph. Its "Answer" button, and a
  click on the gate node, open the drawer with the existing `GatePanel`, unchanged.
- Sidebar: "Dashboard" first (route `/`), then Runs, Stories, Feedback, Usage. `/` no
  longer redirects to `/runs`.

## API additions

### `GET /api/graph`

The team's real structure, from `dev_team.agent.root_agent`, walked at request time
(cached after the first success). New module `mvp/console/topology.py`.

```json
{
  "source": "live" | "static",
  "root": "dev_team",
  "nodes": [
    {"id": "dev_team", "kind": "sequential", "label": "Dev team", "parent": null},
    {"id": "orchestrator", "kind": "agent", "label": "Orchestrator", "parent": "dev_team",
     "model": "gemini-3.5-flash-lite", "order": 0},
    {"id": "define_story", "kind": "loop", "label": "Story loop", "parent": "dev_team",
     "max_iterations": 2, "order": 1},
    {"id": "code_analysis", "kind": "agent", "parent": "define_story", "...": "..."},
    {"id": "code_analysis/submit_story", "kind": "tool", "label": "submit_story",
     "parent": "code_analysis", "gate": "story"},
    {"id": "code_review/commit_and_open_pr", "kind": "tool", "parent": "code_review",
     "gate": "pr"}
  ]
}
```

- `kind` is one of `sequential`, `loop`, `agent`, `tool`. `order` is the position among
  siblings. Tool ids are `<agent>/<tool name>`. `gate` is `"story"`, `"architecture"` or
  `"pr"` on the gate tools (`submit_stories`, `submit_architecture`, `commit_and_open_pr`;
  `submit_story` in older teams), absent otherwise. `define_design` is the design loop
  around the architect (max 2).
- Labels: agents and groups get a human label ("Code analysis", "Build loop"); tools
  keep their function name.
- Import failure (no ADK, missing env) falls back to `STATIC_GRAPH` in topology.py,
  `source: "static"`. A test, skipped without ADK, asserts the live walk equals
  STATIC_GRAPH, so the copy cannot drift.

### `GET /api/runs/{id}` additions

Everything below is computed in `runs.py` (standard library), from the audit trail.

- `graph_state`:
  ```json
  {
    "agents": {"code_analysis": {"state": "pending|active|done|waiting|failed",
        "calls": 12, "tokens": {"prompt": 0, "output": 0}, "cost_usd": 0.0,
        "duration_ms": 0, "rounds": 1, "turns": 2}},
    "tools": {"code_analysis/read_file": {"calls": 3, "last_status": "success",
        "active": false, "last_args": "...", "last_result": "...", "last_ts": "..."}},
    "active_agent": "code_analysis" | null,
    "active_tool": "code_analysis/read_file" | null,
    "loops": {"define_story": {"round": 1, "max_rounds": 2},
              "define_design": {"round": 1, "max_rounds": 2},
              "build_and_verify": {"round": 2, "max_rounds": 3}}
  }
  ```
  `loops` is the source of round numbers: the round each loop is in, counted as the gates
  count it (a story or design round is an opening of that gate; a build round is a Coding
  turn; an older `submit_story` trail counts Code Analysis turns, not the resumed one). The loop frames and the
  gate card use it. An agent's `rounds` is its loop's round (so the drawer agrees with the
  frame), or its turns for an agent outside the loops; `turns` counts every
  `agent_start`, resumed turns included.
  The active agent is the latest `agent_start` with no matching `agent_end`; the active
  tool is the latest `tool_call` with no `tool_result` after it. `waiting` is the agent
  whose gate tool is pending. `last_args` and `last_result` are short strings (at most
  600 characters) from the trail, which is already redacted.
- `usage.series`: `[{"seq", "ts", "agent", "prompt", "output", "cost_usd"}]`,
  cumulative, one point per `model_call`.
- `messages`: `[{"seq", "ts", "agent", "text"}]`, the agents' text replies in order.
  Source: the `text` field that `model_call` records now carry. For an older trail
  without it, the server falls back to the text parts of the ADK session's events
  (`adk_client.get_session`) and sets `messages_source: "adk"`; otherwise
  `messages_source: "trail"`. A trail is new when its first `run_start` has
  `trail_format >= 2`, or any `model_call` has `text`. No fallback while the console drives
  the run (no session fetch on every poll). ADK texts are masked and cut by the same rules
  as the trail's (`audit_log.mask`, 4000 characters).
- `max_seq`: the highest `seq` in the trail.
- `?upto=<seq>`: computes every field of the detail (stages, timeline, tests, usage,
  graph_state, messages, stories, decisions) from the records with `seq <= upto`, so
  the run can be replayed. The response carries `upto` (the seq used: a value above
  `max_seq` is clamped to it). Status at that point uses the trail's own view of the gate
  (`trail_gate`: a pending gate result with no `human_decision` and no `run_start` after
  it), not ADK's, and no background driving; the `gate` field is null. For an older trail
  without reply text, `messages` are the ADK session's (fetched once per trail length),
  those with `ts` at or before the last replayed record. A value that is not a whole
  number of 1 or more gives 422.
- `gate.version` (story gate only): the story version waiting in the current task. A
  send-back is revised inside the same Code Analysis turn, so version 2 can wait in
  round 1; the card says both ("version 2, round 1 of 2").

## Audit trail addition (`mvp/dev_team/audit.py`)

`after_model_callback` adds `text` to the `model_call` record: the reply's text parts
joined, secrets masked, then cut to 4000 characters with a trailing "…" when cut
(masking first, so a secret across the cut is never written in part), omitted when
empty. `before_run_callback` writes `trail_format: 2` (`audit_log.TRAIL_FORMAT`) on every
`run_start`, so a reader knows a new trail before its first reply with text.
Function calls are not text. It goes through `AuditLog.write` like every other field, so
redaction applies. Tests in `mvp/tests/test_audit_log.py` cover the cut and the
redaction of a token inside the text.

## Frontend (`mvp/console/web/src/`)

- `pages/Dashboard.tsx`: the three columns, the run picker, the prompt box.
- `components/TeamGraph.tsx`: `@xyflow/react` (React Flow), restyled with the DESIGN
  tokens, with its default look overridden. Fixed positions computed from `/api/graph`
  (no layout library):
  - The main path runs top to bottom in pipeline order.
  - Loop groups are labelled frames ("Story loop · round 1 of 2", "Build loop · round 2
    of 3"), with a dashed send-back arrow from the gate back to the loop's first agent.
  - Agents are circles with label, model and tokens. The two human gates (the gate tools)
    are drawn as their own amber square nodes after their agent, as in the Stepper.
  - Other tools are small chips under their agent; the read tools shared by every
    agent are collapsed into one "read ×N" chip per agent, with a hover/click list.
  - The active agent and active tool are highlighted, and the edge into the active node
    is drawn in the accent colour. Done agents get a check, failed ones danger. A gentle
    pulse on the active tool only, none under prefers-reduced-motion.
  - Pan, zoom and fit-to-view; the graph fits on load and on resize.
  - It holds still on its own. The layout (chips below or beside, in three widths) is
    chosen again only when the pane changes by more than `LAYOUT_HYSTERESIS` (48px) from
    the size it was chosen for, or when the chosen layout would start to scroll sideways
    (`stableLayout`); the dashboard reserves the page scrollbar's space. When the run moves
    to another node, the view only pans to it if it is out of view, at the person's zoom
    (`followViewport`): a poll never resets a zoom or a "Fit" and never jumps sideways.
- `components/NodeDrawer.tsx`: a right-side drawer (not a modal; Esc closes it, focus
  returns to the node). For an agent: state, model, tokens, cost, time, rounds, its tool
  calls (args and result, collapsed) and its messages. For a gate: the `GatePanel`. For the
  Architecture agent, and for the Architecture review once answered, an "Application
  architecture" section: the run's latest design (`design`), its round and verdict, and
  its architecture diagram.
- `components/Stream.tsx`: chat-style list: agent messages (author, time, text with
  line breaks; no markdown rendering, no dangerouslySetInnerHTML), tool calls as one line
  each, test results, human decisions, errors. It follows new items unless the user has
  scrolled up; then a "New activity" button returns to the bottom.
- `components/TokenPanel.tsx`: totals (prompt, output, estimated cost), the cumulative
  token line as SVG, bars by agent and by model, the current round, latest tests, a link
  to the full run page.
- `components/ReplayBar.tsx`: only for runs that are not live. Play/pause, a slider over
  1..max_seq, speed 1x/2x/4x, and "Live" to leave replay. Each step fetches
  `?upto=<seq>` (at most one request in flight; skip ahead if late). While replaying, the
  graph, stream and token panel all show that point, and the gate drawer is read-only.
- Reuse: `api.ts` (add the types), `useResource`, `GatePanel`, `Stepper` (narrow
  screens), `format.ts`, `status.ts`, `Charts.tsx` patterns.
- New dependency: `@xyflow/react` only.

## Not in this change

Stopping a run, and setting aside its changes in the target clone, are planned for after
the 14 December meeting.
