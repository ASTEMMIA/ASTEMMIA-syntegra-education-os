import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import {
  RubricGrid,
  blankCriterion,
  blankDraft,
  fromRubric,
  maxPoints,
  move,
  rubricProblems,
  toBody,
  trim,
  usage,
  type Draft,
  type SchoolRubric,
} from "../pages/Rubrics";
import { postingDetail, postingSummary, rubricTotal, sheetChoices, splitChoice, type PostingLine } from "../pages/Learning";

const essay: SchoolRubric = {
  id: "r1",
  title: "Problem solving",
  description: "Maths",
  max_points: "20.00",
  criteria: [
    { id: "c1", title: "Method", levels: [{ label: "Full", points: "12.00", descriptor: "Every step" }, { label: "Some", points: "6.00" }, { label: "None", points: "0.00" }] },
    { id: "c2", title: "Accuracy", levels: [{ label: "Right", points: "8.00", descriptor: "" }, { label: "Wrong", points: "0.00", descriptor: "" }] },
  ],
  assignments: 1,
  graded: 0,
};

const draft = (over: Partial<Draft> = {}): Draft => ({ ...fromRubric(essay, false), ...over });

describe("the rubric builder", () => {
  it("adds up the best level of every criterion", () => {
    expect(maxPoints(draft().criteria)).toBe(20);
    expect(maxPoints([{ ...blankCriterion(), levels: [{ label: "a", points: "1.25", descriptor: "" }, { label: "b", points: "2.5", descriptor: "" }] }])).toBe(2.5);
    expect(maxPoints([{ ...blankCriterion(), levels: [{ label: "a", points: "", descriptor: "" }, { label: "b", points: "2", descriptor: "" }] }])).toBeNull();
    expect(maxPoints([{ ...blankCriterion(), levels: [] }])).toBeNull();
  });

  it("changes a rubric keeping its criteria, and copies one as all new", () => {
    const keep = fromRubric(essay, false);
    expect(keep.title).toBe("Problem solving");
    expect(keep.criteria.map((c) => c.id)).toEqual(["c1", "c2"]);
    expect(keep.criteria[0]?.levels[0]).toEqual({ label: "Full", points: "12", descriptor: "Every step" });
    expect(keep.criteria[0]?.levels[1]?.descriptor).toBe("");
    const copy = fromRubric({ ...essay, description: null }, true);
    expect(copy.title).toBe("Problem solving (copy)");
    expect(copy.description).toBe("");
    expect(copy.criteria.every((c) => c.id === null)).toBe(true);
    expect(new Set([...keep.criteria, ...copy.criteria].map((c) => c.key)).size).toBe(4);
  });

  it("says what stops a rubric being saved, as the API's rules do", () => {
    expect(rubricProblems(draft())).toEqual([]);
    expect(rubricProblems(blankDraft())).toEqual(["Give the rubric a title of at least 3 characters.", "Criterion 1 needs a title."]);
    const bad = draft({
      title: "ab",
      criteria: [
        { ...blankCriterion(), title: " ", levels: [{ label: "", points: "-1", descriptor: "" }] },
        { ...blankCriterion(), title: "Neat", levels: [{ label: "x", points: "1.234", descriptor: "" }, { label: "y", points: "1001", descriptor: "" }] },
      ],
    });
    expect(rubricProblems(bad)).toEqual([
      "Give the rubric a title of at least 3 characters.",
      "Criterion 1 needs a title.",
      "Criterion 1 needs between 2 and 6 levels.",
      "Criterion 1, level 1 needs a label.",
      "Criterion 1, level 1: points are a number from 0 to 1000, to two decimal places.",
      "Criterion 2, level 1: points are a number from 0 to 1000, to two decimal places.",
      "Criterion 2, level 2: points are a number from 0 to 1000, to two decimal places.",
    ]);
    expect(rubricProblems(draft({ criteria: [] }))).toEqual(["A rubric has between 1 and 10 criteria."]);
    const zero = { ...blankCriterion(), title: "A", levels: [{ label: "x", points: "0", descriptor: "" }, { label: "y", points: "0", descriptor: "" }] };
    expect(rubricProblems(draft({ criteria: [zero] }))).toEqual(["The best levels must add up to more than 0."]);
  });

  it("keeps the highest total while assignments are marked out of it", () => {
    const d = draft();
    expect(rubricProblems(d, "20.00")).toEqual([]);
    d.criteria[1]!.levels[0]!.points = "10";
    expect(rubricProblems(d, "20.00")).toEqual([
      "Assignments are marked out of 20 with this rubric: keep its highest total at 20, or make a copy.",
    ]);
  });

  it("moves criteria up and down, and not past either end", () => {
    expect(move(["a", "b", "c"], 0, 1)).toEqual(["b", "a", "c"]);
    expect(move(["a", "b", "c"], 2, -1)).toEqual(["a", "c", "b"]);
    const same = ["a", "b"];
    expect(move(same, 0, -1)).toBe(same);
    expect(move(same, 1, 1)).toBe(same);
    expect(move(same, 5, -1)).toBe(same);
  });

  it("sends the API trimmed text and the criteria it keeps", () => {
    const d = draft({ title: " Essays ", description: "  " });
    d.criteria.push({ ...blankCriterion(), title: " Layout " });
    const body = toBody(d);
    expect(body.title).toBe("Essays");
    expect(body.description).toBeNull();
    expect(body.criteria.map((c) => ("id" in c ? c.id : null))).toEqual(["c1", "c2", null]);
    expect(body.criteria[2]).toEqual({ title: "Layout", levels: [{ label: "Good", points: "2", descriptor: "" }, { label: "Not yet", points: "0", descriptor: "" }] });
  });

  it("describes how much a rubric is used", () => {
    expect(usage({ assignments: 0, graded: 0 })).toBe("Not used yet");
    expect(usage({ assignments: 1, graded: 0 })).toBe("1 assignment");
    expect(usage({ assignments: 2, graded: 5 })).toBe("2 assignments · 5 graded with it");
    expect(trim("12.50")).toBe("12.5");
    expect(trim("12")).toBe("12");
  });

  it("previews the marking grid with a caption, row headers and the total", () => {
    render(<RubricGrid title="Problem solving" criteria={[...essay.criteria, { title: "", levels: [{ label: "", points: "" }] }]} />);
    const table = screen.getByRole("table", { name: "The rubric Problem solving" });
    expect(within(table).getByRole("rowheader", { name: "Method" })).toBeTruthy();
    expect(within(table).getByText("Full (12)")).toBeTruthy();
    expect(within(table).getByText("Every step")).toBeTruthy();
    expect(within(table).getByRole("rowheader", { name: "Criterion 3" })).toBeTruthy();
    expect(within(table).getByText("— (0)")).toBeTruthy();
    expect(within(table).getByRole("rowheader", { name: "Out of" }).nextElementSibling?.textContent).toBe("—"); // a level has no points yet
  });

  it("totals the preview once every level has points", () => {
    render(<RubricGrid title="Problem solving" caption="Preview" criteria={essay.criteria} />);
    const table = screen.getByRole("table", { name: "Preview" });
    expect(within(table).getByRole("rowheader", { name: "Out of" }).nextElementSibling?.textContent).toBe("20");
  });
});

describe("grading and posting to the result sheet", () => {
  it("totals the levels chosen", () => {
    expect(rubricTotal(essay, [1, 0])).toBe("14.00");
    expect(rubricTotal(essay, [])).toBe("20.00"); // the best level until one is chosen
  });

  it("offers each term's parts and splits the choice back", () => {
    const terms = [{ id: "t1", name: "First term", parts: [{ code: "CA1", name: "First test", max_score: 20 }] }];
    expect(sheetChoices(terms)).toEqual([{ value: "t1|CA1", label: "First term: First test (CA1, out of 20)" }]);
    expect(sheetChoices(undefined)).toEqual([]);
    expect(splitChoice("t1|CA1")).toEqual({ term_id: "t1", component: "CA1" });
    expect(splitChoice("")).toEqual({ term_id: null, component: null });
  });

  it("explains each learner's outcome and sums them up", () => {
    const line = (o: Partial<PostingLine>): PostingLine => ({
      learner_id: "l",
      name: "Kene Obi",
      score: "17.00",
      grade_status: "released",
      to_post: "17.00",
      on_sheet: null,
      outcome: "ready",
      reason: null,
      ...o,
    });
    expect(postingDetail(line({}))).toBe("");
    expect(postingDetail(line({ on_sheet: "14.00" }))).toBe("replaces 14");
    expect(postingDetail(line({ on_sheet: "17.00" }))).toBe("");
    expect(postingDetail(line({ outcome: "skipped", reason: "not graded" }))).toBe("not graded");
    expect(postingDetail(line({ outcome: "skipped" }))).toBe("");
    expect(postingDetail(line({ outcome: "posted", on_sheet: "17.00" }))).toBe("");
    expect(postingSummary([line({ outcome: "posted" }), line({ outcome: "skipped" }), line({ outcome: "posted" })])).toBe("2 posted · 1 skipped");
    expect(postingSummary([line({})])).toBe("1 ready");
    expect(postingSummary([])).toBe("No learners");
  });
});
