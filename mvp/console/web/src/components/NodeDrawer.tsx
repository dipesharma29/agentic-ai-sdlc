import { useEffect, useId, useRef } from "react";
import type { GateKind, RunDetail, TeamGraph } from "../api";
import { agentLabel, formatClock, isoTitle } from "../format";
import { GATE_LABEL, agentState, gateState, graphStateOf, layoutGraph, type NodeState } from "../graph";
import { ADK_DOWN_MESSAGE, GatePanel, TRAIL_ONLY_MESSAGE } from "./GatePanel";
import { AGENT_PAUSED, agentFacts, gateMeta, shortModel } from "./TeamGraph";
import { Chevron } from "./ui";
import { ArchitectureDiagram } from "./ArchitectureDiagram";

export const REPLAY_GATE_MESSAGE = "You are looking at a replay. Leave the replay (Live) to answer this gate.";

const STATE_TEXT: Record<NodeState, string> = {
  pending: "Not started",
  active: "Working now",
  done: "Done",
  waiting: "Waiting for you",
  failed: "Failed",
  skipped: "Skipped",
};

export interface NodeDrawerProps {
  nodeId: string;
  graph: TeamGraph;
  run: RunDetail | null | undefined;
  /** Replaying: the gate is read-only. */
  replaying: boolean;
  adkDown: boolean;
  onClose: () => void;
  onAnswered: () => void;
  onConflict: (message: string) => void;
}

/**
 * Right-side drawer for one node (not a modal: the page stays usable). Esc closes it; the
 * caller returns focus to the node that opened it.
 */
export function NodeDrawer({ nodeId, graph, run, replaying, adkDown, onClose, onAnswered, onConflict }: NodeDrawerProps) {
  const titleId = useId();
  const ref = useRef<HTMLElement>(null);
  const layout = layoutGraph(graph);
  const gs = graphStateOf(run);
  const agent = layout.agents.find((a) => a.id === nodeId);
  const gate = layout.gates.find((g) => g.id === nodeId);

  useEffect(() => {
    ref.current?.focus();
  }, [nodeId]);

  useEffect(() => {
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Escape" && !e.defaultPrevented) onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  const title = agent?.label ?? gate?.label ?? nodeId;
  const state: NodeState = agent ? agentState(agent.id, gs, run) : gate ? gateState(gate.gate, gs, run, gate.id) : "pending";
  // The gate panel brings its own header ("Story review: waiting for you"): the drawer's
  // title stays for screen readers only, so the gate is not announced twice on screen.
  const gateOpen = !!gate && !!run?.gate && run.gate.kind === gate.gate;

  return (
    <aside
      className={`drawer${gate ? " drawer-gate" : ""}`}
      aria-labelledby={titleId}
      ref={ref}
      tabIndex={-1}
    >
      <header className={`drawer-head${gateOpen ? " drawer-head-bare" : ""}`}>
        <div>
          <h2 id={titleId} className={gateOpen ? "sr-only" : undefined}>
            {title}
          </h2>
          {gateOpen ? null : (
            gate ? (
              <p className={`drawer-state tg-word-${state}`}>{gateMeta(state, run, gate.gate)}</p>
            ) : (
              // an agent waits on its gate: neutral, amber is the gate's alone
              <p className={`drawer-state tg-word-${state === "waiting" ? "paused" : state}`}>
                {state === "waiting" ? AGENT_PAUSED : STATE_TEXT[state]}
              </p>
            )
          )}
        </div>
        <button type="button" className="btn btn-ghost btn-sm" onClick={onClose}>
          Close
        </button>
      </header>
      <div className="drawer-body">
        {agent ? <AgentBody id={agent.id} model={agent.model} run={run} /> : null}
        {gate ? (
          gateOpen && run?.gate ? (
            <GatePanel
              key={`${run.gate.kind}-${run.decisions.length}`}
              runId={run.id}
              gate={run.gate}
              changes={run.changes}
              disabledReason={
                replaying
                  ? REPLAY_GATE_MESSAGE
                  : adkDown
                    ? ADK_DOWN_MESSAGE
                    : run.gate.call_id == null
                      ? TRAIL_ONLY_MESSAGE
                      : null
              }
              onAnswered={onAnswered}
              onConflict={onConflict}
            />
          ) : (
            <GateHistory gate={gate.gate} run={run} />
          )
        ) : null}
        {!agent && !gate ? <p className="note">This step is not part of the team any more.</p> : null}
      </div>
    </aside>
  );
}

function AgentBody({ id, model, run }: { id: string; model: string | null; run: RunDetail | null | undefined }) {
  const gs = graphStateOf(run);
  const stats = gs.agents[id];
  const facts = agentFacts(stats);
  const tools = Object.entries(gs.tools)
    .filter(([tid]) => tid.startsWith(`${id}/`))
    .map(([tid, t]) => ({ name: tid.slice(id.length + 1), ...t }))
    .sort((a, b) => (b.last_ts ?? "").localeCompare(a.last_ts ?? ""));
  const messages = (run?.messages ?? []).filter((m) => m.agent === id);
  return (
    <>
      <dl className="facts">
        {model ? (
          <div>
            <dt>Model</dt>
            <dd className="mono" translate="no" title={model}>
              {shortModel(model)}
            </dd>
          </div>
        ) : null}
        {facts.map((f) => (
          <div key={f.k}>
            <dt>{f.k}</dt>
            <dd>{f.v}</dd>
          </div>
        ))}
      </dl>
      {facts.length === 0 ? <p className="note">No activity yet in this run.</p> : null}

      {id === "architecture" ? <DesignSection run={run} /> : null}

      <h3 className="drawer-h">Tool calls</h3>
      {tools.length === 0 ? (
        <p className="note">No tool calls yet.</p>
      ) : (
        <ul className="drawer-tools">
          {tools.map((t) => (
            <li key={t.name}>
              <details>
                <summary>
                  <Chevron />
                  <span className="mono" translate="no">
                    {t.name}
                  </span>
                  <span className="n">
                    {t.calls} {t.calls === 1 ? "call" : "calls"}
                  </span>
                  {t.active ? <span className="badge badge-accent">Running</span> : null}
                  {t.last_status === "error" ? <span className="badge badge-danger">Last failed</span> : null}
                </summary>
                <div className="drawer-io">
                  {t.last_ts ? (
                    <p className="note">
                      Last call <time dateTime={isoTitle(t.last_ts)}>{formatClock(t.last_ts)}</time>
                    </p>
                  ) : null}
                  <p className="k">Arguments</p>
                  <pre>{t.last_args || "-"}</pre>
                  <p className="k">Result</p>
                  <pre>{t.last_result || "-"}</pre>
                </div>
              </details>
            </li>
          ))}
        </ul>
      )}

      <h3 className="drawer-h">Messages</h3>
      {messages.length === 0 ? (
        <p className="note">
          {run?.messages === undefined || (run?.messages?.length ?? 0) === 0
            ? "No messages recorded for this run."
            : `${agentLabel(id)} has not written a message yet.`}
        </p>
      ) : (
        <ol className="drawer-msgs">
          {messages.map((m, i) => (
            <li key={`${m.seq ?? "adk"}-${i}`}>
              <time className="note" dateTime={isoTitle(m.ts)}>
                {formatClock(m.ts)}
              </time>
              <p className="msg-text">{m.text}</p>
            </li>
          ))}
        </ol>
      )}
    </>
  );
}

function GateHistory({ gate, run }: { gate: GateKind; run: RunDetail | null | undefined }) {
  const decisions = (run?.decisions ?? []).filter((d) => d.gate === gate);
  const verdict: Record<string, string> = {
    approved: "Approved",
    approved_edited: "Edited and approved",
    sent_back: "Sent back",
    rejected: "Rejected",
  };
  return (
    <>
      <p className="note">{GATE_LABEL[gate]} is not waiting for you right now.</p>
      <h3 className="drawer-h">Your answers</h3>
      {decisions.length === 0 ? (
        <p className="note">No answer recorded yet.</p>
      ) : (
        <ol className="drawer-msgs">
          {decisions.map((d, i) => (
            <li key={`${d.ts}-${i}`}>
              <time className="note" dateTime={isoTitle(d.ts)}>
                {formatClock(d.ts)}
              </time>
              <p>
                <strong>{verdict[d.verdict] ?? d.verdict}</strong>
                {d.comment ? `: ${d.comment}` : null}
              </p>
            </li>
          ))}
        </ol>
      )}
      {gate === "architecture" ? <DesignSection run={run} /> : null}
    </>
  );
}

const DESIGN_VERDICT: Record<string, string> = {
  pending: "Waiting for your review",
  approved: "Approved",
  sent_back: "Sent back",
  rejected: "Rejected",
};

/**
 * The application's architecture as the Architecture agent last submitted it in this run:
 * the diagram the reviewer approves, with the design summary and its review verdict.
 */
function DesignSection({ run }: { run: RunDetail | null | undefined }) {
  const design = run?.design;
  return (
    <section className="drawer-design" aria-label="Application architecture">
      <h3 className="drawer-h">Application architecture</h3>
      {run?.design === undefined ? (
        <p className="note">This console's server does not send the design yet.</p>
      ) : !design ? (
        <p className="note">The Architecture agent has not submitted a design in this run yet.</p>
      ) : (
        <>
          <p className="note">
            Design round {design.round}: {DESIGN_VERDICT[design.verdict] ?? design.verdict}.{" "}
            {design.design_impact ? "Changes the design." : "No design impact."}
          </p>
          <ArchitectureDiagram diagram={design.diagram} />
          {design.summary ? <p className="msg-text">{design.summary}</p> : null}
        </>
      )}
    </section>
  );
}

