import { describe, expect, it } from "vitest";
import { outcomeText, rulesText } from "../pages/Certificates";

describe("certificates", () => {
  it("states the award rules", () => {
    expect(
      rulesText({ min_average: 40, pass_mark: 40, min_subjects: 5, required_subjects: ["ENG", "MTH"], min_attendance: 75, all_terms: true, no_conduct_hold: true }),
    ).toEqual([
      "Average of at least 40% across the session",
      "At least 5 subjects passed at 40% or more",
      "Must pass ENG, MTH",
      "Attendance of at least 75%",
      "A published report card for every term",
      "No suspension or exclusion still to be served",
    ]);
    expect(rulesText({ min_average: 50, pass_mark: 45, min_subjects: 6, required_subjects: [], min_attendance: 80, all_terms: false, no_conduct_hold: false })).toHaveLength(3);
    expect(rulesText({})).toEqual(["Awarded on nomination by the school"]);
  });

  it("tells a verifier what the check found, and nothing more", () => {
    const found = { award: "Primary School Leaving Certificate", initials: "A. O.", issued_on: "2026-12-04", issuer: "Abia State MoE" };
    expect(outcomeText({ outcome: "valid", ...found })).toEqual({
      tone: "good",
      text: "Valid. Primary School Leaving Certificate, awarded to A. O. on 4 Dec 2026 by Abia State MoE.",
    });
    expect(outcomeText({ outcome: "revoked", ...found }).tone).toBe("bad");
    expect(outcomeText({ outcome: "superseded", ...found }).text).toMatch(/^Replaced by a newer certificate/);
    expect(outcomeText({ outcome: "invalid", award: null, initials: null, issued_on: null, issuer: null }).text).toMatch(/^Not genuine/);
    expect(outcomeText({ outcome: "not_found", award: null, initials: null, issued_on: null, issuer: null }).text).toMatch(/^No certificate has that number/);
  });
});
