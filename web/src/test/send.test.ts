import { describe, expect, it } from "vitest";
import { ApiError } from "../api";
import { ACCESS_MODE, ADJUSTMENT, AGENCY, ARRANGEMENT, NEED, PLAN_KIND, PROGRESS, STAGE, arrangementText, needsReason, planStatusText } from "../pages/Send";
import { small, stageCount } from "../pages/Monitoring";

describe("SEND words", () => {
  it("names every value the API accepts", () => {
    expect(Object.keys(NEED)).toEqual([
      "learning", "specific_learning", "speech_language", "autism", "social_emotional",
      "hearing", "vision", "multi_sensory", "physical", "medical", "other",
    ]);
    expect(Object.keys(STAGE)).toEqual(["monitoring", "school_support", "statutory_plan"]);
    expect(Object.keys(PLAN_KIND)).toEqual(["iep", "isp", "statutory"]);
    expect(Object.keys(PROGRESS)).toEqual(["not_started", "progressing", "achieved"]);
    expect(Object.keys(ADJUSTMENT)).toEqual([
      "seating", "instructions", "materials", "time", "movement", "sensory",
      "communication", "assessment", "personal_care", "other",
    ]);
    expect(Object.keys(ARRANGEMENT)).toEqual([
      "extra_time", "reader", "scribe", "separate_room", "rest_breaks", "word_processor",
      "enlarged_papers", "braille", "sign_interpreter", "other",
    ]);
    expect(Object.keys(AGENCY)).toHaveLength(10);
    expect(AGENCY.doctor).toBe("Medical doctor");
    expect(Object.keys(ACCESS_MODE)).toEqual(["senco", "purpose", "approval", "handover", "parent", "state", "learner"]);
  });

  it("says an arrangement as the exam room reads it", () => {
    expect(arrangementText({ kind: "extra_time", extra_time_percent: 25 })).toBe("Extra time (25%)");
    expect(arrangementText({ kind: "extra_time", extra_time_percent: null })).toBe("Extra time");
    expect(arrangementText({ kind: "reader", extra_time_percent: null })).toBe("Reader");
    expect(arrangementText({ kind: "mystery", extra_time_percent: null })).toBe("mystery");
  });

  it("says where a plan is", () => {
    expect(planStatusText(null)).toBe("No plan yet");
    expect(planStatusText("submitted")).toBe("With the head");
    expect(planStatusText("returned")).toBe("Returned for changes");
    expect(planStatusText("odd")).toBe("odd");
  });

  it("asks the head or DSL for a reason only when the profile asks", () => {
    expect(needsReason(new ApiError(403, "Forbidden", "say why you need to read this profile"))).toBe(true);
    expect(needsReason(new ApiError(403, "Forbidden", "not allowed"))).toBe(false);
    expect(needsReason(new ApiError(404, "Not found", "say why"))).toBe(false);
    expect(needsReason(new Error("say why"))).toBe(false);
  });

  it("never shows a count from one to four", () => {
    expect(small(null)).toBe("Fewer than 5");
    expect(small(0)).toBe("0");
    expect(small(1234)).toBe("1,234");
    const x = { by_stage: { monitoring: 0, school_support: null, statutory_plan: 7 } };
    expect(stageCount(x, "school_support")).toBe("Fewer than 5");
    expect(stageCount(x, "monitoring")).toBe("0");
    expect(stageCount(x, "statutory_plan")).toBe("7");
    expect(stageCount(x, "elsewhere")).toBe("0");
  });
});

describe("SEND open items (ADR-044)", () => {
  it("names every statutory and application status", async () => {
    const { APPLICATION, STATUTORY } = await import("../pages/Send");
    expect(Object.keys(STATUTORY)).toEqual(["requested", "assessing", "declined", "issued", "withdrawn"]);
    expect(Object.keys(APPLICATION)).toEqual(["applied", "approved", "declined", "withdrawn"]);
  });
  it("says when the State's next step is due", async () => {
    const { dueText } = await import("../pages/SendStatutory");
    const r = { decide_by: "2027-01-04", issue_by: "2027-04-12", overdue: false };
    expect(dueText({ ...r, status: "requested" })).toMatch(/^Decide by .*2027$/);
    expect(dueText({ ...r, status: "assessing", overdue: true })).toMatch(/^Issue the plan by .*\(overdue\)$/);
    expect(dueText({ ...r, status: "issued" })).toBe("Statutory plan issued");
    expect(dueText({ ...r, status: "odd" })).toBe("odd");
  });
});
