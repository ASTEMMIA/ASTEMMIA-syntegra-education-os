import { describe, expect, it } from "vitest";
import { AREA, DOCUMENT, KIND, NEXT, OUTCOME, ROUTE, STATUS, familyText, topicText } from "../pages/Entrance";
import { clock, wordCount } from "../pages/Cbt";

describe("entrance examination words", () => {
  it("names every value the API accepts", () => {
    expect(Object.keys(KIND)).toEqual(["ncee", "state_placement", "school_entrance"]);
    expect(Object.keys(STATUS)).toEqual(["draft", "open", "sitting", "marking", "published", "placed"]);
    expect(Object.keys(AREA)).toEqual([
      "mathematics", "english", "basic_science", "social_studies", "quantitative", "verbal", "composition", "maths_workings",
    ]);
    expect(Object.keys(OUTCOME)).toEqual(["qualified", "below_cut_off", "absent"]);
    expect(Object.keys(ROUTE)).toEqual(["merit", "state", "catchment"]);
    expect(Object.keys(DOCUMENT)).toEqual(["birth_certificate", "age_declaration", "ca_records", "registration_slip"]);
  });

  it("offers the next step for each status until results are out", () => {
    expect(Object.fromEntries(Object.entries(NEXT).map(([k, v]) => [k, v.action]))).toEqual({
      draft: "open", open: "start", sitting: "end", marking: "publish",
    });
    expect(NEXT.published).toBeUndefined();
  });

  it("writes topics in plain words", () => {
    expect(topicText("word_problems")).toBe("Word problems");
    expect(topicText("fractions")).toBe("Fractions");
  });

  it("tells a family where things stand", () => {
    const base = { published: true, outcome: "qualified", placed_at: null, interview: false, status: "sat" };
    expect(familyText({ ...base, status: "absent" })).toBe("Did not sit the examination");
    expect(familyText({ ...base, published: false })).toBe("Results are not out yet");
    expect(familyText({ ...base, placed_at: "Government Secondary School" })).toBe("Offered a JSS 1 place at Government Secondary School");
    expect(familyText({ ...base, placed_at: "Unity College", interview: true })).toBe("Invited to an interview at Unity College");
    expect(familyText(base)).toBe("Qualified");
    expect(familyText({ ...base, outcome: "below_cut_off" })).toBe("Below the cut-off");
    expect(familyText({ ...base, outcome: null })).toBe("Results published");
  });
});

describe("the CBT kiosk", () => {
  it("shows the time left as a child reads a clock", () => {
    expect(clock(3600)).toBe("60:00");
    expect(clock(307)).toBe("5:07");
    expect(clock(0)).toBe("0:00");
    expect(clock(-4)).toBe("0:00");
  });

  it("counts the words in a composition", () => {
    expect(wordCount("")).toBe(0);
    expect(wordCount("   ")).toBe(0);
    expect(wordCount("My best day was\nat the market.")).toBe(7);
  });
});
