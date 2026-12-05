import { describe, expect, it } from "vitest";
import { dates, mayWithdraw, PERIODS, registrationHint } from "../pages/Absence";
import { initialMark } from "../pages/Attendance";

describe("lesson registers", () => {
  it("offers twelve periods", () => {
    expect(PERIODS).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]);
  });

  it("says how the learner was marked at registration", () => {
    expect(registrationHint("present")).toBe("at registration");
    expect(registrationHint("late")).toBe("at registration");
    expect(registrationHint("absent")).toBe("absent at registration");
    expect(registrationHint(null)).toBeNull();
  });

  it("starts from the recorded mark, else excused for an approved request, else present", () => {
    expect(initialMark({ status: "late", reason: null, request: "Illness (approved)" })).toEqual({ status: "late", reason: "" });
    expect(initialMark({ status: null, reason: null, request: "Illness (approved)" })).toEqual({ status: "excused", reason: "Illness" });
    expect(initialMark({ status: null, reason: null, request: "Illness (requested)" })).toEqual({ status: "present", reason: "" });
    expect(initialMark({ status: null, reason: null })).toEqual({ status: "present", reason: "" });
  });
});

describe("absence requests", () => {
  it("shows one day or a range", () => {
    expect(dates({ from_date: "2026-11-23", to_date: "2026-11-23" })).not.toContain(" to ");
    expect(dates({ from_date: "2026-11-23", to_date: "2026-11-24" })).toContain(" to ");
  });

  it("may be withdrawn while waiting, or approved and not started", () => {
    const today = "2026-11-20";
    expect(mayWithdraw({ status: "requested", from_date: "2026-11-19" }, today)).toBe(true);
    expect(mayWithdraw({ status: "approved", from_date: "2026-11-23" }, today)).toBe(true);
    expect(mayWithdraw({ status: "approved", from_date: "2026-11-20" }, today)).toBe(false);
    expect(mayWithdraw({ status: "declined", from_date: "2026-11-23" }, today)).toBe(false);
  });
});
