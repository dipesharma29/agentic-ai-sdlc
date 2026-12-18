import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import App from "../App";
import { installFetch } from "../mocks/fetch";
import { feedback, runDetail } from "../mocks/fixtures";
import { setLocale } from "../format";
import { parseDiff, wordDiff } from "../diff";
import { collapseModelCalls } from "../components/Timeline";
import { NEVER_A_LESSON } from "../pages/Feedback";

beforeAll(() => setLocale("en-GB"));
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <App />
    </MemoryRouter>,
  );
}

describe("pages render from fixtures", () => {
  it("Runs: table, Needs you marking and sidebar count", async () => {
    installFetch();
    renderAt("/runs");
    const link = await screen.findByRole("link", { name: /Add a contact page/ });
    const row = link.closest("tr")!;
    expect(row.className).toContain("human");
    expect(within(row).getByText("Needs you: story")).toBeTruthy();
    expect(screen.getByLabelText("2 waiting for you")).toBeTruthy();
    expect(screen.getByRole("link", { name: "PR #12" })).toBeTruthy();
    expect(await screen.findByText("up")).toBeTruthy();
  });

  it("Runs: designed empty state", async () => {
    installFetch({ "/api/runs": [] });
    renderAt("/runs");
    expect(await screen.findByText("No runs yet.")).toBeTruthy();
  });

  it("Runs: error state with retry", async () => {
    installFetch({ "/api/runs": () => [500, { detail: "trail unreadable" }] });
    renderAt("/runs");
    expect(await screen.findByText("Could not load runs")).toBeTruthy();
    expect(screen.getByText("trail unreadable")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Retry" })).toBeTruthy();
  });

  it("Run detail: stepper, gate panel and tabs", async () => {
    installFetch();
    renderAt(`/runs/${runDetail.id}`);
    expect(await screen.findByText("Story review: waiting for you")).toBeTruthy();
    const current = document.querySelector('[aria-current="step"]')!;
    expect(current.textContent).toContain("Story review (you)");
    expect(current.textContent).toContain("Waiting for you");
    const tabs = screen.getAllByRole("tab").map((t) => t.textContent);
    expect(tabs[0]).toContain("Timeline");
    expect(tabs).toHaveLength(5);
    expect(screen.getByText("2 model calls, 12,431 tokens")).toBeTruthy();
  });

  it("Run detail: 404 is a designed state", async () => {
    installFetch();
    renderAt("/runs/missing");
    expect(await screen.findByText("Run not found")).toBeTruthy();
  });

  it("Stories, Feedback and Usage render", async () => {
    installFetch();
    renderAt("/stories");
    expect((await screen.findAllByText("1 earlier version")).length).toBe(2);
    cleanup();
    installFetch();
    renderAt("/feedback");
    expect(await screen.findByText("Name the fields.")).toBeTruthy();
    cleanup();
    installFetch();
    renderAt("/usage");
    expect(await screen.findByText("Estimated cost")).toBeTruthy();
    expect(screen.getByText("$0.0526")).toBeTruthy();
  });
});

describe("Feedback page", () => {
  it("links a decision to its console run by session, never by run_id", async () => {
    installFetch();
    renderAt("/feedback");
    const link = (await screen.findByRole("link", { name: runDetail.task })) as HTMLAnchorElement;
    expect(link.getAttribute("href")).toBe(`/runs/${runDetail.id}`);
    expect(document.querySelector('a[href*="e-invocation"]')).toBeNull();
  });

  it("shows the id plain when no run is known", async () => {
    installFetch();
    renderAt("/feedback");
    const cell = (await screen.findByText("Old trail gone.")).closest("tr")!;
    expect(within(cell as HTMLElement).queryByRole("link")).toBeNull();
    expect(cell.querySelector('td[title="e-invocation-orphan"]')).toBeTruthy();
  });

  it("shows which decisions later runs read, and switches one off", async () => {
    let sent: unknown = null;
    const fetchFn = installFetch({
      "PATCH /api/feedback/1": (init?: RequestInit) => {
        sent = JSON.parse(String(init?.body));
        return { ...feedback[0], lesson: false, used_as_lesson: false };
      },
    });
    renderAt("/feedback");
    const row = (await screen.findByText("Name the fields.")).closest("tr") as HTMLElement;
    expect(within(row).getByText("Used")).toBeTruthy();
    const button = within(row).getByRole("button", { name: /Use as a lesson: Name the fields/ });
    expect(button.getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(button);
    await waitFor(() => expect(sent).toEqual({ lesson: false }));
    const patch = fetchFn.mock.calls.find((c) => (c[1] as RequestInit | undefined)?.method === "PATCH");
    expect(String(patch?.[0])).toBe("/api/feedback/1");
  });

  it("marks approvals as never a lesson, and a switched-off one as off", async () => {
    installFetch();
    renderAt("/feedback");
    const approved = (await screen.findByText("Good, keep the mailer.")).closest("tr") as HTMLElement;
    expect(within(approved).getByText("Never").getAttribute("title")).toBe(NEVER_A_LESSON);
    expect(within(approved).queryByRole("button")).toBeNull();
    const off = screen.getByText("Say it in plain words.").closest("tr") as HTMLElement;
    expect(within(off).getByText("Off")).toBeTruthy();
    expect(within(off).getByRole("button", { name: /Use as a lesson/ }).textContent).toBe("Turn on");
  });

  it("shows an error when the switch cannot be saved", async () => {
    installFetch({ "PATCH /api/feedback/1": () => [404, { detail: "No such decision" }] });
    renderAt("/feedback");
    const row = (await screen.findByText("Name the fields.")).closest("tr") as HTMLElement;
    fireEvent.click(within(row).getByRole("button", { name: /Use as a lesson/ }));
    expect(await within(row).findByRole("alert")).toBeTruthy();
    expect(within(row).getByRole("alert").textContent).toContain("No such decision");
  });
});

describe("helpers", () => {
  it("parses a unified diff by file", () => {
    const files = parseDiff(runDetail.changes!.diff);
    expect(files.map((f) => f.path)).toEqual(["contact.html", "index.html"]);
    expect(files[0].isNew).toBe(true);
    expect(files[0].added).toBe(3);
    expect(files[1]).toMatchObject({ added: 2, removed: 1 });
  });
  it("word diff marks additions and removals", () => {
    const d = wordDiff("a form exists", "a contact form exists");
    expect(d.filter((p) => p.kind === "add").map((p) => p.text.trim())).toEqual(["contact"]);
  });
  it("collapses consecutive model calls by agent", () => {
    const rows = collapseModelCalls(runDetail.timeline);
    expect(rows.filter((r) => r.kind === "model")).toHaveLength(1);
  });
});
