import { describe, expect, it } from "vitest";
import { gapCounts, of, pct, profileLines, STATUS, type LearningProfile } from "../pages/Compliance";
import { summary } from "../pages/LearnerRecord";

const MATHS: LearningProfile["subjects"][number] = {
      subject: "Mathematics",
      topics_due: 4,
      topics_taught: 2,
      untaught: ["Fractions"],
      missed: ["Fractions", "Whole numbers"],
      results: [],
      coursework_set: 2,
      coursework_missing: 2,
      coursework_average: null,
    };

const profile: LearningProfile = {
  learner_id: "l1",
  viewer: "parent",
  class_id: "c1",
  class_name: "Primary 4A",
  term_name: "First term",
  week_now: 10,
  weeks: 14,
  coverage: 0.5,
  attendance: { opened: 2, present: 1, late: 0, absent: 1, excused: 0, rate: 0.5 },
  subjects: [MATHS],
  flags: [
    { kind: "low_attendance", label: "low attendance", subject: null, reason: "attendance this term is 50%" },
    { kind: "learning_gap", label: "learning gap", subject: "Mathematics", reason: "missed 2 topics" },
  ],
  note: "Decision support",
};

describe("curriculum compliance", () => {
  it("counts gaps by severity, high first", () => {
    expect(gapCounts({ high: 2, medium: 0, low: 1 })).toBe("2 high · 1 low");
    expect(gapCounts({ high: 0, medium: 0, low: 0 })).toBe("No gaps");
  });

  it("shows shares and parts, and a dash when there is nothing to measure", () => {
    expect(pct(0.857)).toBe("86%");
    expect(pct(null)).toBe("—");
    expect(of(3, 4)).toBe("3 of 4");
    expect(of(0, 0)).toBe("—");
    expect(STATUS.off_track).toBe("Off track");
  });

  it("sums up the learning profile for Learner 360", () => {
    expect(profileLines(profile)).toEqual([
      "First term · Primary 4A: 50% of the topics due taught",
      "2 topics taught while away",
      "Attendance 50%",
      "To look at: low attendance; learning gap (Mathematics)",
    ]);
    expect(summary("learning_profile", profile)).toEqual(profileLines(profile));
    const quiet = { ...profile, term_name: null, attendance: null, subjects: [], flags: [] };
    expect(profileLines(quiet)).toEqual(["Nothing flagged"]);
    expect(profileLines(null)).toEqual([]);
    const one = { ...profile, subjects: [{ ...MATHS, missed: ["Fractions"] }], class_name: null };
    expect(profileLines(one).slice(0, 2)).toEqual(["First term: 50% of the topics due taught", "1 topic taught while away"]);
  });
});
