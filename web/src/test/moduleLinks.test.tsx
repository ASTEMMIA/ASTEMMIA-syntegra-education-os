import { describe, expect, it } from "vitest";
import { clock } from "../pages/Learning";
import { paperMarkLines } from "../pages/Results";

describe("the online test clock", () => {
  it("shows minutes and seconds, hours when there are any, and never less than nothing", () => {
    expect(clock(1800)).toBe("30:00");
    expect(clock(65.9)).toBe("1:05");
    expect(clock(3725)).toBe("1:02:05");
    expect(clock(-4)).toBe("0:00");
  });
});

describe("a paper's marks", () => {
  it("sends marks and absences, and leaves blanks for the register to fill", () => {
    expect(
      paperMarkLines({
        a: { score: "54", absent: false },
        b: { score: "", absent: false },
        c: { score: "12", absent: true },
        d: { score: "0", absent: false },
      }),
    ).toEqual([
      { learner_id: "a", score: "54", absent: false },
      { learner_id: "c", score: null, absent: true },
      { learner_id: "d", score: "0", absent: false },
    ]);
  });
});
