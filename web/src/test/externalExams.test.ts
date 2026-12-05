import { describe, expect, it } from "vitest";
import { examLabel, resultText, subjectHint, subjectsFromText } from "../pages/ExternalExams";

describe("external examinations", () => {
  it("labels an examination by how candidates are entered", () => {
    expect(examLabel({ body_code: "WAEC", exam_name: "WASSCE for School Candidates", entry: "centre", centre_number: "4123456" })).toBe(
      "WAEC · WASSCE for School Candidates (centre 4123456)",
    );
    expect(examLabel({ body_code: "JAMB", exam_name: "UTME", entry: "individual", centre_number: null })).toBe(
      "JAMB · UTME (candidates register themselves)",
    );
  });

  it("shows a result only once it is released", () => {
    const x = { code: "ENGL", name: "English Language", grade: "B3", score: null, standing: "credit" };
    expect(resultText(x, "released")).toBe("B3");
    expect(resultText(x, "pending")).toBe("awaited");
    expect(resultText(x, "withheld")).toBe("withheld");
    expect(resultText({ ...x, grade: null, score: "72.00" }, "released")).toBe("72");
    expect(resultText({ ...x, score: "7.50" }, "released")).toBe("B3 (7.5)");
    expect(resultText({ ...x, grade: null }, "released")).toBe("–");
  });

  it("reads subject names typed in a box", () => {
    expect(subjectsFromText("Mathematics, Biology\n  english   language ;Biology\n\n")).toEqual(["Mathematics", "Biology", "english language"]);
  });

  it("says how many subjects to choose", () => {
    expect(subjectHint(2, 7, 9)).toBe("Choose at least 7 (2 chosen).");
    expect(subjectHint(10, 7, 9)).toBe("At most 9 (10 chosen).");
    expect(subjectHint(8, 7, 9)).toBe("8 chosen.");
  });
});
