// SEND and inclusion (ADR-043): the SENCO adds Uchenna to the register with a classroom
// adjustment, extra time in tests and the educational psychologist, and writes a support plan;
// Ada, his class teacher, sees only what to do differently; the head approves the plan, then
// opens the profile for a stated reason; the SENCO records a review and sees the head's reading in
// the access log; Uchenna's parent reads the plan on a phone; the dashboard shows the count as
// "fewer than 5".
//   BASE=http://127.0.0.1:8077 SHOTS=/tmp/shots node web/e2e/send.e2e.mjs
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
import assert from "node:assert/strict";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const BASE = process.env.BASE ?? "http://127.0.0.1:8077";
const SHOTS = process.env.SHOTS ?? "/tmp/send-shots";
mkdirSync(SHOTS, { recursive: true });
const browser = await chromium.launch();
const errors = [];
let step = 0;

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
const iso = (d) => d.toISOString().slice(0, 10);
const inWeeks = (w) => iso(new Date(Date.now() + w * 7 * 86400000));

// 1. The SENCO adds Uchenna to the register, with what helps him, and writes a plan.
await as("senco@central.example", async (p) => {
  await p.getByRole("link", { name: "SEND", exact: true }).click();
  await p.getByRole("heading", { name: "SEND register" }).waitFor();
  await p.getByText("Nobody on the register").waitFor();
  await p.getByLabel("Child", { exact: true }).fill("Uchenna");
  await p.getByRole("option", { name: /Uchenna Ibe/ }).click();
  await p.getByLabel("Main need").selectOption("specific_learning");
  await p.getByLabel("Stage").selectOption("school_support");
  await p.getByLabel("Background").fill("Reading age two years behind; letter reversals. Assessed by the State educational psychologist in October.");
  await p.getByRole("button", { name: "Add to the register" }).click();
  await p.getByRole("heading", { name: "Uchenna Ibe" }).waitFor();

  await p.getByLabel("Kind of adjustment").selectOption("seating");
  await p.getByLabel("What the teacher should do").fill("Seat Uchenna near the board and give him printed notes.");
  await p.getByRole("button", { name: "Add the adjustment" }).click();
  await p.getByText("Seat Uchenna near the board and give him printed notes.").first().waitFor();

  await p.getByLabel("Arrangement", { exact: true }).selectOption("extra_time");
  await p.getByLabel("Extra time (%)").fill("25");
  await p.getByLabel("Evidence").fill("Reading age 7; assessed in October.");
  await p.getByRole("button", { name: "Add the arrangement" }).click();
  await p.getByText("Extra time (25%)").waitFor();

  await p.getByLabel("Specialist", { exact: true }).selectOption("educational_psychologist");
  await p.getByLabel("Name or service").fill("Mrs Okonkwo, State psychology service");
  await p.getByRole("button", { name: "Add the specialist" }).click();
  await p.getByText("Mrs Okonkwo, State psychology service").waitFor();

  await p.getByRole("button", { name: "Write a new plan" }).click();
  await p.getByLabel("Outcome 1").fill("Reads a Primary 2 book aloud with support");
  await p.getByLabel("Outcome 2").fill("Copies from the board with fewer than three errors");
  await p.getByLabel("Provision").fill("Daily reading with the teaching assistant, 20 minutes; phonics group twice a week.");
  await p.getByRole("button", { name: "Save as a draft" }).click();
  await p.getByText("Draft", { exact: true }).waitFor();
  await p.getByRole("button", { name: "Send to the head" }).click();
  await p.getByText("With the head", { exact: true }).waitFor();
  await shot(p, "senco-writes-the-profile-and-plan");
});

// 2. Ada sees what to do for Uchenna; not his needs.
await as("teacher@central.example", async (p) => {
  await p.getByRole("link", { name: "Adjustments", exact: true }).click();
  await p.getByRole("heading", { name: "Uchenna Ibe" }).waitFor();
  await p.getByText("Seat Uchenna near the board and give him printed notes.").waitFor();
  await p.getByText("Extra time (25%)").waitFor();
  assert.equal(await p.getByText(/dyslexia|Specific learning/).count(), 0);
  assert.equal(await p.getByRole("link", { name: "SEND", exact: true }).count(), 0);
  await shot(p, "teacher-sees-adjustments-only");
});

// 3. The head approves the plan, then reads the profile for a stated reason.
await as("head@central.example", async (p) => {
  await p.getByRole("link", { name: "SEND", exact: true }).click();
  await p.getByRole("link", { name: "Plans to approve" }).click();
  await p.getByRole("link", { name: /Uchenna Ibe/ }).click();
  await p.getByText("You are reading this profile to decide the plan. The reading is logged.").waitFor();
  await p.getByLabel("Note").fill("Agreed. Review before the end of term.");
  await shot(p, "head-decides-the-plan");
  await p.getByRole("button", { name: "Approve" }).click();
  await p.getByText("Nothing waiting").waitFor();

  await p.getByRole("link", { name: "SEND", exact: true }).click();
  await p.getByRole("link", { name: "Uchenna Ibe" }).click();
  await p.getByRole("heading", { name: "Why do you need this profile?" }).waitFor();
  await p.getByLabel("Reason").fill("Meeting Uchenna's mother this afternoon about his reading.");
  await p.getByRole("button", { name: "Open the profile" }).click();
  await p.getByText("You are reading this profile for a stated reason. The reading is logged.").waitFor();
  await p.getByText("Active", { exact: true }).waitFor();
  await shot(p, "head-reads-for-a-reason");
});

// 4. The SENCO records the first review and sees who has read the profile.
await as("senco@central.example", async (p) => {
  await p.getByRole("link", { name: "SEND", exact: true }).click();
  await p.getByRole("link", { name: "Uchenna Ibe" }).click();
  await p.getByRole("button", { name: "Record a review" }).click();
  await p.getByLabel("Next review by").fill(inWeeks(8));
  await p.getByLabel("What the parents said").fill("Mother says he reads to his sister at home now.");
  await p.getByLabel("Staff notes").fill("Ask about a hearing check at the next review.");
  await p.getByRole("button", { name: "Save the review" }).click();
  await p.getByText("Mother says he reads to his sister at home now.").waitFor();
  await p.getByText("Meeting Uchenna's mother this afternoon about his reading.").waitFor();
  await shot(p, "senco-records-a-review-and-reads-the-access-log");
});

// 5. Uchenna's parent reads the plan on a phone.
await as(
  "parent.ibe@example.com",
  async (p) => {
    await p.getByRole("link", { name: "Support", exact: true }).click();
    await p.getByRole("heading", { name: "Uchenna Ibe" }).waitFor();
    await p.getByText("Reads a Primary 2 book aloud with support").first().waitFor();
    assert.equal(await p.getByText("Ask about a hearing check").count(), 0);
    await shot(p, "parent-reads-the-plan");
  },
  { width: 390, height: 844 },
);

// 6. The dashboard: one child is fewer than five, so no number is shown.
await as("head@central.example", async (p) => {
  await p.getByRole("link", { name: "Monitoring" }).click();
  const send = p.getByRole("region", { name: "Special educational needs" });
  await send.waitFor();
  await send.getByText("Fewer than 5").first().waitFor();
  await send.getByText("Fewer than 5 on school support").waitFor();
  await send.scrollIntoViewIfNeeded();
  await shot(p, "dashboard-suppresses-small-numbers");
});

await browser.close();
assert.deepEqual(errors, []);
console.log(`send walk-through passed (${step} screenshots in ${SHOTS})`);
