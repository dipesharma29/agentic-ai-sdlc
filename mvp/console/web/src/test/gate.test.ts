import { describe, expect, it } from "vitest";
import { buildGateAnswer, gateActions, needsConfirm, SEND_BACK_MESSAGE, EDIT_EMPTY_MESSAGE } from "../gate";

describe("gate validation", () => {
  it("send back needs a comment", () => {
    expect(buildGateAnswer("story", "send_back", { comment: "   " })).toEqual({
      ok: false,
      field: "comment",
      message: SEND_BACK_MESSAGE,
    });
    expect(buildGateAnswer("pr", "send_back", {})).toMatchObject({ ok: false, field: "comment" });
    expect(buildGateAnswer("pr", "send_back", { comment: " fix the nav ", callId: "c1" })).toEqual({
      ok: true,
      answer: { action: "send_back", comment: "fix the nav", call_id: "c1" },
    });
  });
  it("edit needs text and is only offered at the story gate", () => {
    expect(buildGateAnswer("story", "edit", { editedStory: "" })).toEqual({
      ok: false,
      field: "edited_story",
      message: EDIT_EMPTY_MESSAGE,
    });
    expect(buildGateAnswer("story", "edit", { editedStory: "New story" })).toEqual({
      ok: true,
      answer: { action: "edit", edited_story: "New story" },
    });
    expect(buildGateAnswer("pr", "edit", { editedStory: "x" })).toMatchObject({ ok: false, field: "action" });
    expect(gateActions("story")).toEqual(["approve", "edit", "send_back", "reject"]);
    expect(gateActions("pr")).toEqual(["approve", "send_back", "reject"]);
  });
  it("reject asks to confirm and never sends a comment", () => {
    expect(needsConfirm("reject")).toBe(true);
    expect(needsConfirm("approve")).toBe(false);
    expect(needsConfirm("send_back")).toBe(false);
    expect(buildGateAnswer("story", "reject", { comment: "should not be sent" })).toEqual({
      ok: true,
      answer: { action: "reject" },
    });
  });
  it("approve carries an optional comment", () => {
    expect(buildGateAnswer("story", "approve", {})).toEqual({ ok: true, answer: { action: "approve" } });
    expect(buildGateAnswer("pr", "approve", { comment: "nice" })).toEqual({
      ok: true,
      answer: { action: "approve", comment: "nice" },
    });
  });
});
