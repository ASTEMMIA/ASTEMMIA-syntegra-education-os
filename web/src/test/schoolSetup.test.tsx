import { describe, expect, it } from "vitest";
import { LOCALES, PACKS, isLocale, termFor, translate } from "../i18n";
import { describe as describeList, matches, type RollLine } from "../pages/Lists";
import { parseChoices, showValue } from "../pages/SchoolSetup";

describe("interface languages", () => {
  it("has the five languages, and every pack translates the same strings", () => {
    expect(LOCALES.map((l) => l.code)).toEqual(["en", "ha", "yo", "ig", "fr"]);
    const keys = Object.keys(PACKS.fr).sort();
    for (const code of ["ha", "yo", "ig"] as const) expect(Object.keys(PACKS[code]).sort()).toEqual(keys);
    for (const code of ["ha", "yo", "ig", "fr"] as const) for (const v of Object.values(PACKS[code])) expect(v.trim()).not.toBe("");
  });

  it("translates, and falls back to English for unknown text or language", () => {
    expect(translate("fr", "Sign out")).toBe("Se déconnecter");
    expect(translate("ha", "Messages")).toBe("Saƙonni");
    expect(translate("yo", "A string nobody translated")).toBe("A string nobody translated");
    expect(translate("de", "Sign out")).toBe("Sign out");
    expect(translate(null, "Sign out")).toBe("Sign out");
    expect(isLocale("ig")).toBe(true);
    expect(isLocale("xx")).toBe(false);
  });

  it("uses the school's word first, then the platform's", () => {
    expect(termFor({ class: "Form" }, "en", "class")).toBe("Form");
    expect(termFor({}, "en", "head")).toBe("Head teacher");
    expect(termFor(undefined, "en", "unknown_term")).toBe("unknown_term");
  });
});

describe("school set-up helpers", () => {
  it("reads choices one per line or by commas, without blanks or repeats", () => {
    expect(parseChoices("Red\n blue ,,Blue\n\nGreen  house")).toEqual(["Red", "blue", "Green house"]);
  });

  it("shows values as people read them", () => {
    expect(showValue("yesno", "yes")).toBe("Yes");
    expect(showValue("yesno", "no")).toBe("No");
    expect(showValue("text", null)).toBe("—");
    expect(showValue("text", "")).toBe("—");
    expect(showValue("number", "12.5")).toBe("12.5");
    expect(showValue("date", "2026-09-14")).toMatch(/2026/);
  });
});

const r = (over: Partial<RollLine>): RollLine => ({
  learner_id: "l1",
  learner_number: "LRN-0001",
  surname: "Eze",
  first_name: "Chidi",
  sex: "M",
  date_of_birth: null,
  year_code: "P4",
  class_id: "c1",
  class_name: "Primary 4A",
  admission_number: "ADM/7",
  demo: false,
  ...over,
});

describe("saved lists", () => {
  it("describes a filter in words", () => {
    expect(describeList(null, {}, {})).toBe("Picked by hand");
    expect(describeList({}, {}, {})).toBe("Everyone");
    expect(
      describeList({ year_codes: ["P4", "P5"], class_ids: ["c1", "c9"], sex: "F", field_id: "f1", field_value: "Red" }, { c1: "Primary 4A" }, { f1: "House" }),
    ).toBe("Years P4, P5 · Classes Primary 4A, ? · Girls · House: Red");
    expect(describeList({ sex: "M", field_id: "zz", field_value: "yes" }, {}, {})).toBe("Boys · Field: yes");
  });

  it("finds learners by name, number, admission number or class", () => {
    for (const q of ["", "eze", "CHIDI", "0001", "adm/7", "4a"]) expect(matches(r({}), q)).toBe(true);
    expect(matches(r({ admission_number: null, class_name: null }), "adm")).toBe(false);
  });
});
