import { useState } from "react";
import type { RunUsage, StoryVersion, TestResult, VersionStory } from "../api";
import { agentLabel, costLabel, formatDate, formatDuration, formatInt, formatTokens, isoTitle } from "../format";
import { wordDiff } from "../diff";
import { StoryBody } from "./GatePanel";
import { Chevron, Dash, Empty, VerdictBadge } from "./ui";
import { verdictBadge } from "../status";

/* ---------- Tests ---------- */

export function FailureMessage({ text }: { text: string }) {
  const [open, setOpen] = useState(false);
  const long = text.split("\n").length > 6 || text.length > 600;
  return (
    <>
      <pre className={`codeblock${long && !open ? " clamped" : ""}`}>{text}</pre>
      {long ? (
        <button type="button" className="link-btn" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
          {open ? "Show less" : "Show all"}
        </button>
      ) : null}
    </>
  );
}

export function TestsPanel({ results }: { results: TestResult[] }) {
  if (results.length === 0) {
    return <Empty sentence="No test runs yet." next="Results appear when the Testing agent runs the suite." />;
  }
  const sorted = [...results].sort((a, b) => (b.ts ?? "").localeCompare(a.ts ?? ""));
  return (
    <div>
      {sorted.map((r, i) => (
        <section key={`${r.ts}-${i}`} className="test-block" aria-label={`Test run at ${formatDate(r.ts)}`}>
          <div className="test-head">
            {r.total != null ? (
              <p className="sum">
                {r.passed ?? 0} passed,{" "}
                <span className={(r.failed ?? 0) > 0 ? "danger-num" : undefined}>{r.failed ?? 0} failed</span>,{" "}
                {r.skipped ?? 0} skipped
              </p>
            ) : (
              <p className="sum">Status: {r.status || "unknown"}</p>
            )}
            <span className="note">
              <time dateTime={isoTitle(r.ts)} title={isoTitle(r.ts)}>
                {formatDate(r.ts)}
              </time>
              {r.agent ? `  ${agentLabel(r.agent)}` : ""}
            </span>
          </div>
          {r.failures.length > 0 ? (
            <ul className="failures">
              {r.failures.map((f, j) => (
                <li key={j}>
                  <div className="name">{f.test}</div>
                  {f.message ? <FailureMessage text={f.message} /> : null}
                </li>
              ))}
            </ul>
          ) : null}
        </section>
      ))}
    </div>
  );
}

/* ---------- Usage (per run) ---------- */

export function UsagePanel({ usage }: { usage: RunUsage }) {
  if (usage.by_agent.length === 0) {
    return <Empty sentence="No model usage recorded yet." next="Token counts appear after the first model call." />;
  }
  const total = usage.total;
  const totalTokens = total.prompt + total.output;
  return (
    <div className="table-wrap">
      <div className="table-scroll">
        <table className="data">
          <caption className="sr-only">Usage per agent</caption>
          <colgroup>
            <col />
            <col className="col-opt" />
            <col style={{ width: 120 }} />
            <col style={{ width: 120 }} />
            <col className="col-opt" style={{ width: 80 }} />
            <col className="col-opt" style={{ width: 96 }} />
            <col style={{ width: 112 }} />
          </colgroup>
          <thead>
            <tr>
              <th scope="col">Agent</th>
              <th scope="col" className="col-opt">
                Model
              </th>
              <th scope="col" className="num">
                Prompt tokens
              </th>
              <th scope="col" className="num">
                Output tokens
              </th>
              <th scope="col" className="num col-opt">
                Turns
              </th>
              <th scope="col" className="num col-opt">
                Duration
              </th>
              <th scope="col" className="num">
                Cost (est.)
              </th>
            </tr>
          </thead>
          <tbody>
            {usage.by_agent.map((a) => {
              const c = costLabel(a.cost_usd, a.prompt + a.output, a.priced, a.model);
              return (
                <tr key={`${a.agent}-${a.model}`}>
                  <td title={a.agent}>{agentLabel(a.agent)}</td>
                  <td className="col-opt mono" style={{ fontSize: "var(--text-sm)" }} title={a.model ?? undefined}>
                    {a.model ?? <Dash />}
                  </td>
                  <td className="num" title={formatInt(a.prompt)}>
                    {formatTokens(a.prompt)}
                  </td>
                  <td className="num" title={formatInt(a.output)}>
                    {formatTokens(a.output)}
                  </td>
                  <td className="num col-opt">{a.turns}</td>
                  <td className="num col-opt">{a.duration_ms != null ? formatDuration(a.duration_ms) : <Dash />}</td>
                  <td className="num" title={c.title}>
                    {c.text}
                  </td>
                </tr>
              );
            })}
          </tbody>
          <tfoot>
            <tr>
              <td>Total</td>
              <td className="col-opt" />
              <td className="num" title={formatInt(total.prompt)}>
                {formatTokens(total.prompt)}
              </td>
              <td className="num" title={formatInt(total.output)}>
                {formatTokens(total.output)}
              </td>
              <td className="col-opt" />
              <td className="col-opt" />
              <td className="num">{costLabel(total.cost_usd, totalTokens, undefined).text}</td>
            </tr>
          </tfoot>
        </table>
      </div>
    </div>
  );
}

/* ---------- Stories (per run) ---------- */

function VersionDiff({ prev, cur }: { prev: StoryVersion; cur: StoryVersion }) {
  const parts = wordDiff(storyPlain(prev), storyPlain(cur));
  return (
    <p className="prose" style={{ whiteSpace: "pre-wrap" }}>
      {parts.map((p, i) =>
        p.kind === "same" ? (
          <span key={i}>{p.text}</span>
        ) : p.kind === "add" ? (
          <ins key={i} className="word-add">
            {p.text}
          </ins>
        ) : (
          <del key={i} className="word-del">
            {p.text}
          </del>
        ),
      )}
    </p>
  );
}

export function storyPlain(
  s: Pick<StoryVersion, "user_story" | "acceptance_criteria" | "out_of_scope"> & { stories?: VersionStory[] },
): string {
  if (s.stories && s.stories.length > 0) {
    return s.stories
      .map((x) => [`${x.id}${x.title ? `: ${x.title}` : ""}`, storyPlain({ ...x, stories: undefined })].join("\n"))
      .join("\n\n");
  }
  const lines = [s.user_story, ...s.acceptance_criteria.map((c, i) => `${i + 1}. ${c}`)];
  if (s.out_of_scope) lines.push(`Out of scope: ${s.out_of_scope}`);
  return lines.join("\n");
}

/** Every story of a version with its own verdict; an older version is one story. */
export function VersionStories({
  v,
}: {
  v: Pick<StoryVersion, "user_story" | "acceptance_criteria" | "out_of_scope" | "stories" | "feature_summary">;
}) {
  const list = v.stories ?? [];
  if (list.length === 0) {
    return <StoryBody user_story={v.user_story} acceptance_criteria={v.acceptance_criteria ?? []} out_of_scope={v.out_of_scope} />;
  }
  return (
    <div className="version-stories">
      {v.feature_summary ? <p className="prose">{v.feature_summary}</p> : null}
      <ol className="vs-list">
        {list.map((s) => {
          // a story approved in an earlier round is locked: it is not pending in this one
          const b =
            s.locked && (!s.verdict || s.verdict === "pending")
              ? { label: "Approved in an earlier round", family: "success" }
              : s.verdict
                ? verdictBadge(s.verdict)
                : null;
          return (
            <li key={s.id} className="vs-item">
              <div className="vs-head">
                <span className="story-id mono">{s.id}</span>
                {s.title ? <span className="vs-title">{s.title}</span> : null}
                {b ? <span className={`badge badge-${b.family}`}>{b.label}</span> : null}
              </div>
              <p className="vs-text">{s.edited || s.user_story}</p>
              {s.edited && s.edited !== s.user_story ? (
                <p className="note">Proposed: {s.user_story}</p>
              ) : null}
              {s.acceptance_criteria?.length ? (
                <ol className="criteria">
                  {s.acceptance_criteria.map((c, i) => (
                    <li key={i}>{c}</li>
                  ))}
                </ol>
              ) : null}
              {s.out_of_scope ? <p className="note">Out of scope: {s.out_of_scope}</p> : null}
              {s.technical_notes ? (
                <details className="tech-notes">
                  <summary>
                    <Chevron /> Technical notes (for developers)
                  </summary>
                  <p className="reveal">{s.technical_notes}</p>
                </details>
              ) : null}
              <CommentBlock text={s.comment ?? null} />
            </li>
          );
        })}
      </ol>
    </div>
  );
}

export function VersionHead({ v }: { v: StoryVersion }) {
  return (
    <div className="version-head">
      <span className="v">Version {v.version}</span>
      <VerdictBadge verdict={v.verdict} />
      {v.proposed_at ? (
        <time dateTime={isoTitle(v.proposed_at)} title={isoTitle(v.proposed_at)}>
          {formatDate(v.proposed_at)}
        </time>
      ) : null}
    </div>
  );
}

export function CommentBlock({ text }: { text: string | null }) {
  if (!text) return null;
  return (
    <div className="comment-block">
      <h3>Comment</h3>
      <p>{text}</p>
    </div>
  );
}

export function StoriesPanel({ stories }: { stories: StoryVersion[] }) {
  if (stories.length === 0) {
    return <Empty sentence="No stories yet." next="Stories appear when the team proposes one in this run." />;
  }
  const sorted = [...stories].sort((a, b) => b.version - a.version);
  return (
    <div className="version-list">
      {sorted.map((v) => {
        const prev = stories.find((s) => s.version === v.version - 1);
        return (
          <article key={v.version} className="version-item">
            <VersionHead v={v} />
            <div style={{ display: "grid", gap: 16 }}>
              <VersionStories v={v} />
              {v.verdict === "approved_edited" && v.final_text ? (
                <div className="part" style={{ display: "grid", gap: 4 }}>
                  <h3>Approved text, as edited by you</h3>
                  <p className="story-text prose">{v.final_text}</p>
                </div>
              ) : null}
              <CommentBlock text={v.comment} />
              {prev ? (
                <details className="earlier">
                  <summary>
                    <Chevron /> Changes from version {prev.version}
                  </summary>
                  <div className="older reveal">
                    <VersionDiff prev={prev} cur={v} />
                  </div>
                </details>
              ) : null}
            </div>
          </article>
        );
      })}
    </div>
  );
}

