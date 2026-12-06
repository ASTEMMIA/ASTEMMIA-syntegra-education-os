import { describe, expect, it } from "vitest";
import { AREA, MEASURE, NEGATIVE, OUTCOME, POSITIVE, SANCTION, categoryName, measureText, sanctionText } from "../pages/Behaviour";

describe("behaviour words", () => {
  it("names categories by kind", () => {
    expect(categoryName({ kind: "positive", category: "community" })).toBe("Helping the school");
    expect(categoryName({ kind: "negative", category: "defiance" })).toBe("Refusing instructions");
    expect(categoryName({ kind: "negative", category: "other" })).toBe("Other");
    expect(categoryName({ kind: "positive", category: "mystery" })).toBe("mystery");
  });

  it("names every value the API accepts", () => {
    expect(Object.keys(POSITIVE)).toEqual(["effort", "achievement", "kindness", "leadership", "community", "other"]);
    expect(Object.keys(NEGATIVE)).toEqual(["lateness", "disruption", "homework", "uniform", "unkindness", "damage", "defiance", "other"]);
    expect(Object.keys(SANCTION)).toEqual(["warning", "detention", "internal_exclusion", "suspension"]);
    expect(Object.keys(AREA)).toEqual(["attendance", "behaviour", "wellbeing", "learning", "other"]);
    expect(Object.keys(MEASURE)).toEqual(["attendance_rate", "negative_points", "wellbeing_mood", "none"]);
    expect(Object.keys(OUTCOME)).toEqual(["met", "partly_met", "not_met", "stopped"]);
  });

  it("shows a measure as people read it", () => {
    expect(measureText("attendance_rate", 0.9567)).toBe("95.7%");
    expect(measureText("wellbeing_mood", 2.333)).toBe("2.3");
    expect(measureText("negative_points", 5)).toBe("5");
    expect(measureText("negative_points", null)).toBe("—");
    expect(measureText("none", 3)).toBe("—");
  });

  it("says what a sanction is", () => {
    expect(sanctionText({ kind: "detention", minutes: 30, days: null, on_date: "2026-11-23" })).toMatch(/^30-minute detention on /);
    expect(sanctionText({ kind: "suspension", minutes: null, days: 1, on_date: "2026-11-23" })).toMatch(/^Suspension of 1 school day from /);
    expect(sanctionText({ kind: "suspension", minutes: null, days: 3, on_date: "2026-11-23" })).toMatch(/3 school days/);
    expect(sanctionText({ kind: "warning", minutes: null, days: null, on_date: "2026-11-23" })).toMatch(/^Warning on /);
  });
});
