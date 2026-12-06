import { describe, expect, it } from "vitest";
import { summary } from "../pages/LearnerRecord";

describe("Learner 360 section summaries", () => {
  it("lists schools and classes", () => {
    const lines = summary("enrolments", [
      { institution_name: "Aba Secondary", year_name: "SSS 1", class_name: "Science", status: "active", valid_from: "2026-09-14", valid_to: null },
      { institution_name: "Aba Primary", year_name: "Primary 6", class_name: null, status: "completed", valid_from: "2020-09-10", valid_to: "2026-07-20" },
    ]);
    expect(lines[0]).toBe("Aba Secondary · SSS 1 Science · active from 14 Sept 2026");
    expect(lines[1]).toContain("Primary 6 · completed from 10 Sept 2020 to 20 Jul 2026");
  });

  it("puts this term in a few lines", () => {
    const lines = summary("learning", {
      term: "First term",
      class_name: "SSS 1 Science",
      attendance: { opened: 40, present: 38, absent: 2, rate: 0.95 },
      subjects: [{}, {}],
      report_cards: [{}],
      external_exams: [{ body_code: "WAEC", exam_name: "WASSCE", year: 2026, result_status: "released" }],
    });
    expect(lines).toEqual([
      "First term · SSS 1 Science",
      "Attendance: present 38 of 40 (95%), absent 2",
      "2 subjects",
      "1 report card",
      "WAEC WASSCE 2026: released",
    ]);
    expect(summary("learning", { attendance: { opened: 0, present: 0, absent: 0, rate: null } })).toContain("Attendance: present 0 of 0, absent 0");
    expect(summary("learning", null)).toEqual(["0 subjects", "0 report cards"]);
  });

  it("summarises the other sections", () => {
    expect(summary("transcripts", [{ reference: "TR-1", purpose: "transfer", issued_on: "2026-11-02" }])).toEqual(["TR-1 · transfer · issued 2 Nov 2026"]);
    expect(
      summary("entrance", [
        { exam: "State placement 2027", number: "PLC2700001", placed_at: "Aba Secondary" },
        { exam: "School test", number: "SCH2700002", published: true, outcome: "not_qualified" },
        { exam: "NCEE", number: "NCE2700003", published: false },
      ]),
    ).toEqual(["State placement 2027 · PLC2700001 · placed at Aba Secondary", "School test · SCH2700002 · not qualified", "NCEE · NCE2700003 · results not out"]);
    expect(
      summary("certificates", [
        { award: "Primary School Leaving Certificate", certificate_no: "NG-AB-MOE-2026-000017", issued_on: "2026-12-04", status: "valid" },
        { award: "Reading champion", certificate_no: "NG-AB-MOE-2026-000025", issued_on: "2026-12-05", status: "revoked" },
      ]),
    ).toEqual(["Primary School Leaving Certificate · NG-AB-MOE-2026-000017 · issued 4 Dec 2026", "Reading champion · NG-AB-MOE-2026-000025 · issued 5 Dec 2026 · revoked"]);
    expect(summary("transfers", [{ compiled_at: "2026-10-01T09:00:00", intact: false }])).toEqual(["Record sealed 1 Oct 2026 · does not match its seal"]);
    expect(summary("lessons", { term: "First term", items: [{}, {}, {}] })).toEqual(["3 lessons published in First term"]);
    const totals = { positive: 5, negative: 1, positive_30_days: 2, negative_30_days: 0 };
    expect(summary("behaviour", { totals, sanctions: [] })).toEqual(["5 positive and 1 negative points (last 30 days: +2, −0)", "0 sanctions"]);
    expect(summary("behaviour", [{ totals, sanctions: [{}] }])[1]).toBe("1 sanction");
    expect(summary("send", [{ stage: "send_support", plan: {}, adjustments: [{}] }])).toEqual(["send support · a support plan · 1 adjustment"]);
    expect(summary("fees", { invoiced_minor: 12500000, paid_minor: 10000000, balance_minor: 2500000 })[0]).toMatch(/^Invoiced ₦125,000 · paid ₦100,000 · balance ₦25,000$/);
    expect(summary("activity", Array.from({ length: 10 }, (_, i) => ({ on: "2026-11-20", text: `Item ${i}` })))).toHaveLength(8);
    expect(summary("safeguarding", null)).toEqual([]);
  });
});
