import { createContext, useContext } from "react";
import { NavLink, Route, Routes, useLocation } from "react-router-dom";
import { api, type Health, type RunSummary } from "./api";
import { useResource, type Resource } from "./hooks";
import { needsHuman } from "./status";
import { ToastProvider } from "./components/ui";
import DashboardPage from "./pages/Dashboard";
import RunsPage from "./pages/Runs";
import RunDetailPage from "./pages/RunDetail";
import StoriesPage from "./pages/Stories";
import FeedbackPage from "./pages/Feedback";
import UsagePage from "./pages/Usage";
import NotFound from "./pages/NotFound";

interface Shared {
  runs: Resource<RunSummary[]>;
  health: Resource<Health>;
}

const SharedCtx = createContext<Shared | null>(null);

export function useShared(): Shared {
  const v = useContext(SharedCtx);
  if (!v) throw new Error("useShared outside App");
  return v;
}

export { SharedCtx };

export default function App() {
  // The run list drives the sidebar "Needs you" count and the Runs page: always live.
  const runs = useResource(() => api.runs(), [], true);
  const health = useResource(() => api.health(), [], true, 10_000);
  return (
    <SharedCtx.Provider value={{ runs, health }}>
      <ToastProvider>
        <Shell>
          <Routes>
            <Route path="/" element={<DashboardPage />} />
            <Route path="/runs" element={<RunsPage />} />
            <Route path="/runs/:id" element={<RunDetailPage />} />
            <Route path="/stories" element={<StoriesPage />} />
            <Route path="/feedback" element={<FeedbackPage />} />
            <Route path="/usage" element={<UsagePage />} />
            <Route path="*" element={<NotFound />} />
          </Routes>
        </Shell>
      </ToastProvider>
    </SharedCtx.Provider>
  );
}

function Shell({ children }: { children: React.ReactNode }) {
  const { runs, health } = useShared();
  const waiting = (runs.data ?? []).filter((r) => needsHuman(r.status)).length;
  const h = health.data;
  const repo = h?.github_repo || h?.target_repo || null;
  const { pathname } = useLocation();
  const dashboard = pathname === "/";
  const statusTitle = h ? `ADK ${h.adk}${repo ? `, ${repo}` : ""}` : undefined;
  return (
    <div className="shell">
      <a className="skip-link" href="#main">
        Skip to content
      </a>
      <aside className="sidebar" aria-label="Main">
        <div className="product" title={statusTitle}>
          AI DLC
        </div>
        <nav aria-label="Pages">
          <ul className="nav">
            <li>
              <NavLink to="/" end>
                Dashboard
              </NavLink>
            </li>
            <li>
              <NavLink to="/runs">
                <span>Runs</span>
                {waiting > 0 ? (
                  <span className="count-human" aria-label={`${waiting} waiting for you`}>
                    {waiting}
                  </span>
                ) : null}
              </NavLink>
            </li>
            <li>
              <NavLink to="/stories">Stories</NavLink>
            </li>
            <li>
              <NavLink to="/feedback">Feedback</NavLink>
            </li>
            <li>
              <NavLink to="/usage">Usage</NavLink>
            </li>
          </ul>
        </nav>
        <div className="status-line" aria-live="polite">
          <span>
            <span className="k">ADK </span>
            {h ? (
              <span className={h.adk === "up" ? "up" : "down"}>{h.adk}</span>
            ) : health.error ? (
              <span className="down">unknown</span>
            ) : (
              <span className="k">checking…</span>
            )}
          </span>
          <span className="repo" translate="no" title={repo ?? undefined}>
            {repo ?? "No target repo"}
          </span>
        </div>
      </aside>
      <main id="main" className={dashboard ? "content content-dash" : "content"} tabIndex={-1}>
        {children}
      </main>
    </div>
  );
}
