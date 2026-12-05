// Curriculum delivery (ADR-037): the State's curriculum authority adds a topic to Primary 4
// Mathematics; Ada plans the first topic of the term and sends it to the head; the head returns
// it with a note; Ada revises and resends it; the head approves it, reviews the curriculum
// oversight and signs off the term.
// Runs after attendance.e2e.mjs (which takes a Mathematics lesson register naming a topic).
//   BASE=http://127.0.0.1:8077 SHOTS=/tmp/shots node web/e2e/curriculum.e2e.mjs
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
import assert from "node:assert/strict";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const BASE = process.env.BASE ?? "http://127.0.0.1:8077";
const SHOTS = process.env.SHOTS ?? "/tmp/curriculum-shots";
mkdirSync(SHOTS, { recursive: true });
const browser = await chromium.launch();
const errors = [];
let step = 0;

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

// 1. The curriculum authority adds a revision topic to Primary 4 Mathematics, third term.
await as("curriculum@abia.example", async (p) => {
  await p.getByRole("link", { name: "Schemes of work" }).click();
  await p.getByRole("heading", { name: "Schemes of work" }).waitFor();
  await p.getByLabel("Class year").selectOption("P4");
  const row = p.getByRole("row").filter({ hasText: "Mathematics" }).first();
  await row.getByText("6 topics").first().waitFor();
  await row.getByRole("button", { name: "Open" }).click();
  await p.getByRole("heading", { name: /Mathematics · P4/ }).waitFor();
  await p.getByLabel("Term", { exact: true }).selectOption("3");
  await p.getByLabel("Week").fill("12");
  await p.getByLabel("Topic", { exact: true }).fill("Revision for the promotion examination");
  await p.getByLabel("Learning outcomes").fill("Recall the year's work");
  await p.getByRole("button", { name: "Add topic" }).click();
  await p.getByText("Week 12: Revision for the promotion examination").waitFor();
  await shot(p, "scheme");
});

// 2. Ada plans the first topic of this term and sends it to the head.
const PLAN_OBJECTIVES = "Learners read, write and order whole numbers to 10,000.";
await as("teacher@central.example", async (p) => {
  await p.getByRole("link", { name: "Lesson plans" }).click();
  await p.getByRole("heading", { name: "Lesson plans" }).waitFor();
  await p.getByLabel("Subject").selectOption({ label: "Mathematics · Primary 4A" });
  const first = p.getByRole("row").filter({ hasText: /Whole numbers to 10,000/ });
  await first.getByRole("button", { name: /^(Plan|Edit)$/ }).click();
  await p.getByLabel("Objectives").fill(PLAN_OBJECTIVES);
  await p.getByLabel("Activities").fill("Place-value cards in pairs, then a class game ordering numbers.");
  await p.getByLabel("Resources").fill("Place-value cards");
  await shot(p, "teacher-plan");
  await p.getByRole("button", { name: "Send to the head" }).click();
  await p.getByRole("row").filter({ hasText: /Whole numbers to 10,000/ }).getByText("Waiting for the head").waitFor();
  await shot(p, "teacher-sent");
});

// 3. The head returns it with a note.
await as("head@central.example", async (p) => {
  await p.getByRole("link", { name: "Lesson plans" }).click();
  await p.getByRole("button", { name: "To approve" }).click();
  const row = p.getByRole("row").filter({ hasText: /Whole numbers to 10,000/ });
  await row.getByRole("button", { name: "Review" }).click();
  await p.getByText(PLAN_OBJECTIVES).waitFor();
  await p.getByLabel("Note to the teacher").fill("Add a short starter activity on place value.");
  await p.getByRole("button", { name: "Return with the note" }).click();
  await p.getByText("Returned", { exact: true }).waitFor();
  await shot(p, "head-returned");
});

// 4. Ada sees the note, revises the plan and sends it again.
await as("teacher@central.example", async (p) => {
  await p.getByRole("link", { name: "Lesson plans" }).click();
  await p.getByLabel("Subject").selectOption({ label: "Mathematics · Primary 4A" });
  const first = p.getByRole("row").filter({ hasText: /Whole numbers to 10,000/ });
  await first.getByText("Returned").waitFor();
  await first.getByRole("button", { name: "Edit" }).click();
  await p.getByText(/Add a short starter activity on place value/).waitFor();
  await p.getByLabel("Activities").fill("Starter: counting in thousands. Then place-value cards in pairs and a class game.");
  await p.getByRole("button", { name: "Send to the head" }).click();
  await p.getByRole("row").filter({ hasText: /Whole numbers to 10,000/ }).getByText("Waiting for the head").waitFor();
});

// 5. The head approves it, reviews the oversight and signs off the term.
await as("head@central.example", async (p) => {
  await p.getByRole("link", { name: "Lesson plans" }).click();
  await p.getByRole("button", { name: "To approve" }).click();
  await p.getByRole("row").filter({ hasText: /Whole numbers to 10,000/ }).getByRole("button", { name: "Review" }).click();
  await p.getByText(/Starter: counting in thousands/).waitFor();
  await p.getByRole("button", { name: "Approve", exact: true }).click();
  await p.getByText("Approved", { exact: true }).waitFor();
  await p.getByText(/approved by head@central.example/).waitFor(); // the history
  await shot(p, "head-approved");

  await p.getByRole("link", { name: "Curriculum oversight" }).click();
  await p.getByRole("heading", { name: "Curriculum oversight" }).waitFor();
  await p.getByText(/\d+ findings? ·/).waitFor();
  await p.getByLabel("Show").selectOption("all");
  const maths = p.getByRole("row").filter({ hasText: "Mathematics · Primary 4A" });
  await maths.getByText("Ada Okeke").waitFor();
  await shot(p, "oversight");
  await p.getByLabel("Statement").fill("Teaching reviewed with the staff; Mathematics to catch up next week.");
  await p.getByRole("button", { name: "Sign off" }).click();
  await p.getByRole("region", { name: "Sign-offs" }).getByText(/Mathematics to catch up next week/).waitFor();
  await shot(p, "signed-off");
});

await browser.close();
assert.deepEqual(errors, [], "no page errors");
console.log(`curriculum walk-through passed; screenshots in ${SHOTS}`);
