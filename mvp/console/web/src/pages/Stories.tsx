import { useEffect, useMemo } from "react";
import { Link } from "react-router-dom";
import { api, type StoryRow, type StoryVersion } from "../api";
import { useResource } from "../hooks";
import { CopyId, Empty, ErrorBox, PageHeader, Time } from "../components/ui";
import { StoryBody } from "../components/GatePanel";
import { CommentBlock, VersionHead } from "../components/Panels";
import { Chevron } from "../components/ui";

interface Group {
  run_id: string;
  task: string;
  latestAt: string | null;
  versions: StoryRow[];
}

export function groupStories(rows: StoryRow[]): Group[] {
  const map = new Map<string, Group>();
  for (const r of rows) {
    let g = map.get(r.run_id);
    if (!g) {
      g = { run_id: r.run_id, task: r.task, latestAt: null, versions: [] };
      map.set(r.run_id, g);
    }
    g.versions.push(r);
    if (r.proposed_at && (!g.latestAt || r.proposed_at > g.latestAt)) g.latestAt = r.proposed_at;
  }
  const groups = Array.from(map.values());
  for (const g of groups) g.versions.sort((a, b) => b.version - a.version);
  // newest first; keep API order for groups without dates
  return groups.sort((a, b) => (b.latestAt ?? "").localeCompare(a.latestAt ?? ""));
}

function asVersion(r: StoryRow): StoryVersion {
  return {
    version: r.version,
    proposed_at: r.proposed_at,
    user_story: r.user_story,
    acceptance_criteria: r.acceptance_criteria ?? [],
    out_of_scope: r.out_of_scope,
    verdict: r.verdict,
    comment: r.comment,
    final_text: null,
  };
}

export default function StoriesPage() {
  useEffect(() => {
    document.title = "Stories - AI DLC";
  }, []);
  const res = useResource(() => api.stories(), [], true, 5000);
  const groups = useMemo(() => groupStories(res.data ?? []), [res.data]);

  return (
    <>
      <PageHeader title="Stories" sub="Every story the team proposed, grouped by run. The latest version is shown in full." />
      {res.error && !res.data ? (
        <ErrorBox title="Could not load stories" error={res.error} onRetry={() => void res.reload()} />
      ) : !res.data ? (
        <div aria-busy="true">
          <p className="sr-only" role="status">
            Loading stories…
          </p>
          {[0, 1].map((i) => (
            <div key={i} className="story-group" aria-hidden="true">
              <span className="sk" style={{ width: "40%", marginBottom: 16 }} />
              <span className="sk" style={{ width: "60%", marginBottom: 8 }} />
              <span className="sk" style={{ width: "30%" }} />
            </div>
          ))}
        </div>
      ) : groups.length === 0 ? (
        <Empty sentence="No stories yet." next="Stories appear when the team proposes one in a run." />
      ) : (
        <div>
          {groups.map((g) => {
            const [latest, ...older] = g.versions;
            return (
              <section key={g.run_id} className="story-group" aria-labelledby={`sg-${g.run_id}`}>
                <div className="story-group-head">
                  <Link id={`sg-${g.run_id}`} to={`/runs/${encodeURIComponent(g.run_id)}?tab=stories`}>
                    {g.task || "Untitled run"}
                  </Link>
                  <CopyId id={g.run_id} />
                  <span className="note">
                    <Time value={g.latestAt} />
                  </span>
                </div>
                <VersionHead v={asVersion(latest)} />
                {latest.verdict === "pending" ? (
                  <p className="story-pending">
                    Waiting for your review.{" "}
                    <Link to={`/runs/${encodeURIComponent(g.run_id)}`}>Answer it on the run page</Link>
                  </p>
                ) : null}
                <div style={{ display: "grid", gap: 16 }}>
                  <StoryBody
                    user_story={latest.user_story}
                    acceptance_criteria={latest.acceptance_criteria ?? []}
                    out_of_scope={latest.out_of_scope}
                  />
                  <CommentBlock text={latest.comment} />
                </div>
                {older.length > 0 ? (
                  <details className="earlier">
                    <summary>
                      <Chevron /> {older.length} earlier {older.length === 1 ? "version" : "versions"}
                    </summary>
                    <div className="older reveal">
                      {older.map((v) => (
                        <div key={v.version}>
                          <VersionHead v={asVersion(v)} />
                          <div style={{ display: "grid", gap: 12 }}>
                            <StoryBody
                              user_story={v.user_story}
                              acceptance_criteria={v.acceptance_criteria ?? []}
                              out_of_scope={v.out_of_scope}
                            />
                            <CommentBlock text={v.comment} />
                          </div>
                        </div>
                      ))}
                    </div>
                  </details>
                ) : null}
              </section>
            );
          })}
        </div>
      )}
    </>
  );
}
