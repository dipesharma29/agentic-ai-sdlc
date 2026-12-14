import { beforeAll, describe, expect, it } from "vitest";
import {
  agentLabel,
  costLabel,
  formatAgo,
  formatClock,
  formatCost,
  formatDate,
  formatDay,
  formatDuration,
  formatTokens,
  liveDuration,
  prLabel,
  setLocale,
  shortId,
} from "../format";

beforeAll(() => setLocale("en-GB"));

describe("formatCost", () => {
  it("uses 4 decimals below $1", () => {
    expect(formatCost(0.0312)).toBe("$0.0312");
    expect(formatCost(0.00004)).toBe("$0.0000");
    expect(formatCost(0)).toBe("$0.0000");
  });
  it("uses 2 decimals from $1", () => {
    expect(formatCost(1.2449)).toBe("$1.24");
    expect(formatCost(1)).toBe("$1.00");
  });
  it("never shows more than 4 decimals", () => {
    expect(formatCost(0.123456)).toBe("$0.1235");
  });
  it("renders missing values as a dash", () => {
    expect(formatCost(null)).toBe("-");
    expect(formatCost(undefined)).toBe("-");
    expect(formatCost(Number.NaN)).toBe("-");
  });
  it("says n/a for an unpriced model that spent tokens", () => {
    expect(costLabel(0, 1200, false, "mystery")).toEqual({ text: "n/a", title: "No price for mystery" });
    expect(costLabel(0, 0, false, "mystery")).toEqual({ text: "$0.0000" });
    expect(costLabel(0.5, 1200, true)).toEqual({ text: "$0.5000" });
  });
});

describe("formatDuration", () => {
  it("covers each range", () => {
    expect(formatDuration(640)).toBe("640 ms");
    expect(formatDuration(0)).toBe("0 ms");
    expect(formatDuration(12_400)).toBe("12.4 s");
    expect(formatDuration(12_460)).toBe("12.4 s");
    expect(formatDuration(134_000)).toBe("2m 14s");
    expect(formatDuration(60_000)).toBe("1m 0s");
    expect(formatDuration(3_780_000)).toBe("1h 03m");
  });
  it("renders missing or negative values as a dash", () => {
    expect(formatDuration(null)).toBe("-");
    expect(formatDuration(-5)).toBe("-");
  });
  it("counts live from started_at while running", () => {
    const now = new Date("2026-12-11T10:00:00Z");
    expect(liveDuration("2026-12-11T09:58:00Z", 5, true, now)).toBe(120_000);
    expect(liveDuration("2026-12-11T09:58:00Z", 5, false, now)).toBe(5);
  });
});

describe("formatTokens", () => {
  it("groups, then compacts above 100k and 1M", () => {
    expect(formatTokens(12_431)).toBe("12,431");
    expect(formatTokens(100_000)).toBe("100,000");
    expect(formatTokens(128_400)).toBe("128.4k");
    expect(formatTokens(1_240_000)).toBe("1.24M");
    expect(formatTokens(null)).toBe("-");
  });
});

describe("dates", () => {
  const now = new Date(2026, 11, 11, 16, 0, 0);
  it("shows only the time for today", () => {
    expect(formatDate(new Date(2026, 11, 11, 14, 32), now)).toBe("14:32");
  });
  it("shows day, month and time this year", () => {
    expect(formatDate(new Date(2026, 11, 8, 14, 32), now)).toBe("8 Dec, 14:32");
  });
  it("shows day, month and year for older dates", () => {
    expect(formatDate(new Date(2025, 11, 8, 14, 32), now)).toBe("8 Dec 2025");
  });
  it("handles missing and invalid input", () => {
    expect(formatDate(null)).toBe("-");
    expect(formatDate("not a date")).toBe("-");
  });
  it("formats clock, day and relative time", () => {
    expect(formatClock(new Date(2026, 11, 11, 14, 32, 7))).toBe("14:32:07");
    expect(formatDay("2026-12-08")).toBe("8 Dec");
    expect(formatAgo(new Date(2026, 11, 11, 15, 57), now)).toBe("3m ago");
  });
});

describe("misc", () => {
  it("labels PRs, ids and agents", () => {
    expect(prLabel("https://github.com/a/b/pull/123")).toBe("PR #123");
    expect(prLabel("https://example.com/x")).toBe("PR");
    expect(shortId("c0ffee00-1111-4aaa")).toBe("c0ffee00");
    expect(agentLabel("code_review")).toBe("Code review");
    expect(agentLabel("coding_agent")).toBe("Coding");
    expect(agentLabel(null)).toBe("-");
  });
});
