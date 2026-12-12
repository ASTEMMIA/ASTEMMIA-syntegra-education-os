import { describe, expect, it } from "vitest";
import { hasHit, naira, pageSpan, rangeLabel, splitProblems, toKobo } from "../records";

describe("records helpers", () => {
  it("formats and reads naira", () => {
    expect(naira(42500)).toBe("₦425.00");
    expect(naira(5)).toBe("₦0.05");
    expect(naira(-150)).toBe("-₦1.50");
    expect(toKobo("25")).toBe(2500);
    expect(toKobo("₦1,000.5")).toBe(100050);
    expect(toKobo("abc")).toBeNull();
    expect(toKobo("1.234")).toBeNull();
  });
  it("describes pages and ranges", () => {
    expect(pageSpan({ first: 3, last: 3 })).toBe("page 3");
    expect(pageSpan({ first: 3, last: 5 })).toBe("pages 3-5");
    expect(rangeLabel(20, 20, 57)).toBe("21-40 of 57");
    expect(rangeLabel(0, 0, 0)).toBe("0 of 0");
  });
  it("finds problems in a split before it is sent", () => {
    expect(splitProblems(5, [{ first: 1, last: 2, title: "Form" }, { first: 4, last: 5, title: "Minutes" }])).toEqual([]);
    expect(splitProblems(5, [{ first: 2, last: 1, title: "x" }])[0]).toMatch(/pages must run/);
    expect(splitProblems(5, [{ first: 1, last: 3, title: "Admission" }, { first: 3, last: 4, title: " " }])).toEqual([
      "Document 2: page 3 is already in another document.",
      "Document 2: give it a title.",
    ]);
    expect(splitProblems(3, [])).toEqual(["A scan must hold at least one document."]);
  });
  it("knows whether a passage matched", () => {
    expect(hasHit([{ text: "a", hit: false }, { text: "Eze", hit: true }])).toBe(true);
    expect(hasHit([])).toBe(false);
  });
});
