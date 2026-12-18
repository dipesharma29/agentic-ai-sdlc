// Typed client for the console backend. Shapes follow mvp/console/SPEC.md ("API").

export type RunStatus =
  | "running"
  | "waiting_story"
  | "waiting_design"
  | "waiting_pr"
  | "pr_opened"
  | "committed"
  | "stopped"
  | "failed"
  /** A gate nobody answered within GATE_TTL_HOURS: it can no longer be answered. */
  | "expired"
  | "finished";

export type GateKind = "story" | "architecture" | "pr";

export interface TokenPair {
  prompt: number;
  output: number;
}

export interface TestCounts {
  passed: number;
  failed: number;
  total: number;
}

export interface RunSummary {
  id: string;
  task: string;
  status: RunStatus;
  started_at: string | null;
  ended_at: string | null;
  duration_ms: number | null;
  tokens: TokenPair;
  cost_usd: number;
  pr_url: string | null;
  current_agent: string | null;
  tests: TestCounts | null;
  gate: GateKind | Gate | null;
  priced?: boolean;
  /** Why the console stopped driving the run (its stream error), when it did. */
  last_error?: string | null;
}

export type StageKey =
  | "orchestrator"
  | "code_analysis"
  | "story_gate"
  | "architecture"
  | "design_gate"
  | "coding"
  | "testing"
  | "code_review"
  | "pr_gate";

export type StageState = "pending" | "active" | "done" | "waiting" | "skipped" | "failed";

export interface Stage {
  key: StageKey | string;
  label: string;
  state: StageState;
  rounds: number;
  duration_ms: number | null;
}

/** One small user story (REVIEW_GATES_SPEC "Story"). */
export interface Story {
  id: string;
  title: string;
  user_story: string;
  acceptance_criteria: string[];
  out_of_scope: string;
  /** For developers; the gate keeps it behind a disclosure. */
  technical_notes?: string;
  /** Approved in an earlier round: shown without controls. */
  locked?: boolean;
}

export interface StoryBody {
  /** The first story's fields, kept for older clients. */
  user_story: string;
  acceptance_criteria: string[];
  out_of_scope: string;
  text: string;
  /** Absent on an older backend: the panel then builds one story from the fields above. */
  feature_summary?: string;
  stories?: Story[];
  /** "S2: 'endpoint'": wording the plain-language check still flagged. */
  plain_language_warnings?: string[];
  /** "S1: 3 acceptance criteria": stories the size check still found too big to accept on their own. */
  size_warnings?: string[];
}

/** One part of the application in the architecture diagram, as the Architecture agent sent it. */
export interface DiagramPart {
  id: string;
  name: string;
  /** One word: client, service, module, store, database, queue, external; "" when not given. */
  kind: string;
  /** What this change does to the part. */
  status: "new" | "changed" | "existing";
}

export interface DiagramLink {
  source: string;
  target: string;
  label: string;
}

/** The application's architecture after the change (REVIEW_GATES_SPEC "Architecture diagram"). */
export interface ArchDiagram {
  parts: DiagramPart[];
  links: DiagramLink[];
}

export interface ArchitectureBody {
  design_impact: boolean;
  summary: string;
  files: string[];
  docs_diff: string;
  /** Null when the agent sent none; absent on an older backend. */
  diagram?: ArchDiagram | null;
}

/** The latest design of the run, for the Architecture drawer. */
export interface DesignVersion extends ArchitectureBody {
  round: number;
  verdict: "pending" | "approved" | "sent_back" | "rejected" | string;
}

/** One test case, when the repository reports them. */
export interface TestCase {
  test: string;
  outcome: "passed" | "failed" | "skipped" | string;
}

export interface PrTests {
  /** The last run_tests result of the task; null when no tests ran. */
  latest: (TestResult & { cases?: TestCase[] }) | null;
  /** False when the code changed after that run. */
  fresh: boolean;
  new_test_files: string[];
}

export interface DroppedStory {
  id: string;
  title: string;
}

export interface PrBody {
  title: string;
  body: string;
  /** Absent on an older backend. */
  tests?: PrTests | null;
  /** Stories a human dropped at the story review; absent on an older backend. */
  dropped?: DroppedStory[];
}

export interface Gate {
  kind: GateKind;
  /** The gate tool's name. "submit_story" marks the single-story gate of older runs. */
  tool?: string;
  /** Null when the gate is known only from the audit trail (ADK down or unaware): it cannot be answered. */
  call_id: string | null;
  story: StoryBody | null;
  /** Set on the architecture review; absent on an older backend. */
  architecture?: ArchitectureBody | null;
  pr: PrBody | null;
  /** Revision round the gate is in (1-based); null or absent when unknown. */
  round?: number | null;
  /** Rounds the team allows; null or absent when unknown. */
  max_rounds?: number | null;
  /** False in the last round: the gate can only be approved or rejected. Absent (older backend) means true. */
  can_send_back?: boolean;
}

export type TimelineKind = "agent" | "tool" | "model" | "decision" | "error" | "run";

export interface TimelineItem {
  seq: number;
  ts: string;
  agent: string | null;
  kind: TimelineKind;
  title: string;
  detail: string | null;
  status: string | null;
  duration_ms: number | null;
}

export interface TestFailure {
  test: string;
  message: string;
}

export interface TestResult {
  ts: string;
  agent: string | null;
  status: string;
  total: number | null;
  passed: number | null;
  failed: number | null;
  skipped: number | null;
  failures: TestFailure[];
}

export interface AgentUsage {
  agent: string;
  /** Sent on a run's usage; the /api/usage agent rows have no model. */
  model?: string | null;
  prompt: number;
  output: number;
  cost_usd: number;
  duration_ms: number | null;
  turns: number;
  priced?: boolean;
}

export interface ModelUsage {
  model: string;
  prompt: number;
  output: number;
  cost_usd: number;
  priced?: boolean;
}

/** One point per model_call, cumulative (DASHBOARD_SPEC "usage.series"). */
export interface UsagePoint {
  seq: number;
  ts: string;
  agent: string | null;
  prompt: number;
  output: number;
  cost_usd: number;
}

export interface RunUsage {
  by_agent: AgentUsage[];
  by_model: ModelUsage[];
  total: { prompt: number; output: number; cost_usd: number };
  /** Absent on an older backend. */
  series?: UsagePoint[];
}

export type StoryVerdict = "approved" | "approved_edited" | "sent_back" | "rejected" | "pending";

/**
 * One story of a version, with the human's decision on it. `verdict` takes the console words
 * (approved, approved_edited, sent_back, dropped, pending) or the answer words (approve, edit,
 * send_back, drop); the badge reads either.
 */
export interface VersionStory extends Story {
  verdict?: string | null;
  /** The answer word (approve, edit, send_back, drop); null while pending. */
  decision?: string | null;
  comment?: string | null;
  /** The human's text when the story was edited. */
  edited?: string | null;
}

export interface StoryVersion {
  version: number;
  /** Every story of this version; absent or empty on an older backend (one story, the fields below). */
  stories?: VersionStory[];
  feature_summary?: string;
  proposed_at: string | null;
  user_story: string;
  acceptance_criteria: string[];
  out_of_scope: string;
  verdict: StoryVerdict;
  comment: string | null;
  final_text: string | null;
}

export interface RunDecision {
  ts: string;
  gate: GateKind;
  verdict: string;
  comment: string | null;
}

export interface Changes {
  branch: string | null;
  new_files: string[];
  diff: string;
  /** The backend cut the diff short. */
  truncated?: boolean;
}

/* ---------- Dashboard additions (DASHBOARD_SPEC.md) ---------- */

export type GraphNodeKind = "sequential" | "loop" | "agent" | "tool";

export interface GraphNode {
  id: string;
  kind: GraphNodeKind;
  label?: string;
  parent: string | null;
  model?: string | null;
  order?: number;
  max_iterations?: number | null;
  /** Set on the two human gate tools only. */
  gate?: GateKind;
}

export interface TeamGraph {
  source: "live" | "static";
  root: string;
  nodes: GraphNode[];
}

export type AgentRunState = "pending" | "active" | "done" | "waiting" | "failed";

export interface AgentGraphState {
  state: AgentRunState;
  calls: number;
  tokens: TokenPair;
  cost_usd: number;
  duration_ms: number | null;
  rounds: number;
}

export interface ToolGraphState {
  calls: number;
  last_status: string | null;
  active: boolean;
  last_args?: string | null;
  last_result?: string | null;
  last_ts?: string | null;
}

export interface GraphState {
  agents: Record<string, AgentGraphState>;
  tools: Record<string, ToolGraphState>;
  active_agent: string | null;
  active_tool: string | null;
  /** Round each loop is in, as the gates count them (agent `rounds` also counts resumes). */
  loops?: Record<string, { round: number; max_rounds: number | null }>;
}

export interface AgentMessage {
  /** Null for messages read from the ADK session (older trails), which have no audit seq. */
  seq: number | null;
  ts: string;
  agent: string | null;
  text: string;
}

export interface RunDetail extends Omit<RunSummary, "gate"> {
  stages: Stage[];
  gate: Gate | null;
  timeline: TimelineItem[];
  tests_results?: TestResult[];
  usage: RunUsage;
  stories: StoryVersion[];
  decisions: RunDecision[];
  changes: Changes | null;
  /** The latest design submitted in the run; null before one, absent on an older backend. */
  design?: DesignVersion | null;
  /** Dashboard fields: absent on an older backend, so every reader handles their absence. */
  graph_state?: GraphState | null;
  messages?: AgentMessage[];
  messages_source?: "trail" | "adk";
  max_seq?: number | null;
  /** Set on a replay (`?upto=<seq>`): the seq this detail was computed up to. */
  upto?: number | null;
}

/** On the detail endpoint `tests` is the list of run_tests results (SPEC), not the counts. */
export type RunDetailWire = Omit<RunDetail, "tests" | "tests_results"> & {
  tests: TestResult[] | TestCounts | null;
  /** Counts of the latest run_tests result, computed by the backend. */
  tests_summary?: TestCounts | null;
};

export type GateAction = "approve" | "edit" | "send_back" | "reject" | "decide";

export type StoryChoice = "approve" | "edit" | "send_back" | "drop";

/** The human's answer on one story (REVIEW_GATES_SPEC "The human's answer"). */
export interface StoryDecision {
  id: string;
  decision: StoryChoice;
  comment: string;
  edited: string;
}

export interface GateAnswer {
  action: GateAction;
  comment?: string;
  edited_story?: string;
  /** Story gate, action "decide": one per story that is not locked. */
  decisions?: StoryDecision[];
  call_id?: string;
}

export interface Health {
  adk: "up" | "down";
  adk_url: string;
  target_repo: string | null;
  github_repo: string | null;
  audit_dir: string;
  feedback_db: string;
}

export interface StoryRow {
  run_id: string;
  task: string;
  version: number;
  /** Every story of this version; absent or empty on an older backend. */
  stories?: VersionStory[];
  feature_summary?: string;
  verdict: StoryVerdict;
  user_story: string;
  acceptance_criteria: string[];
  out_of_scope: string;
  comment: string | null;
  proposed_at: string | null;
}

export interface FeedbackDecision {
  id: number | string;
  repo: string | null;
  /** "story", "architecture" or "pr"; free text in the store. */
  stage: GateKind | string;
  decision: "approved" | "changes_requested" | "rejected";
  comment: string | null;
  story: string | null;
  /** ADK invocation id of the run that answered the gate. Not a console run id: never link it. */
  run_id: string | null;
  /** The console run (ADK session) the decision belongs to; null when no audit trail names it. */
  session_id?: string | null;
  /** That run's task; "" when unknown. */
  task?: string;
  agent_models: unknown;
  commit: string | null;
  created_at: string;
  /** The human's switch: false keeps it out of later runs' lessons. Absent on an older backend. */
  lesson?: boolean;
  /** Whether later runs read it: a send-back or rejection with a comment, switched on. */
  used_as_lesson?: boolean;
}

export interface UsageReport {
  total: { runs: number; prompt: number; output: number; cost_usd: number };
  by_day: { day: string; runs: number; cost_usd: number; tokens: number }[];
  by_model: ModelUsage[];
  by_agent: AgentUsage[];
  runs: { id: string; task: string; started_at: string | null; cost_usd: number; tokens: number | TokenPair }[];
}

export interface Prices {
  currency: string;
  as_of: string;
  note?: string;
  unit?: string;
  models: Record<string, { input_per_m: number; output_per_m: number }>;
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, detail: string) {
    super(detail);
    this.status = status;
    this.name = "ApiError";
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, {
      ...init,
      headers: { Accept: "application/json", ...(init?.body ? { "Content-Type": "application/json" } : {}) },
    });
  } catch {
    throw new ApiError(0, "The console server is not reachable. Check that it is running on port 8090.");
  }
  const text = await res.text();
  let body: unknown = null;
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      body = text;
    }
  }
  if (!res.ok) {
    throw new ApiError(res.status, detailOf(body) ?? `Request failed with status ${res.status}.`);
  }
  return body as T;
}

export function detailOf(body: unknown): string | null {
  if (body && typeof body === "object" && "detail" in body) {
    const d = (body as { detail: unknown }).detail;
    if (typeof d === "string") return d;
    if (Array.isArray(d)) {
      return d
        .map((x) => (x && typeof x === "object" && "msg" in x ? String((x as { msg: unknown }).msg) : String(x)))
        .join("; ");
    }
  }
  if (typeof body === "string" && body.trim()) return body.trim().slice(0, 300);
  return null;
}

/** Normalise the detail payload: the SPEC names the run_tests list `tests`. */
export function normaliseRun(wire: RunDetailWire): RunDetail {
  const tests = wire.tests;
  const list = Array.isArray(tests) ? tests : [];
  const counts: TestCounts | null = Array.isArray(tests)
    ? (wire.tests_summary ?? countsFromResults(tests))
    : (tests ?? null);
  const { tests_summary: _summary, ...rest } = wire;
  return {
    ...rest,
    stages: wire.stages ?? [],
    timeline: wire.timeline ?? [],
    stories: wire.stories ?? [],
    decisions: wire.decisions ?? [],
    usage: wire.usage ?? { by_agent: [], by_model: [], total: { prompt: 0, output: 0, cost_usd: 0 } },
    changes: wire.changes ?? null,
    messages: wire.messages ?? [],
    tests: counts,
    tests_results: list,
  };
}

/** The newest run_tests result that has counts. The backend sends the list in time order. */
export function latestTestResult(results: TestResult[]): TestResult | null {
  for (let i = results.length - 1; i >= 0; i--) {
    if (results[i].total != null) return results[i];
  }
  return null;
}

/** Counts of the latest run_tests result. */
export function countsFromResults(results: TestResult[]): TestCounts | null {
  const last = latestTestResult(results);
  if (!last || last.total == null) return null;
  return { passed: last.passed ?? 0, failed: last.failed ?? 0, total: last.total };
}

/** Gate kind of a summary row, whatever form the backend sends it in. */
export function gateKindOf(gate: RunSummary["gate"]): GateKind | null {
  if (!gate) return null;
  if (typeof gate === "string") return gate;
  return gate.kind;
}

const enc = encodeURIComponent;

export const api = {
  health: () => request<Health>("/api/health"),
  runs: () => request<RunSummary[]>("/api/runs"),
  startRun: (task: string) =>
    request<{ id: string }>("/api/runs", { method: "POST", body: JSON.stringify({ task }) }),
  /** `upto` replays the run as it stood at that audit seq (DASHBOARD_SPEC "?upto"). */
  run: async (id: string, upto?: number | null) =>
    normaliseRun(
      await request<RunDetailWire>(`/api/runs/${enc(id)}${upto != null ? `?upto=${Math.floor(upto)}` : ""}`),
    ),
  graph: () => request<TeamGraph>("/api/graph"),
  answerGate: (id: string, answer: GateAnswer) =>
    request<unknown>(`/api/runs/${enc(id)}/gate`, { method: "POST", body: JSON.stringify(answer) }),
  stories: () => request<StoryRow[]>("/api/stories"),
  feedback: (gate?: GateKind) => request<FeedbackDecision[]>(`/api/feedback${gate ? `?gate=${gate}` : ""}`),
  setLesson: (id: FeedbackDecision["id"], lesson: boolean) =>
    request<FeedbackDecision>(`/api/feedback/${enc(String(id))}`, { method: "PATCH", body: JSON.stringify({ lesson }) }),
  usage: () => request<UsageReport>("/api/usage"),
  prices: () => request<Prices>("/api/prices"),
};
