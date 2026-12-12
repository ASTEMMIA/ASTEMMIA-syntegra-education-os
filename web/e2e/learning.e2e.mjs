// The learning system (ADR-048) and lectures from the classroom to online (ADR-050). Mrs Uju Eze
// opens her SSS 1 Science Mathematics course, adds a video, schedules a hybrid lecture (in the
// classroom and in the school's video room), builds a rubric for the school, sets an assignment
// marked by it that counts towards the first term's CA1, and goes live. Kene joins the
// lecture online from his own account, which records his attendance and only then gives him the
// link, and hands in his work. Mrs Eze marks Nneka in the classroom, ends the lecture with its
// recording, grades Kene's work with the rubric, releases it and posts it to the result sheet
// (Kene posted, Nneka skipped: not graded); the gradebook shows the class, and the rubric is now
// kept as it is. The screens are checked at phone width. Kene's father sees that Kene attended
// online, the recording and his grade.
//   BASE=http://127.0.0.1:8077 SHOTS=/tmp/shots node web/e2e/learning.e2e.mjs
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
import assert from "node:assert/strict";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const BASE = process.env.BASE ?? "http://127.0.0.1:8077";
const SHOTS = process.env.SHOTS ?? "/tmp/learning-shots";
mkdirSync(SHOTS, { recursive: true });
const browser = await chromium.launch();
const errors = [];
let step = 0;
const LECTURE = "Quadratic equations: completing the square";
const HOMEWORK = "Completing the square: exercise 4B";
const RECORDING = "https://recordings.example/sss1-science/maths/completing-the-square";
const RUBRIC = "Solving equations";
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

// 1. The teacher opens her course, adds a video, schedules a hybrid lecture and sets work.
let courseUrl = "";
await as("uju@secondary.example", async (p) => {
  await courses(p);
  const mine = p.getByRole("region", { name: "My courses" });
  await mine.getByText(/Mathematics/).first().waitFor();
  await shot(p, "teacher-sees-her-subjects");
  await mine.getByRole("button", { name: "Open the course" }).first().click();
  await p.waitForURL(/\/courses\/[0-9a-f-]{36}$/);
  await p.getByRole("region", { name: "Lectures", exact: true }).waitFor();
  courseUrl = p.url();

  await p.getByRole("button", { name: "Add a resource" }).click();
  const res = p.getByRole("form", { name: "Add a resource" });
  await res.getByLabel("Kind").selectOption("video");
  await res.getByLabel("Resource title").fill("Completing the square, worked examples");
  await res.getByLabel("Address").fill("https://video.example/maths/completing-the-square");
  await res.getByRole("button", { name: "Add the resource" }).click();
  await p.getByRole("region", { name: "Resources" }).getByText("Completing the square, worked examples").waitFor();

  await p.getByRole("button", { name: "Schedule a lecture" }).click();
  const lec = p.getByRole("form", { name: "Schedule a lecture" });
  await lec.getByLabel("Lecture title").fill(LECTURE);
  await lec.getByLabel("Starts").fill(localIn(10));
  await lec.getByLabel("Ends").fill(localIn(70));
  await lec.getByLabel("Delivery").selectOption("hybrid");
  await lec.getByLabel("Classroom").fill("SSS 1 Science classroom");
  await lec.getByLabel("Online through").selectOption("platform");
  await lec.getByLabel("Note for learners").fill("Bring your exercise books; online learners need a pen and paper.");
  await shot(p, "teacher-schedules-a-hybrid-lecture");
  await lec.getByRole("button", { name: "Schedule the lecture" }).click();
  const lectures = p.getByRole("region", { name: "Lectures", exact: true });
  await lectures.getByRole("link", { name: LECTURE }).waitFor();
  await lectures.getByText("Classroom and online").waitFor();

  // A rubric for the school: two criteria, levels best first, reordered, previewed and saved.
  await p.getByRole("link", { name: "Rubrics", exact: true }).click();
  await p.getByRole("region", { name: "The school's rubrics" }).getByText("No rubrics yet").waitFor();
  await p.getByRole("button", { name: "Build a rubric" }).click();
  const b = p.getByRole("form", { name: "Build a rubric" });
  await b.getByLabel("Rubric title", { exact: true }).fill(RUBRIC);
  await b.getByLabel("Description", { exact: true }).fill("For working out equations: the method and the answers.");
  await b.getByLabel("Criterion 1 title", { exact: true }).fill("Accuracy");
  const level = (c, l, what) => b.getByLabel(`Criterion ${c}, level ${l} ${what}`, { exact: true });
  await level(1, 1, "label").fill("Right");
  await level(1, 1, "points").fill("8");
  await level(1, 2, "label").fill("Mostly right");
  await level(1, 2, "points").fill("5");
  await b.getByRole("button", { name: "Add a level to criterion 1" }).click();
  await level(1, 3, "label").fill("Wrong");
  await level(1, 3, "points").fill("0");
  await b.getByRole("button", { name: "Add a criterion" }).click();
  await b.getByLabel("Criterion 2 title", { exact: true }).fill("Method");
  await level(2, 1, "label").fill("Full");
  await level(2, 1, "points").fill("12");
  await level(2, 1, "description").fill("Every step of completing the square shown");
  await level(2, 2, "label").fill("Some");
  await level(2, 2, "points").fill("6");
  await b.getByRole("button", { name: "Add a level to criterion 2" }).click();
  await level(2, 3, "label").fill("None");
  await level(2, 3, "points").fill("0");
  await b.getByRole("button", { name: "Move criterion 2 up" }).click();
  assert.equal(await b.getByLabel("Criterion 1 title", { exact: true }).inputValue(), "Method", "Method moved first");
  const preview = b.getByRole("table", { name: "Preview of the rubric" });
  await preview.getByText("Full (12)").waitFor();
  assert.equal((await preview.locator("tbody th").allTextContents()).join(" | "), "Method | Accuracy");
  assert.equal(await preview.locator("tfoot td").textContent(), "20");
  await shot(p, "teacher-builds-a-rubric-with-a-preview");
  await b.getByRole("button", { name: "Save the rubric" }).click();
  await p.getByText(`Saved “${RUBRIC}”, out of 20.`).waitFor();
  const list = p.getByRole("region", { name: "The school's rubrics" });
  await list.getByRole("row", { name: new RegExp(RUBRIC) }).getByText("Not used yet").waitFor();
  await shot(p, "the-schools-rubrics");
  await p.goto(courseUrl);

  await p.getByRole("button", { name: "Draft an assignment" }).click();
  const hw = p.getByRole("form", { name: "Draft an assignment" });
  await hw.getByLabel("Assignment title").fill(HOMEWORK);
  await hw.getByLabel("Marked by").selectOption({ label: `Rubric: ${RUBRIC} (out of 20.00)` });
  assert.equal(await hw.getByLabel("Out of").count(), 0, "a rubric sets what it is out of");
  const ca1 = await hw.getByLabel("Counts towards").locator("option", { hasText: "(CA1," }).first().getAttribute("value");
  await hw.getByLabel("Counts towards").selectOption(ca1);
  await hw.getByLabel("Instructions").fill("Solve questions 1 to 10 of exercise 4B by completing the square. Show every step.");
  await hw.getByRole("button", { name: "Save as a draft" }).click();
  await p.getByText("CA1 on the term's result sheet, out of 20").waitFor();
  await p.getByRole("button", { name: "Set it: tell learners and families" }).click();
  await p.getByRole("button", { name: "Stop taking work" }).waitFor();

  await p.goto(courseUrl);
  await p.getByRole("region", { name: "Assignments" }).getByRole("link", { name: HOMEWORK }).waitFor();
  await shot(p, "teacher-course-with-lecture-video-and-assignment");

  await p.getByRole("region", { name: "Lectures", exact: true }).getByRole("link", { name: LECTURE }).click();
  await p.getByRole("button", { name: "Go live" }).click();
  await p.getByRole("link", { name: "Open the video room" }).waitFor();
  const room = await p.getByRole("link", { name: "Open the video room" }).getAttribute("href");
  assert.match(room, /^https:\/\/meet\.jit\.si\/Syntegra-/);
  await shot(p, "teacher-goes-live");
});

// 2. Kene sees the live lecture, joins online (his attendance is recorded) and hands in his work.
await as("kene@example.org", async (p) => {
  await courses(p);
  const now = p.getByRole("region", { name: "Lectures now and next" });
  await now.getByText("Live", { exact: true }).waitFor();
  await shot(p, "learner-sees-the-lecture-live");
  await now.getByRole("link", { name: LECTURE }).click();
  assert.equal(await p.getByRole("link", { name: "Open the video room" }).count(), 0, "no link before joining");
  await p.getByRole("button", { name: "Join the lecture online" }).click();
  await p.getByText("You have joined: your attendance is recorded.").waitFor();
  await p.getByRole("link", { name: "Open the video room" }).waitFor();
  await shot(p, "learner-joins-online");

  await p.getByRole("link", { name: "The course" }).click();
  await p.getByRole("region", { name: "Resources" }).getByRole("link", { name: /video\.example/ }).waitFor();
  await p.getByRole("region", { name: "Assignments" }).getByRole("link", { name: HOMEWORK }).click();
  await p.getByLabel("Your answer").fill("1. x² + 6x + 5 = 0 → (x + 3)² = 4 → x = −1 or x = −5. 2. x² − 4x − 12 = 0 → (x − 2)² = 16 → x = 6 or x = −2. …");
  await p.getByRole("button", { name: "Hand it in" }).click();
  await p.getByRole("region", { name: "Work", exact: true }).getByText(/Version 1/).waitFor();
  await shot(p, "learner-hands-in-his-work");
});

// 3. The teacher marks Nneka in the classroom, ends the lecture with its recording, grades Kene's
//    work and releases it.
await as("uju@secondary.example", async (p) => {
  await p.goto(courseUrl);
  await p.getByRole("region", { name: "Lectures", exact: true }).getByRole("link", { name: LECTURE }).click();
  const reg = p.getByRole("region", { name: "Register" });
  await reg.getByRole("row", { name: /Kene/ }).getByText("Online").waitFor();
  await reg.getByRole("row", { name: /Nneka/ }).getByLabel("In the classroom").check();
  await reg.getByRole("button", { name: "Save the classroom register" }).click();
  await reg.getByRole("button", { name: "Save the classroom register" }).waitFor();
  await p.getByRole("form", { name: "End the lecture" }).getByLabel("Recording link (if recorded)").fill(RECORDING);
  await p.getByRole("button", { name: "End the lecture" }).click();
  await p.getByRole("link", { name: "Watch the recording" }).waitFor();
  await reg.getByRole("row", { name: /Nneka/ }).getByText("In the classroom").waitFor();
  await p.getByText("2 of 2 · 1 online").waitFor();
  await shot(p, "teacher-ends-the-lecture-with-its-register-and-recording");

  await p.getByRole("link", { name: "The course" }).click();
  await p.getByRole("region", { name: "Assignments" }).getByRole("link", { name: HOMEWORK }).click();
  const work = p.getByRole("region", { name: "The class's work" });
  await work.getByRole("row", { name: /Kene/ }).getByRole("button", { name: "Grade" }).click();
  const g = p.getByRole("form", { name: /Grade Kene/ });
  await g.getByLabel("Method", { exact: true }).selectOption({ label: "Full (12)" });
  await g.getByLabel("Accuracy", { exact: true }).selectOption({ label: "Mostly right (5)" });
  await g.getByText("Total: 17 out of 20").waitFor();
  await g.getByLabel("Feedback").fill("Clear working. In question 7 check the sign when you take the square root.");
  await g.getByRole("button", { name: "Save the grade" }).click();
  await work.getByText("17 / 20").waitFor();
  await p.getByRole("button", { name: "Release the grades to families" }).click();
  await work.getByRole("row", { name: /Kene/ }).getByText("Released").waitFor();
  await shot(p, "teacher-grades-with-the-rubric-and-releases");

  // Posting to the term's result sheet: what will be posted, the sheet's rules, then the outcome.
  const post = p.getByRole("region", { name: "Post to the result sheet" });
  await post.getByText("Open: it takes scores").waitFor();
  await post.getByRole("row", { name: /Kene/ }).getByText("Ready").waitFor();
  await post.getByRole("row", { name: /Nneka/ }).getByText("not graded").waitFor();
  await shot(p, "teacher-reviews-what-will-be-posted");
  await post.getByRole("button", { name: "Post 1 grade to the result sheet" }).click();
  await post.getByRole("status").getByText("Posted to the result sheet. 1 posted · 1 skipped.").waitFor();
  await post.getByRole("row", { name: /Kene/ }).getByText("Posted").waitFor();
  assert.equal(await post.getByRole("row", { name: /Kene/ }).locator("td").nth(2).textContent(), "17", "on the sheet now");
  await work.getByText("On the result sheet: 17").waitFor();
  await shot(p, "teacher-posts-to-the-result-sheet");

  await p.getByRole("link", { name: "The course" }).click();
  await p.getByRole("link", { name: "Gradebook" }).click();
  await p.getByRole("region", { name: "Gradebook" }).getByRole("row", { name: /Kene/ }).getByText("17").waitFor();
  await p.getByRole("region", { name: "Gradebook" }).getByRole("row", { name: /Kene/ }).getByText("on the sheet").waitFor();
  const fromBook = p.getByRole("region", { name: "Posting to the result sheet" });
  await fromBook.getByRole("button", { name: `Review and post ${HOMEWORK}` }).click();
  await fromBook.getByRole("row", { name: /Kene/ }).getByText("Posted").waitFor();
  await shot(p, "the-gradebook-and-its-posting");

  // Graded with: the rubric is now kept as it is; a copy can still be made.
  await p.getByRole("link", { name: "The course" }).click();
  await p.getByRole("link", { name: "Rubrics", exact: true }).click();
  const row = p.getByRole("region", { name: "The school's rubrics" }).getByRole("row", { name: new RegExp(RUBRIC) });
  await row.getByText("Kept as it is").waitFor();
  assert.equal(await row.getByRole("button", { name: `Change ${RUBRIC}` }).count(), 0, "no change once graded");
  await row.getByRole("button", { name: `Make a copy of ${RUBRIC}` }).click();
  assert.equal(await p.getByLabel("Rubric title", { exact: true }).inputValue(), `${RUBRIC} (copy)`);
  await p.getByRole("button", { name: "Cancel" }).click();
});

// 3b. At phone width: the rubrics, the posting panel and the gradebook fit the screen.
await as(
  "uju@secondary.example",
  async (p) => {
    await p.goto(courseUrl);
    await p.getByRole("link", { name: "Rubrics", exact: true }).click();
    await p.getByRole("region", { name: "The school's rubrics" }).getByText(RUBRIC).waitFor();
    await p.getByRole("button", { name: `Make a copy of ${RUBRIC}` }).click();
    await p.getByRole("table", { name: "Preview of the rubric" }).waitFor();
    await fits(p, "the rubric builder");
    await shot(p, "phone-rubric-builder");
    await p.goto(courseUrl);
    await p.getByRole("region", { name: "Assignments" }).getByRole("link", { name: HOMEWORK }).click();
    await p.getByRole("region", { name: "Post to the result sheet" }).getByRole("row", { name: /Kene/ }).waitFor();
    await fits(p, "the assignment and its posting");
    await shot(p, "phone-assignment-and-posting");
    await p.getByRole("link", { name: "The course" }).click();
    await p.getByRole("link", { name: "Gradebook" }).click();
    await p.getByRole("region", { name: "Posting to the result sheet" }).waitFor();
    await fits(p, "the gradebook");
    await shot(p, "phone-gradebook");
  },
  PHONE,
);

// 4. Kene's father sees that Kene attended online, the recording, and his released grade.
await as("parent.obi@example.com", async (p) => {
  await courses(p);
  await p.getByRole("region", { name: "My courses" }).getByText("For Kene Obi").waitFor();
  await p.getByRole("region", { name: "My courses" }).getByRole("link", { name: /Mathematics/ }).click();
  const lectures = p.getByRole("region", { name: "Lectures", exact: true });
  await lectures.getByText("Yes, online").waitFor();
  await lectures.getByRole("link", { name: "Watch" }).waitFor();
  await p.getByRole("region", { name: "Assignments" }).getByText(/17 \/ 20/).waitFor();
  await shot(p, "parent-sees-attendance-recording-and-grade");
});

await browser.close();
assert.deepEqual(errors, [], `browser errors:\n${errors.join("\n")}`);
console.log(`learning: ${step} screenshots in ${SHOTS}`);
