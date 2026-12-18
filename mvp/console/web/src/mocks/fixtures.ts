// Fixtures shaped like SPEC.md and REVIEW_GATES_SPEC.md responses. Used by tests.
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
    id: "c0ffee00-4444-4aaa-8bbb-000000000004",
    task: "Let visitors book a clinic appointment",
    status: "waiting_design",
    started_at: "2026-12-11T08:00:00Z",
    ended_at: null,
    duration_ms: 180_000,
    tokens: { prompt: 40_000, output: 2_100 },
    cost_usd: 0.012,
    pr_url: null,
    current_agent: "architecture",
    tests: null,
    gate: "architecture",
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

/** A story gate as the new backend sends it: three stories, round 1 of 2. */
export const storyGate: Gate = {
  kind: "story",
  tool: "submit_stories",
  call_id: "adk-call-1",
  round: 1,
  max_rounds: 2,
  can_send_back: true,
  story: {
    feature_summary: "Visitors can reach the team through a contact page.",
    stories: [
      {
        id: "S1",
        title: "Contact page",
        user_story: "As a visitor, I want a contact page so that I can reach the team.",
        acceptance_criteria: ["A Contact link appears in the header", "The form has name, email and message fields"],
        out_of_scope: "Spam protection",
        technical_notes: "New contact.html; link it from the nav in index.html.",
        locked: false,
      },
      {
        id: "S2",
        title: "Message is sent",
        user_story: "As a visitor, I want my message sent to the team so that someone answers me.",
        acceptance_criteria: ["After sending, the visitor sees a thank-you message"],
        out_of_scope: "Replies by text message",
        technical_notes: "POST /api/contact returns 201; mail via the existing mailer.",
        locked: false,
      },
      {
        id: "S3",
        title: "Missing email",
        user_story: "As a visitor, I want a clear message when I forget my email so that I can fix it.",
        acceptance_criteria: ["Sending without an email shows 'Please add your email'"],
        out_of_scope: "",
        technical_notes: "",
        locked: false,
      },
    ],
    plain_language_warnings: ["S2: 'endpoint'"],
    size_warnings: ["S1: 3 acceptance criteria"],
    text: "S1: Contact page\nAs a visitor, I want a contact page so that I can reach the team.\n\nS2: Message is sent\n...\n\nS3: Missing email\n...",
    user_story: "As a visitor, I want a contact page so that I can reach the team.",
    acceptance_criteria: ["A Contact link appears in the header", "The form has name, email and message fields"],
    out_of_scope: "Spam protection",
  },
  architecture: null,
  pr: null,
};

/** Round 2 of 2: S1 was approved in round 1 and is locked; nothing can be sent back. */
export const storyGateRound2: Gate = {
  ...storyGate,
  call_id: "adk-call-3",
  round: 2,
  can_send_back: false,
  story: {
    ...storyGate.story!,
    stories: storyGate.story!.stories!.map((s) => (s.id === "S1" ? { ...s, locked: true } : s)),
    plain_language_warnings: [],
  },
};

/** An old submit_story trail, as the new backend shows it: one story S1, no technical notes. */
export const legacyStoryGate: Gate = {
  kind: "story",
  tool: "submit_story",
  call_id: "adk-call-old",
  round: 1,
  max_rounds: 2,
  can_send_back: true,
  story: {
    feature_summary: "",
    stories: [
      {
        id: "S1",
        title: "",
        user_story: "As a visitor, I want a services page so that I can see what the clinic offers.",
        acceptance_criteria: ["The page lists every service"],
        out_of_scope: "Prices",
        technical_notes: "",
        locked: false,
      },
    ],
    plain_language_warnings: [],
    text: "As a visitor, I want a services page so that I can see what the clinic offers.\n\n1. The page lists every service",
    user_story: "As a visitor, I want a services page so that I can see what the clinic offers.",
    acceptance_criteria: ["The page lists every service"],
    out_of_scope: "Prices",
  },
  architecture: null,
  pr: null,
};

export const docsDiff = `diff --git a/docs/adr/0004-contact-form.md b/docs/adr/0004-contact-form.md
new file mode 100644
--- /dev/null
+++ b/docs/adr/0004-contact-form.md
@@ -0,0 +1,5 @@
+# 4. Contact form sends mail through the existing mailer
+
+Status: proposed
+
+We reuse the mailer so no new service is added.
`;

export const architectureGate: Gate = {
  kind: "architecture",
  call_id: "adk-call-4",
  round: 1,
  max_rounds: 2,
  can_send_back: true,
  story: null,
  architecture: {
    design_impact: true,
    summary: "The contact form reuses the existing mailer. One new decision record explains why no new service is added.",
    files: ["docs/adr/0004-contact-form.md"],
    docs_diff: docsDiff,
  },
  pr: null,
};

export const prGate: Gate = {
  kind: "pr",
  call_id: "adk-call-2",
  round: 1,
  max_rounds: 3,
  can_send_back: true,
  story: null,
  architecture: null,
  pr: {
    title: "Add contact page",
    body: "Adds contact.html and a header link.",
    tests: {
      latest: {
        ts: "2026-12-11T09:40:00Z",
        agent: "testing",
        status: "failed",
        total: 13,
        passed: 11,
        failed: 1,
        skipped: 1,
        failures: [{ test: "tests/test_contact.py::test_form", message: "AssertionError: form missing" }],
        cases: [
          { test: "tests/test_contact.py::test_link", outcome: "passed" },
          { test: "tests/test_contact.py::test_form", outcome: "failed" },
          { test: "tests/test_contact.py::test_spam", outcome: "skipped" },
        ],
      },
      fresh: false,
      new_test_files: ["tests/test_contact.py"],
    },
  },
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
    { key: "design_gate", label: "Architecture review (you)", state: "pending", rounds: 0, duration_ms: null },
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
      "code_analysis/submit_stories": { calls: 1, last_status: "pending", active: false, last_args: "story", last_result: null, last_ts: "2026-12-11T09:30:06Z" },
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
      feature_summary: storyGate.story!.feature_summary,
      stories: storyGate.story!.stories!.map((s) => ({ ...s, verdict: "pending", comment: null })),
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

/** A run waiting at the architecture review, with three stories decided one by one. */
export const designDetail: RunDetailWire = {
  ...runs[2],
  gate: architectureGate,
  stages: runDetail.stages.map((st) => ({
    ...st,
    state: st.key === "design_gate" ? ("waiting" as const) : ["orchestrator", "code_analysis", "story_gate", "architecture"].includes(st.key) ? ("done" as const) : ("pending" as const),
    rounds: st.key === "story_gate" || st.key === "code_analysis" ? 2 : st.rounds,
  })),
  timeline: runDetail.timeline.slice(0, 3),
  tests: [],
  usage: runDetail.usage,
  stories: [
    {
      version: 1,
      proposed_at: "2026-12-11T08:01:00Z",
      user_story: "As a patient, I want to book an appointment online.",
      acceptance_criteria: ["I can pick a free slot"],
      out_of_scope: "",
      verdict: "sent_back",
      comment: "S2 needs a plain wording.",
      final_text: null,
      feature_summary: "Patients book appointments online.",
      stories: [
        { id: "S1", title: "Pick a slot", user_story: "As a patient, I want to book an appointment online.", acceptance_criteria: ["I can pick a free slot"], out_of_scope: "", technical_notes: "", verdict: "approve", comment: null },
        { id: "S2", title: "Confirmation", user_story: "As a patient, I want a 201 response.", acceptance_criteria: ["The endpoint returns 201"], out_of_scope: "", technical_notes: "", verdict: "send_back", comment: "Say it in plain words." },
        { id: "S3", title: "Reminders", user_story: "As a patient, I want a reminder by text.", acceptance_criteria: ["A text arrives a day before"], out_of_scope: "", technical_notes: "", verdict: "drop", comment: "Not now." },
      ],
    },
    {
      version: 2,
      proposed_at: "2026-12-11T08:03:00Z",
      user_story: "As a patient, I want to book an appointment online.",
      acceptance_criteria: ["I can pick a free slot"],
      out_of_scope: "",
      verdict: "approved",
      comment: null,
      final_text: null,
      feature_summary: "Patients book appointments online.",
      stories: [
        { id: "S1", title: "Pick a slot", user_story: "As a patient, I want to book an appointment online.", acceptance_criteria: ["I can pick a free slot"], out_of_scope: "", technical_notes: "", locked: true, verdict: "approved", comment: null },
        { id: "S2", title: "Confirmation", user_story: "As a patient, I want to see my booking confirmed so that I know it worked.", acceptance_criteria: ["After booking, I see the date and time"], out_of_scope: "", technical_notes: "POST /api/bookings returns 201.", verdict: "approved", comment: null },
      ],
    },
  ],
  decisions: [
    { ts: "2026-12-11T08:02:00Z", gate: "story", verdict: "sent_back", comment: "S2 needs a plain wording." },
    { ts: "2026-12-11T08:04:00Z", gate: "story", verdict: "approved", comment: null },
  ],
  changes: null,
  messages: [],
  max_seq: 3,
};

export const graph: TeamGraph = { ...FALLBACK_GRAPH, source: "live" };

export const stories: StoryRow[] = [runDetail, designDetail].flatMap((d) =>
  d.stories.map((s) => ({
    run_id: d.id,
    task: d.task,
    version: s.version,
    verdict: s.verdict,
    user_story: s.user_story,
    acceptance_criteria: s.acceptance_criteria,
    out_of_scope: s.out_of_scope,
    comment: s.comment,
    proposed_at: s.proposed_at,
    stories: s.stories,
    feature_summary: s.feature_summary,
  })),
);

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
    lesson: true, used_as_lesson: true,
  },
  {
    id: 3,
    repo: "sample_site",
    stage: "architecture",
    decision: "approved",
    comment: "Good, keep the mailer.",
    story: null,
    run_id: "e-invocation-4",
    session_id: designDetail.id,
    task: designDetail.task,
    agent_models: {},
    commit: null,
    created_at: "2026-12-11T08:06:00Z",
    lesson: true, used_as_lesson: false,
  },
  {
    id: 4,
    repo: "sample_site",
    stage: "story",
    decision: "changes_requested",
    comment: "Say it in plain words.",
    story: "S2: Confirmation\nAs a patient, I want a 201 response.",
    run_id: "e-invocation-4",
    session_id: designDetail.id,
    task: designDetail.task,
    agent_models: {},
    commit: null,
    created_at: "2026-12-11T08:02:00Z",
    lesson: false, used_as_lesson: false,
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
    lesson: true, used_as_lesson: true,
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
  [`/api/runs/${designDetail.id}`]: designDetail,
  "/api/graph": graph,
  "/api/stories": stories,
  "/api/feedback": feedback,
  "/api/usage": usage,
  "/api/prices": prices,
};
