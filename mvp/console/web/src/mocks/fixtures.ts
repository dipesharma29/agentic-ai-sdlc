// Fixtures shaped like SPEC.md responses. Used only by tests.
import type {
  FeedbackDecision,
  Gate,
  Health,
  Prices,
  RunDetailWire,
  RunSummary,
  StoryRow,
  TeamGraph,
  UsageReport,
} from "../api";
import { FALLBACK_GRAPH } from "../graph";

export const health: Health = {
  adk: "up",
  adk_url: "http://dev-team:8000",
  target_repo: "sample_site",
  github_repo: "dipesharma29/sample-site",
  audit_dir: "runs",
  feedback_db: "feedback.db",
};

export const runs: RunSummary[] = [
  {
    id: "c0ffee00-1111-4aaa-8bbb-000000000001",
    task: "Add a contact page with a form that emails the team",
    status: "waiting_story",
    started_at: "2026-12-11T09:30:00Z",
    ended_at: null,
    duration_ms: 64_000,
    tokens: { prompt: 12_000, output: 431 },
    cost_usd: 0.0047,
    pr_url: null,
    current_agent: "code_analysis",
    tests: null,
    gate: "story",
  },
  {
    id: "c0ffee00-2222-4aaa-8bbb-000000000002",
    task: "Fix the broken footer links",
    status: "pr_opened",
    started_at: "2026-12-10T14:00:00Z",
    ended_at: "2026-12-10T14:09:12Z",
    duration_ms: 552_000,
    tokens: { prompt: 98_000, output: 7_400 },
    cost_usd: 0.0479,
    pr_url: "https://github.com/dipesharma29/sample-site/pull/12",
    current_agent: null,
    tests: { passed: 12, failed: 0, total: 12 },
    gate: null,
  },
  {
    id: "c0ffee00-3333-4aaa-8bbb-000000000003",
    task: "Translate the services page",
    status: "failed",
    started_at: "2026-12-08T10:00:00Z",
    ended_at: "2026-12-08T10:01:00Z",
    duration_ms: 60_000,
    tokens: { prompt: 0, output: 0 },
    cost_usd: 0,
    pr_url: null,
    current_agent: "coding",
    tests: { passed: 11, failed: 1, total: 12 },
    gate: null,
  },
];

export const storyGate: Gate = {
  kind: "story",
  call_id: "adk-call-1",
  story: {
    user_story: "As a visitor, I want a contact page so that I can reach the team.",
    acceptance_criteria: ["A Contact link appears in the header", "The form has name, email and message fields"],
    out_of_scope: "Spam protection",
    text: "As a visitor, I want a contact page so that I can reach the team.\n\n1. A Contact link appears in the header\n2. The form has name, email and message fields",
  },
  pr: null,
};

export const prGate: Gate = {
  kind: "pr",
  call_id: "adk-call-2",
  story: null,
  pr: { title: "Add contact page", body: "Adds contact.html and a header link." },
};

export const diff = `diff --git a/contact.html b/contact.html
new file mode 100644
index 0000000..e69de29
--- /dev/null
+++ b/contact.html
@@ -0,0 +1,3 @@
+<main>
+  <h1>Contact</h1>
+</main>
diff --git a/index.html b/index.html
index 1111111..2222222 100644
--- a/index.html
+++ b/index.html
@@ -10,3 +10,4 @@
 <nav>
-  <a href="/about">About</a>
+  <a href="/about.html">About</a>
+  <a href="/contact.html">Contact</a>
 </nav>
`;

export const runDetail: RunDetailWire = {
  ...runs[0],
  gate: storyGate,
  stages: [
    { key: "orchestrator", label: "Orchestrator", state: "done", rounds: 1, duration_ms: 4200 },
    { key: "code_analysis", label: "Code analysis", state: "done", rounds: 1, duration_ms: 31_000 },
    { key: "story_gate", label: "Story review", state: "waiting", rounds: 1, duration_ms: null },
    { key: "architecture", label: "Architecture", state: "pending", rounds: 0, duration_ms: null },
    { key: "coding", label: "Coding", state: "pending", rounds: 0, duration_ms: null },
    { key: "testing", label: "Testing", state: "pending", rounds: 0, duration_ms: null },
    { key: "code_review", label: "Code review", state: "pending", rounds: 0, duration_ms: null },
    { key: "pr_gate", label: "PR review", state: "pending", rounds: 0, duration_ms: null },
  ],
  timeline: [
    { seq: 1, ts: "2026-12-11T09:30:00Z", agent: null, kind: "run", title: "Run started", detail: null, status: null, duration_ms: null },
    { seq: 2, ts: "2026-12-11T09:30:01Z", agent: "orchestrator", kind: "agent", title: "Orchestrator started", detail: null, status: null, duration_ms: null },
    { seq: 3, ts: "2026-12-11T09:30:02Z", agent: "code_analysis", kind: "model", title: "Model call, 4,000 tokens", detail: null, status: null, duration_ms: 900 },
    { seq: 4, ts: "2026-12-11T09:30:03Z", agent: "code_analysis", kind: "model", title: "Model call, 8,431 tokens", detail: null, status: null, duration_ms: 1100 },
    { seq: 5, ts: "2026-12-11T09:30:04Z", agent: "code_analysis", kind: "tool", title: "read_file", detail: "index.html", status: "success", duration_ms: 12 },
    { seq: 6, ts: "2026-12-11T09:30:05Z", agent: "code_analysis", kind: "error", title: "Tool failed", detail: "list_dir: not found", status: "error", duration_ms: null },
  ],
  tests: [
    {
      ts: "2026-12-11T09:40:00Z",
      agent: "testing",
      status: "failed",
      total: 13,
      passed: 12,
      failed: 1,
      skipped: 0,
      failures: [{ test: "tests/test_contact.py::test_form", message: "AssertionError: form missing" }],
    },
  ],
  usage: {
    by_agent: [
      { agent: "code_analysis", model: "gemini-3.5-flash", prompt: 12_000, output: 431, cost_usd: 0.0219, duration_ms: 31_000, turns: 2 },
      { agent: "orchestrator", model: "mystery-model", prompt: 500, output: 20, cost_usd: 0, duration_ms: 4200, turns: 1, priced: false },
    ],
    by_model: [{ model: "gemini-3.5-flash", prompt: 12_000, output: 431, cost_usd: 0.0219 }],
    total: { prompt: 12_500, output: 451, cost_usd: 0.0219 },
    series: [
      { seq: 3, ts: "2026-12-11T09:30:02Z", agent: "code_analysis", prompt: 3_900, output: 100, cost_usd: 0.007 },
      { seq: 4, ts: "2026-12-11T09:30:03Z", agent: "code_analysis", prompt: 12_500, output: 451, cost_usd: 0.0219 },
    ],
  },
  graph_state: {
    agents: {
      orchestrator: { state: "done", calls: 1, tokens: { prompt: 500, output: 20 }, cost_usd: 0, duration_ms: 4200, rounds: 1 },
      code_analysis: { state: "waiting", calls: 2, tokens: { prompt: 12_000, output: 431 }, cost_usd: 0.0219, duration_ms: 31_000, rounds: 1 },
    },
    tools: {
      "code_analysis/read_file": { calls: 1, last_status: "success", active: false, last_args: "index.html", last_result: "<html>…", last_ts: "2026-12-11T09:30:04Z" },
      "code_analysis/list_files": { calls: 1, last_status: "error", active: false, last_args: "{}", last_result: "not found", last_ts: "2026-12-11T09:30:05Z" },
      "code_analysis/submit_story": { calls: 1, last_status: "pending", active: false, last_args: "story", last_result: null, last_ts: "2026-12-11T09:30:06Z" },
    },
    active_agent: null,
    active_tool: null,
  },
  messages: [
    { seq: 2, ts: "2026-12-11T09:30:01Z", agent: "orchestrator", text: "Plan: add a contact page.\nThen link it from the header." },
    { seq: 6, ts: "2026-12-11T09:30:05Z", agent: "code_analysis", text: "<b>Not bold</b> The site has no contact page yet." },
  ],
  messages_source: "trail",
  max_seq: 6,
  stories: [
    {
      version: 1,
      proposed_at: "2026-12-11T09:31:00Z",
      user_story: "As a visitor, I want to contact the team.",
      acceptance_criteria: ["A form exists"],
      out_of_scope: "",
      verdict: "sent_back",
      comment: "Name the fields.",
      final_text: null,
    },
    {
      version: 2,
      proposed_at: "2026-12-11T09:33:00Z",
      user_story: storyGate.story!.user_story,
      acceptance_criteria: storyGate.story!.acceptance_criteria,
      out_of_scope: "Spam protection",
      verdict: "pending",
      comment: null,
      final_text: null,
    },
  ],
  decisions: [{ ts: "2026-12-11T09:32:00Z", gate: "story", verdict: "sent_back", comment: "Name the fields." }],
  changes: { branch: "agent/contact-page", new_files: ["contact.html"], diff },
};

/** A finished run (not live): the dashboard offers replay. */
export const finishedDetail: RunDetailWire = {
  ...runs[1],
  gate: null,
  stages: runDetail.stages.map((st) => ({ ...st, state: "done" as const, rounds: st.key === "coding" ? 2 : 1 })),
  timeline: runDetail.timeline.slice(0, 5),
  tests: [],
  usage: runDetail.usage,
  stories: [],
  decisions: [],
  changes: null,
  messages: [{ seq: 3, ts: "2026-12-10T14:01:00Z", agent: "coding", text: "Fixed the footer links." }],
  max_seq: 10,
};

export const graph: TeamGraph = { ...FALLBACK_GRAPH, source: "live" };

export const stories: StoryRow[] = runDetail.stories.map((s) => ({
  run_id: runDetail.id,
  task: runDetail.task,
  version: s.version,
  verdict: s.verdict,
  user_story: s.user_story,
  acceptance_criteria: s.acceptance_criteria,
  out_of_scope: s.out_of_scope,
  comment: s.comment,
  proposed_at: s.proposed_at,
}));

export const feedback: FeedbackDecision[] = [
  {
    id: 1,
    repo: "sample_site",
    stage: "story",
    decision: "changes_requested",
    comment: "Name the fields.",
    story: null,
    run_id: "e-invocation-1",
    session_id: runDetail.id,
    task: runDetail.task,
    agent_models: {},
    commit: null,
    created_at: "2026-12-11T09:32:00Z",
  },
  {
    id: 2,
    repo: "sample_site",
    stage: "pr",
    decision: "rejected",
    comment: "Old trail gone.",
    story: null,
    run_id: "e-invocation-orphan",
    session_id: null,
    task: "",
    agent_models: {},
    commit: null,
    created_at: "2026-12-10T09:32:00Z",
  },
];

export const usage: UsageReport = {
  total: { runs: 3, prompt: 110_000, output: 7_831, cost_usd: 0.0526 },
  by_day: [
    { day: "2026-12-08", runs: 1, cost_usd: 0, tokens: 0 },
    { day: "2026-12-10", runs: 1, cost_usd: 0.0479, tokens: 105_400 },
    { day: "2026-12-11", runs: 1, cost_usd: 0.0047, tokens: 12_431 },
  ],
  by_model: [{ model: "gemini-3.5-flash", prompt: 110_000, output: 7_831, cost_usd: 0.0526 }],
  by_agent: [{ agent: "coding", model: "gemini-3.5-flash", prompt: 60_000, output: 5_000, cost_usd: 0.03, duration_ms: 1000, turns: 4 }],
  runs: runs.map((r) => ({ id: r.id, task: r.task, started_at: r.started_at, cost_usd: r.cost_usd, tokens: r.tokens })),
};

export const prices: Prices = {
  currency: "USD",
  as_of: "2026-12",
  models: { "gemini-3.5-flash": { input_per_m: 1.5, output_per_m: 9 } },
};

/** Route table for a fake fetch: path (no query) -> body, or [status, body]. */
export const routes: Record<string, unknown> = {
  "/api/health": health,
  "/api/runs": runs,
  [`/api/runs/${runDetail.id}`]: runDetail,
  [`/api/runs/${finishedDetail.id}`]: finishedDetail,
  "/api/graph": graph,
  "/api/stories": stories,
  "/api/feedback": feedback,
  "/api/usage": usage,
  "/api/prices": prices,
};
