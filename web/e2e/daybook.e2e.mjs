// The Daybook (ADR-038): Ada sets herself a reminder and sends the head a learner task with
// Uchenna's history copied from his record; the head sends Ada a home visit to accept and a staff
// announcement; Ada accepts, completes and reads them; the head is told, ticks off the Daybook's
// notification, closes Ada's task and keeps a repeating template.
// Runs after attendance.e2e.mjs (Uchenna has an absence request on his record).
//   BASE=http://127.0.0.1:8077 SHOTS=/tmp/shots node web/e2e/daybook.e2e.mjs
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
import assert from "node:assert/strict";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const BASE = process.env.BASE ?? "http://127.0.0.1:8077";
const SHOTS = process.env.SHOTS ?? "/tmp/daybook-shots";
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
    await p.getByRole("link", { name: "Daybook" }).click();
    await p.getByRole("heading", { name: "Daybook", exact: true }).waitFor();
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
const row = (p, text) => p.getByRole("row").filter({ hasText: text });
async function open(p, text) {
  await row(p, text).getByRole("button", { name: "Open" }).click();
  await p.getByRole("heading", { name: text }).waitFor();
}

// 1. Ada: a reminder for today, and a learner task to the head with Uchenna's history.
await as("teacher@central.example", async (p) => {
  const box = p.getByRole("region", { name: "Reminders" });
  await box.getByLabel("Remind me to").fill("Bring the Primary 4 test papers");
  await box.getByRole("button", { name: "Add reminder" }).click();
  await box.getByRole("button", { name: "Bring the Primary 4 test papers" }).waitFor();
  await p.getByRole("button", { name: "New task" }).click();
  const form = p.getByRole("region", { name: "New task" });
  await form.getByLabel("Learner").fill("Uchenna");
  await form.getByRole("button", { name: "Find" }).click();
  await form.getByRole("button", { name: /Uchenna Ibe/ }).click();
  await form.getByText(/^About/).waitFor();
  await form.getByRole("checkbox", { name: /Absence request/ }).first().check();
  await form.getByLabel("Priority").selectOption("high");
  await form.getByLabel("Subject").fill("Uchenna keeps missing lessons");
  await form.getByLabel("Details").fill("Three absences this half-term. Can we call his parents in?");
  await form.getByRole("checkbox", { name: "head@central.example" }).check();
  await shot(p, "teacher-new-task");
  await form.getByRole("button", { name: "Create and allocate" }).click();
  const task = p.getByRole("region", { name: "Task" });
  await task.getByRole("heading", { name: "Uchenna keeps missing lessons" }).waitFor();
  await task.getByText("From the learner's record", { exact: true }).waitFor();
  await task.getByText(/- Absence request/).waitFor();
  await shot(p, "teacher-sent");
});

// 2. The head: a home visit for Ada to accept, and an announcement to all staff.
await as("head@central.example", async (p) => {
  await row(p, "Uchenna keeps missing lessons").getByText("High").waitFor();
  await p.getByRole("button", { name: "New task" }).click();
  let form = p.getByRole("region", { name: "New task" });
  await form.getByLabel("Learner").fill("Uchenna");
  await form.getByRole("button", { name: "Find" }).click();
  await form.getByRole("button", { name: /Uchenna Ibe/ }).click();
  await form.getByLabel("Subject").fill("Home visit: Uchenna Ibe");
  await form.getByRole("checkbox", { name: /They accept it first/ }).check();
  await form.getByRole("checkbox", { name: "teacher@central.example" }).check();
  await form.getByRole("button", { name: "Create and allocate" }).click();
  await p.getByRole("region", { name: "Task" }).getByRole("heading", { name: "Home visit: Uchenna Ibe" }).waitFor();
  await p.getByRole("button", { name: "New task" }).click();
  form = p.getByRole("region", { name: "New task" });
  await form.getByLabel("Type").selectOption("announcement");
  await form.getByLabel("Subject").fill("Staff meeting on Friday at 2pm");
  await form.getByLabel("Group").selectOption("all_staff");
  await form.getByRole("button", { name: "Send the announcement" }).click();
  await p.getByRole("region", { name: "Task" }).getByText(/All staff \(\d+\)/).waitFor();
  await shot(p, "head-sent");
});

// 3. Ada accepts the visit, completes it with a note, and reads the announcement.
await as("teacher@central.example", async (p) => {
  await p.getByRole("region", { name: "Reminders" }).getByText("Bring the Primary 4 test papers").waitFor();
  await shot(p, "teacher-day");
  await open(p, "Home visit: Uchenna Ibe");
  const task = p.getByRole("region", { name: "Task" });
  await task.getByRole("button", { name: "Accept", exact: true }).click();
  await task.getByText("Accepted", { exact: true }).waitFor();
  await task.getByLabel("Note (needed to decline)").fill("Visited; his mother says he had malaria. Back on Monday.");
  await task.getByRole("button", { name: "Complete", exact: true }).click();
  await task.getByText("Closed", { exact: true }).waitFor();
  await task.getByText(/completed by .*: Visited; his mother says he had malaria/).waitFor();
  await shot(p, "teacher-completed");
  await task.getByRole("button", { name: "Back to the list" }).click();
  await open(p, "Staff meeting on Friday at 2pm");
  await p.getByRole("button", { name: "Mark as read" }).click();
  await p.getByRole("region", { name: "Task" }).getByText(/read by /).waitFor();
});

// 4. The head is told; ticks off the notification; closes Ada's task; keeps a repeating template.
await as("head@central.example", async (p) => {
  await open(p, "Completed by teacher@central.example: Home visit: Uchenna Ibe");
  await p.getByText("Visited; his mother says he had malaria. Back on Monday.").first().waitFor();
  await p.getByRole("button", { name: "Tick off" }).click();
  await p.getByRole("region", { name: "Task" }).getByText("Closed", { exact: true }).waitFor();
  await p.getByRole("button", { name: "Back to the list" }).click();
  await p.getByRole("button", { name: "School" }).click();
  await open(p, "Uchenna keeps missing lessons");
  const task = p.getByRole("region", { name: "Task" });
  await task.getByLabel("Add a note").fill("Parents invited for Tuesday.");
  await task.getByRole("button", { name: "Add note" }).click();
  await task.getByText(/note by .*: Parents invited for Tuesday/).waitFor();
  await task.getByRole("button", { name: "Complete", exact: true }).click();
  await task.getByText("Closed", { exact: true }).waitFor();
  await shot(p, "head-audit-trail");
  await task.getByRole("button", { name: "Back to the list" }).click();
  await p.getByRole("button", { name: "New task" }).click();
  const form = p.getByRole("region", { name: "New task" });
  await form.getByLabel("Type").selectOption("personal");
  await form.getByLabel("Subject").fill("Check the store's stock of chalk and registers");
  await form.getByText("Keep as a template (to use again, or repeat)").click();
  await form.getByLabel("Template name").fill("Weekly stock check");
  await form.getByLabel("Repeat every (days)").fill("7");
  await form.getByLabel("First on").fill(new Date(Date.now() + 86400000).toISOString().slice(0, 10));
  await form.getByRole("button", { name: "Save template" }).click();
  await p.getByRole("button", { name: "Templates" }).click();
  await row(p, "Weekly stock check").getByText(/Every 7 days, next/).waitFor();
  await shot(p, "head-templates");
});

await browser.close();
assert.deepEqual(errors, [], "no page errors");
console.log(`daybook walk-through passed; screenshots in ${SHOTS}`);
