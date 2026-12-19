// Module links (ADR-067): an online test, a sat examination paper and the result sheet.
// Mrs Uju Eze writes a two-question online test for SSS 1 Science Mathematics that counts
// towards CA2 and sets it; Kene sits it on his phone against the clock and it is marked when he
// hands it in; Mrs Eze posts it to the result sheet. The head sets the term's Mathematics paper
// with its marks going to the examination part; Mrs Eze enters the paper's marks (Nneka absent)
// and they are on the result sheet. Runs after learning.e2e.mjs.
//   BASE=http://127.0.0.1:8077 SHOTS=/tmp/shots node web/e2e/module-links.e2e.mjs
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
import assert from "node:assert/strict";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const BASE = process.env.BASE ?? "http://127.0.0.1:8077";
const SHOTS = process.env.SHOTS ?? "/tmp/module-links-shots";
mkdirSync(SHOTS, { recursive: true });
const browser = await chromium.launch();
const errors = [];
let step = 0;
const TEST = "Indices: quick test";
// The seeded 2026/2027 terms; the paper is set on the latest school day before today, so it has been sat.
const TERMS = [["2026-09-14", "2026-12-18"], ["2027-01-11", "2027-04-09"], ["2027-04-26", "2027-07-23"]];
const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
function lastSchoolDay() {
  const d = new Date();
  for (let i = 0; i < 400; i++) {
    d.setDate(d.getDate() - 1);
    const s = iso(d);
    if (d.getDay() > 0 && d.getDay() < 6 && TERMS.some(([a, b]) => a <= s && s <= b)) return s;
  }
  return TERMS[0][0];
}
const DAY = lastSchoolDay();
const TERM = Math.max(0, TERMS.findIndex(([a, b]) => a <= DAY && DAY <= b));
const PHONE = { width: Number(process.env.PHONE_WIDTH ?? 390), height: 844 };

/** A datetime-local value `minutes` from now, in the browser's (and this machine's) time zone. */
function localIn(minutes) {
  const d = new Date(Date.now() + minutes * 60_000);
  d.setSeconds(0, 0);
  return new Date(d.getTime() - d.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
}

async function as(login, fn, viewport = { width: 1360, height: 900 }) {
  const ctx = await browser.newContext({ viewport });
  const p = await ctx.newPage();
  p.on("pageerror", (e) => errors.push(`${login}: ${e.message}`));
  p.on("console", (m) => m.type() === "error" && !/status of (401|403|404|409|422)/.test(m.text()) && errors.push(`${login}: ${m.text()}`));
  await p.goto(`${BASE}/app/`);
  await p.getByLabel("Organisation code").fill("NG-AB");
  await p.getByLabel("Login (development sign-in)").fill(login);
  await p.getByRole("button", { name: "Sign in", exact: true }).click();
  await p.getByRole("button", { name: "Sign out" }).waitFor();
  try {
    await fn(p);
  } catch (e) {
    await p.screenshot({ path: `${SHOTS}/FAILED-${login}.png`, fullPage: true }).catch(() => {});
    throw e;
  } finally {
    await ctx.close();
  }
}
async function shot(p, name) {
  step += 1;
  await p.screenshot({ path: `${SHOTS}/${String(step).padStart(2, "0")}-${name}.png`, fullPage: true });
}
/** The screen's content is no wider than the screen: wide tables scroll inside their own box. */
async function fits(p, what) {
  const [wide, width] = await p.evaluate(() => {
    const w = window.innerWidth;
    const out = [...document.querySelectorAll(".page *")]
      .filter((e) => {
        for (let a = e.parentElement; a && !a.classList.contains("page"); a = a.parentElement)
          if (["auto", "scroll", "hidden"].includes(getComputedStyle(a).overflowX)) return false;
        return e.getBoundingClientRect().right > w + 0.5;
      })
      .slice(0, 5)
      .map((e) => `${e.tagName.toLowerCase()}.${e.className} (${Math.round(e.getBoundingClientRect().right)}px)`);
    return [out, w];
  });
  assert.deepEqual(wide, [], `${what}: wider than the ${width}px screen`);
}
const courses = (p) => p.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Courses and lectures" }).click();
const pickTerm = (p) => p.getByLabel("Term", { exact: true }).selectOption({ index: TERM });

// 1. Mrs Eze writes a two-question online test that counts towards CA2, and sets it.
let testUrl = "";
await as("uju@secondary.example", async (p) => {
  await courses(p);
  await p.getByRole("region", { name: "My courses" }).getByRole("link", { name: /Mathematics/ }).first().click();
  await p.waitForURL(/\/courses\/[0-9a-f-]{36}$/);
  await p.getByRole("button", { name: "Draft an assignment" }).click();
  const hw = p.getByRole("form", { name: "Draft an assignment" });
  await hw.getByLabel("Assignment title").fill(TEST);
  await hw.getByLabel("Due").fill(localIn(3 * 24 * 60));
  await hw.getByLabel("Online test").selectOption({ label: "Yes, 20 minutes to sit it" });
  assert.equal(await hw.getByLabel("Marked by").count(), 0, "an online test is marked from its answers");
  await hw.getByLabel("Out of").fill("2");
  const ca2 = await hw.getByLabel("Counts towards").locator("option", { hasText: "(CA2," }).first().getAttribute("value");
  await hw.getByLabel("Counts towards").selectOption(ca2);
  await hw.getByLabel("Instructions").fill("Two questions on the laws of indices. Choose one answer for each.");
  await hw.getByRole("button", { name: "Save as a draft" }).click();
  await p.getByText("20 minutes, one sitting, marked automatically").waitFor();
  testUrl = p.url();
  // Setting it before the questions add up is refused.
  await p.getByRole("button", { name: "Set it: tell learners and families" }).click();
  await p.getByText(/add the test's questions/i).waitFor();
  const q = p.getByRole("form", { name: "Add a question" });
  for (const [n, stem, opts, right] of [
    [1, "What is 2³ × 2²?", ["2⁵", "2⁶", "4⁵", "2¹"], 0],
    [2, "What is (3²)³?", ["3⁵", "3⁶", "9⁵", "3⁸"], 1],
  ]) {
    await q.getByLabel("Question").fill(stem);
    for (let i = 0; i < 4; i++) await q.getByLabel(`Option ${"ABCD"[i]}`).fill(opts[i]);
    await q.getByLabel("Right answer").selectOption(String(right));
    await q.getByRole("button", { name: "Add the question" }).click();
    await p.getByText(`${n} question${n === 1 ? "" : "s"}, worth ${n} of 2 marks.`, { exact: false }).waitFor();
    await p.getByRole("region", { name: "The test's questions" }).getByText(stem).waitFor();
  }
  await p.getByText("2 questions, worth 2 of 2 marks.", { exact: false }).waitFor();
  await shot(p, "teacher-writes-the-online-test");
  await p.getByRole("button", { name: "Set it: tell learners and families" }).click();
  await p.getByRole("button", { name: "Stop taking work" }).waitFor();
  await p.getByRole("region", { name: "Who has sat the test" }).getByText("Not started").first().waitFor();
});

// 2. Kene sits the test on his phone against the clock; it is marked when he hands it in.
await as(
  "kene@example.org",
  async (p) => {
    await p.goto(testUrl);
    await p.getByRole("button", { name: "Start the test" }).click();
    await p.getByRole("timer").getByText(/Time left (19|20):\d\d/).waitFor();
    await p.getByText("0 of 2 answered").waitFor();
    // The radio is ticked once the server has saved the answer.
    for (const [n, stem, right] of [[1, "What is 2³ × 2²?", "2⁵"], [2, "What is (3²)³?", "3⁶"]]) {
      const g = p.getByRole("group", { name: new RegExp(stem.replace(/[()?×]/g, ".")) });
      await g.getByRole("radio", { name: new RegExp(`\\. ${right}$`) }).click();
      await p.getByText(`${n} of 2 answered`).waitFor();
    }
    await p.getByText("2 of 2 answered").waitFor();
    await fits(p, "the test at phone width");
    await shot(p, "learner-sits-the-test-on-a-phone");
    await p.getByRole("button", { name: "Hand it in" }).click();
    await p.getByRole("region", { name: "Work", exact: true }).getByText(/2 \/ 2/).waitFor();
    assert.equal(await p.getByRole("button", { name: "Start the test" }).count(), 0, "one sitting");
    await shot(p, "learner-sees-his-mark");
  },
  PHONE,
);

// 3. Mrs Eze sees who has sat it and posts the marks to CA2 of the result sheet.
await as("uju@secondary.example", async (p) => {
  await p.goto(testUrl);
  const sat = p.getByRole("region", { name: "Who has sat the test" });
  await sat.getByRole("row", { name: /Obi, Kene|Kene Obi/ }).getByText("Handed in").waitFor();
  await sat.getByText("2 / 2 (2 right)").waitFor();
  await p.getByRole("button", { name: "Post 1 grade to the result sheet" }).click();
  await p.getByText(/posted/i).first().waitFor();
  await shot(p, "teacher-posts-the-test-to-the-sheet");
});

// 4. The head sets the SSS 1 Mathematics examination, its marks going to the sheet's examination part.
await as("head@secondary.example", async (p) => {
  await p.getByRole("link", { name: "Exams", exact: true }).click();
  await pickTerm(p);
  const subj = p.getByLabel("Subject");
  const maths = await subj.locator("option", { hasText: "SSS 1 Science · Mathematics" }).first().getAttribute("value");
  await subj.selectOption(maths);
  const part = p.getByLabel("Marks go to");
  await part.locator("option", { hasText: "(EXAM," }).waitFor({ state: "attached" });
  await part.selectOption({ index: (await part.locator("option").count()) - 1 });
  await p.getByLabel("Date").fill(DAY);
  await p.getByLabel("Starts").fill("09:00");
  await p.getByLabel("Minutes").fill("120");
  await p.getByRole("button", { name: "Add to the timetable" }).click();
  await p.getByText(/09:00–11:00/).waitFor();
  await p.getByText(/marks go to EXAM/).waitFor();
  await shot(p, "head-sets-the-paper-for-the-exam-part");
});

// 5. Mrs Eze enters the paper's marks: they land on the result sheet's examination part.
await as("uju@secondary.example", async (p) => {
  await p.getByRole("link", { name: "Exams", exact: true }).click();
  await pickTerm(p);
  await p.getByRole("link", { name: "Marks", exact: true }).first().click();
  await p.getByRole("heading", { name: /Mathematics/ }).waitFor();
  await p.getByText(/The marks go to .* \(EXAM\)/).waitFor();
  const kene = p.getByLabel(/Kene.*: mark$/);
  await kene.fill("54");
  await p.getByLabel(/Nneka.*: absent$/).check();
  await fits(p, "paper marks");
  await p.getByRole("button", { name: "Save the marks" }).click();
  await p.getByText("Saved to the result sheet.").waitFor();
  assert.match(await kene.inputValue(), /^54(\.0+)?$/);
  await shot(p, "teacher-enters-the-papers-marks");
  await p.getByRole("link", { name: "Markbook" }).click();
  await pickTerm(p);
  await p.getByRole("heading", { name: /Mathematics · SSS 1 Science/ }).waitFor();
  const exam = p.getByLabel(/Obi, Kene: Examination$/);
  await exam.waitFor();
  assert.match(await exam.inputValue(), /^54(\.0+)?$/, "the paper's mark is on the result sheet");
  // The online test's 2 out of 2 is scaled to the second test's 20.
  assert.match(await p.getByLabel(/Obi, Kene: Second test$/).inputValue(), /^20(\.0+)?$/, "the test is on the result sheet");
  assert.equal(await p.getByLabel(/Agu, Nneka: Examination$/).isDisabled(), true, "Nneka is ABS for the paper");
  await shot(p, "the-mark-on-the-result-sheet");
});

await browser.close();
assert.deepEqual(errors, [], "no page errors");
console.log(`module-links walk-through passed (paper on ${DAY}); screenshots in ${SHOTS}`);
