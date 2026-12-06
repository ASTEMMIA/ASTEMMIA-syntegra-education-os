import { describe, expect, it } from "vitest";
import { CATEGORY, RISK, accessNote, riskTone } from "../pages/Safeguarding";

describe("safeguarding words", () => {
  it("says what someone may do with a case", () => {
    expect(accessNote({ access: "team" })).toBe("On the team");
    expect(accessNote({ access: "break_glass" })).toMatch(/4 hours/);
    expect(accessNote({ access: "exists" })).toMatch(/only by break-glass/);
  });

  it("shows high and critical risk as bad", () => {
    expect(riskTone("critical")).toBe("bad");
    expect(riskTone("high")).toBe("bad");
    expect(riskTone("medium")).toBe("warn");
    expect(riskTone("low")).toBe("muted");
    expect(riskTone(null)).toBe("muted");
  });

  it("names every kind of concern and risk the API accepts", () => {
    expect(Object.keys(CATEGORY)).toEqual(["physical", "emotional", "sexual", "neglect", "online", "bullying", "self_harm", "exploitation", "other"]);
    expect(Object.keys(RISK)).toEqual(["low", "medium", "high", "critical"]);
  });
});
