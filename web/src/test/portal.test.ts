import { describe, expect, it } from "vitest";
import { attendanceText, byWeek, family, type LessonNote } from "../pages/Portal";

const note = (week_no: number, subject: string): LessonNote => ({
  plan_id: `${subject}-${week_no}`,
  offering_id: "o",
  subject,
  topic: "Fractions",
  outcomes: null,
  term_no: 1,
  week_no,
  objectives: "Add fractions",
  resources: null,
  teacher: null,
  approved_at: null,
});

describe("portal helpers", () => {
  it("groups lessons by week in order", () => {
    const weeks = byWeek([note(4, "English"), note(2, "Mathematics"), note(4, "Basic Science")]);
    expect(weeks.map(([w]) => w)).toEqual([2, 4]);
    expect(weeks[1]![1].map((n) => n.subject)).toEqual(["English", "Basic Science"]);
    expect(byWeek([])).toEqual([]);
  });

  it("describes attendance in words", () => {
    expect(attendanceText(null)).toBe("No registers taken yet this term.");
    expect(attendanceText({ opened: 0, present: 0, late: 0, absent: 0, excused: 0, rate: null })).toBe("No registers taken yet this term.");
    expect(attendanceText({ opened: 10, present: 9, late: 1, absent: 1, excused: 0, rate: 0.9 })).toBe(
      "Present 9 of 10 times (90%); absent 1, late 1, excused 0.",
    );
    expect(attendanceText({ opened: 2, present: 1, late: 0, absent: 1, excused: 0, rate: null })).toBe(
      "Present 1 of 2 times; absent 1, late 0, excused 0.",
    );
  });

  it("tells family accounts from staff", () => {
    expect(family([])).toEqual({ familyOnly: false, parent: false, student: false });
    expect(family([{ role: "PAR" }])).toEqual({ familyOnly: true, parent: true, student: false });
    expect(family([{ role: "STU" }])).toEqual({ familyOnly: true, parent: false, student: true });
    expect(family([{ role: "STU" }, { role: "PAR" }])).toEqual({ familyOnly: true, parent: true, student: true });
    expect(family([{ role: "PAR" }, { role: "TCH" }])).toEqual({ familyOnly: false, parent: true, student: false });
  });
});
