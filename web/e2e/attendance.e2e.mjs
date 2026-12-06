// Lesson registers and absence requests (ADR-035): Uchenna's parent asks for him to be absent for
// a medical appointment; Ada, his class teacher, approves it; she takes a Mathematics lesson
// register; the parent sees the decision under the bell and on "My children".
// Runs after exams.e2e.mjs (Primary 4A's morning register is taken on the latest school day).
//   BASE=http://127.0.0.1:8077 SHOTS=/tmp/shots node web/e2e/attendance.e2e.mjs
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
import assert from "node:assert/strict";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const BASE = process.env.BASE ?? "http://127.0.0.1:8077";
const SHOTS = process.env.SHOTS ?? "/tmp/attendance-shots";
mkdirSync(SHOTS, { recursive: true });
const browser = await chromium.launch();
const errors = [];
let step = 0;

// The seeded 2026/2027 terms.
const TERMS = [["2026-09-14", "2026-12-18"], ["2027-01-11", "2027-04-09"], ["2027-04-26", "2027-07-23"]];
const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const inTerm = (d) => d.getDay() > 0 && d.getDay() < 6 && TERMS.some(([a, b]) => a <= iso(d) && iso(d) <= b);
function schoolDay(direction) {
  const d = new Date();
  if (direction > 0) d.setDate(d.getDate() + 1);
  for (let i = 0; i < 400; i++, d.setDate(d.getDate() + direction)) if (inTerm(d)) return d;
  return new Date(`${TERMS[0][0]}T12:00`);
}
const LAST = schoolDay(-1); // the latest school day up to today (its register was taken)
const NEXT = iso(schoolDay(1)); // the next school day after today
const DAYS_BACK = Math.round((new Date(`${iso(new Date())}T12:00`) - new Date(`${iso(LAST)}T12:00`)) / 864e5);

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

// 1. The parent asks for Uchenna to be absent on the next school day.
await as("parent.ibe@example.com", async (p) => {
  await p.getByRole("heading", { name: "My children" }).waitFor();
  await p.getByRole("button", { name: "Ask for Uchenna to be absent" }).click();
  const form = p.getByRole("form", { name: /Absence request for Uchenna/ });
  await form.getByLabel("First day").fill(NEXT);
  await form.getByLabel("Last day").fill(NEXT);
  await form.getByLabel("Reason").selectOption("medical_appointment");
  await form.getByLabel("Anything the school should know").fill("Eye test at the general hospital");
  await form.getByRole("button", { name: "Send request" }).click();
  await p.getByText("Sent to the class teacher.").waitFor();
  const list = p.getByRole("list", { name: "Absence requests for Uchenna" });
  await list.getByText("Medical appointment").waitFor();
  await list.getByText("Requested", { exact: true }).waitFor();
  await shot(p, "parent-request");
});

// 2. Ada, the class teacher, approves it; then takes a Mathematics lesson register.
await as("teacher@central.example", async (p) => {
  await p.getByRole("link", { name: "Absence requests" }).click();
  await p.getByRole("heading", { name: "Absence requests" }).waitFor();
  const item = p.getByRole("listitem").filter({ hasText: "Ibe" });
  await item.getByText("Eye test at the general hospital").waitFor();
  await shot(p, "teacher-requests");
  await item.getByRole("button", { name: "Approve" }).click();
  await p.getByText("No absence requests").waitFor(); // nothing left waiting
  await p.getByLabel("Show").selectOption("approved");
  await p.getByRole("listitem").filter({ hasText: "Ibe" }).getByText("Approved", { exact: true }).waitFor();

  await p.getByRole("link", { name: "Lesson register" }).click();
  await p.getByRole("heading", { name: "Lesson register" }).waitFor();
  await p.getByLabel("Subject").selectOption({ label: "Mathematics · Primary 4A" });
  await p.getByLabel("Date").fill(iso(LAST));
  await p.getByLabel("Period").selectOption("2");
  await p.getByRole("heading", { name: /Mathematics · Primary 4A · Period 2/ }).waitFor();
  await p.getByText("at registration").first().waitFor(); // the morning register was taken
  await p.getByLabel("Topic taught").selectOption({ index: 1 }); // from the scheme of work (ADR-037)
  await p.getByRole("button", { name: "Mark everyone present" }).click();
  const ibe = p.getByRole("radiogroup", { name: /Ibe, Uchenna/ });
  await ibe.getByRole("radio", { name: "Absent" }).click();
  await p.getByText(/· 1 absent · 0 excused, of \d+/).waitFor();
  await p.getByRole("button", { name: "Save register" }).click();
  if (DAYS_BACK <= 7) {
    await p.getByText("Lesson register saved.").waitFor();
    await p.getByText("Taken", { exact: true }).waitFor();
    assert.ok(await p.getByRole("option", { name: "Period 2 (taken)" }).count(), "period 2 is shown as taken");
  } else {
    await p.getByText(/registers can be taken up to 7 days late/).waitFor(); // a holiday run
  }
  await shot(p, "teacher-lesson");
});

// 3. The parent is told, and sees the request approved.
await as("parent.ibe@example.com", async (p) => {
  const bell = p.getByRole("link", { name: /Notifications, \d+ unread/ });
  await bell.click();
  await p.getByRole("button", { name: /Absence request approved/ }).waitFor();
  await shot(p, "parent-told");
  await p.goto(`${BASE}/app/children`);
  const list = p.getByRole("list", { name: "Absence requests for Uchenna" });
  await list.getByText("Approved", { exact: true }).waitFor();
  await list.getByRole("button", { name: "Withdraw" }).waitFor(); // it has not started yet
  await shot(p, "parent-approved");
});

await browser.close();
assert.deepEqual(errors, [], "no page errors");
console.log(`attendance walk-through passed; screenshots in ${SHOTS}`);
