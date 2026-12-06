import { describe, expect, it } from "vitest";
import { coverage, mayEdit, PLAN_STATUS, planTone } from "../pages/Curriculum";

describe("curriculum delivery", () => {
  it("says how far a subject has got through its scheme", () => {
    expect(coverage({ in_curriculum: false, topics: 0, due: 0, taught: 0 })).toBe("Not in the curriculum");
    expect(coverage({ in_curriculum: true, topics: 0, due: 0, taught: 0 })).toBe("No scheme of work");
    expect(coverage({ in_curriculum: true, topics: 4, due: 0, taught: 1 })).toBe("1 taught; nothing due yet");
    expect(coverage({ in_curriculum: true, topics: 4, due: 3, taught: 2 })).toBe("2 of 3 due topics taught");
    expect(coverage({ in_curriculum: true, topics: 4, due: 2, taught: 3 })).toBe("2 of 2 due topics taught");
  });

  it("lets teachers edit only plans that are not with the head or approved", () => {
    expect(mayEdit(null)).toBe(true);
    expect(mayEdit("draft")).toBe(true);
    expect(mayEdit("returned")).toBe(true);
    expect(mayEdit("submitted")).toBe(false);
    expect(mayEdit("approved")).toBe(false);
  });

  it("names and colours plan states", () => {
    expect(PLAN_STATUS.submitted).toBe("Waiting for the head");
    expect(planTone("approved")).toBe("tone-good");
    expect(planTone("returned")).toBe("tone-bad");
    expect(planTone("submitted")).toBe("tone-info");
    expect(planTone(null)).toBe("tone-warn");
  });
});
