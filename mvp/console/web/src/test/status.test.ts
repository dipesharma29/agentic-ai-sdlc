import { describe, expect, it } from "vitest";
import { feedbackBadge, isActive, needsHuman, runBadge, verdictBadge } from "../status";

describe("run status badges", () => {
  it.each([
    ["running", "Running", "accent"],
    ["waiting_story", "Needs you: story", "warning"],
    ["waiting_pr", "Needs you: PR", "warning"],
    ["pr_opened", "PR opened", "success"],
    ["committed", "Committed", "success"],
    ["finished", "Finished", "neutral"],
    ["stopped", "Stopped", "stopped"],
    ["failed", "Failed", "danger"],
    ["expired", "Gate expired", "stopped"],
  ])("%s -> %s (%s)", (status, label, family) => {
    expect(runBadge(status)).toEqual({ label, family });
  });
  it("falls back to a neutral, humanised label", () => {
    expect(runBadge("something_new")).toEqual({ label: "Something new", family: "neutral" });
  });
  it("only gates need a human; amber is reserved for them", () => {
    expect(needsHuman("waiting_story")).toBe(true);
    expect(needsHuman("waiting_pr")).toBe(true);
    expect(needsHuman("running")).toBe(false);
    for (const s of ["running", "pr_opened", "committed", "finished", "stopped", "failed", "expired"]) {
      expect(runBadge(s).family).not.toBe("warning");
    }
  });
  it("active runs are running or waiting", () => {
    expect(isActive("running")).toBe(true);
    expect(isActive("waiting_pr")).toBe(true);
    expect(isActive("finished")).toBe(false);
    // An expired gate can no longer be answered: nothing for a human to do.
    expect(isActive("expired")).toBe(false);
    expect(needsHuman("expired")).toBe(false);
  });
});

describe("verdict badges", () => {
  it.each([
    ["approved", "Approved", "success"],
    ["approved_edited", "Approved, edited", "success"],
    ["sent_back", "Sent back", "warning"],
    ["rejected", "Rejected", "danger"],
    ["pending", "Pending", "neutral"],
  ])("%s -> %s", (v, label, family) => {
    expect(verdictBadge(v)).toEqual({ label, family });
  });
  it("maps feedback store decisions", () => {
    expect(feedbackBadge("changes_requested").label).toBe("Sent back");
    expect(feedbackBadge("approved").family).toBe("success");
    expect(feedbackBadge("rejected").family).toBe("danger");
  });
});
