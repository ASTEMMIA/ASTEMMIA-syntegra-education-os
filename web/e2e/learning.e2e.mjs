// The learning system (ADR-048) and lectures from the classroom to online (ADR-050). Mrs Uju Eze
// opens her SSS 1 Science Mathematics course, adds a video, schedules a hybrid lecture (in the
// classroom and in the school's video room), sets an assignment and goes live. Kene joins the
// lecture online from his own account, which records his attendance and only then gives him the
// link, and hands in his work. Mrs Eze marks Nneka in the classroom, ends the lecture with its
// recording, grades Kene's work and releases it; the gradebook shows the class. Kene's father sees
// that Kene attended online, the recording and his grade.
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

/** A datetime-local value `minutes` from now, in the browser's (and this machine's) time zone. */
function localIn(minutes) {
  const d = new Date(Date.now() + minutes * 60_000);
  d.setSeconds(0, 0);
  return new Date(d.getTime() - d.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
}

async function as(login, fn) {
  const ctx = await browser.newContext({ viewport: { width: 1360, height: 900 } });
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

  await p.getByRole("button", { name: "Draft an assignment" }).click();
  const hw = p.getByRole("form", { name: "Draft an assignment" });
  await hw.getByLabel("Assignment title").fill(HOMEWORK);
  await hw.getByLabel("Out of").fill("20");
  await hw.getByLabel("Instructions").fill("Solve questions 1 to 10 of exercise 4B by completing the square. Show every step.");
  await hw.getByRole("button", { name: "Save as a draft" }).click();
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
  await g.getByLabel("Score out of 20").fill("17");
  await g.getByLabel("Feedback").fill("Clear working. In question 7 check the sign when you take the square root.");
  await g.getByRole("button", { name: "Save the grade" }).click();
  await work.getByText("17 / 20").waitFor();
  await p.getByRole("button", { name: "Release the grades to families" }).click();
  await work.getByRole("row", { name: /Kene/ }).getByText("Released").waitFor();
  await shot(p, "teacher-grades-and-releases");

  await p.getByRole("link", { name: "The course" }).click();
  await p.getByRole("link", { name: "Gradebook" }).click();
  await p.getByRole("region", { name: "Gradebook" }).getByRole("row", { name: /Kene/ }).getByText("17").waitFor();
  await shot(p, "the-gradebook");
});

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
