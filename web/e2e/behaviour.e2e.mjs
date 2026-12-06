// Behaviour, wellbeing checks and interventions (ADR-042): Ada rewards Ngozi and records three
// incidents in a week, which brings Ngozi to the school's attention; the pastoral lead sets a
// detention and starts an intervention measured by points against, then records a session and a
// review; the head suspends Chiamaka and her parent sees it; Ifeoma checks in from her own account
// and asks to talk; the secondary school's pastoral lead follows it up; the head's dashboard shows
// the counts.
//   BASE=http://127.0.0.1:8077 SHOTS=/tmp/shots node web/e2e/behaviour.e2e.mjs
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
import assert from "node:assert/strict";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const BASE = process.env.BASE ?? "http://127.0.0.1:8077";
const SHOTS = process.env.SHOTS ?? "/tmp/behaviour-shots";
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
async function record(p, kind, category, points, said) {
  await p.getByLabel(kind === "positive" ? "Reward" : "Incident", { exact: true }).check();
  await p.getByLabel("What for").selectOption(category);
  await p.getByLabel("Points", { exact: true }).selectOption(String(points));
  await p.getByRole("button", { name: "Record", exact: true }).click();
  await p.getByRole("status").getByText(said).waitFor();
}

// 1. Ada, Primary 4A's class teacher, rewards Ngozi, then records three incidents this week.
await as("teacher@central.example", async (p) => {
  assert.equal(await p.getByRole("link", { name: "Wellbeing", exact: true }).count(), 0);
  await p.getByRole("link", { name: "Behaviour", exact: true }).click();
  await p.getByRole("heading", { name: "Record behaviour" }).waitFor();
  for (const [kind, category, points, said] of [
    ["positive", "effort", 3, "+3 effort recorded for Ngozi Amadi."],
    ["negative", "disruption", 1, "−1 disrupting learning recorded for Ngozi Amadi."],
    ["negative", "homework", 1, "−1 homework not done recorded for Ngozi Amadi."],
    ["negative", "lateness", 1, "−1 lateness recorded for Ngozi Amadi."],
  ]) {
    await p.getByLabel("Class", { exact: true }).selectOption({ label: "Primary 4A" });
    await p.getByLabel("Child", { exact: true }).selectOption({ label: "Amadi, Ngozi" });
    await p.getByText("For Ngozi Amadi", { exact: true }).waitFor();
    await record(p, kind, category, points, said);
  }
  await p.getByRole("heading", { name: "Learners to talk to" }).waitFor();
  await p.getByText("3 incidents").waitFor();
  await shot(p, "teacher-records-behaviour");
});

// 2. The pastoral lead is told; sets a detention and starts an intervention.
await as("pastoral@central.example", async (p) => {
  await p.getByRole("link", { name: /Notifications/ }).click();
  await p.getByText("Ngozi Amadi has had 3 behaviour incidents this week").waitFor();
  await p.getByRole("link", { name: "Behaviour", exact: true }).click();
  await p.getByRole("link", { name: "Ngozi Amadi" }).first().click();
  await p.getByRole("heading", { name: "Ngozi Amadi" }).waitFor();
  await p.getByLabel("Sanction", { exact: true }).selectOption("detention");
  await p.getByLabel("Minutes").fill("30");
  await p.getByLabel("Reason", { exact: true }).fill("Three incidents this week");
  await p.getByRole("button", { name: "Set", exact: true }).click();
  await p.getByText(/30-minute detention on/).first().waitFor();
  await p.getByRole("button", { name: "Start an intervention" }).click();
  await p.getByLabel("Area").selectOption("behaviour");
  await p.getByLabel("Measured by").selectOption("negative_points");
  await p.getByLabel("Aim for").fill("0");
  await p.getByLabel("Why", { exact: true }).fill("Three incidents in a week");
  await p.getByLabel("The plan").fill("Daily check-in with the pastoral lead; a seat near the front.");
  await p.getByRole("button", { name: "Start", exact: true }).click();
  await p.getByRole("link", { name: "Open it" }).waitFor();
  await shot(p, "pastoral-lead-learner-page");
  await p.getByRole("link", { name: "Open it" }).click();
  await p.getByRole("heading", { name: "The plan" }).waitFor();
  await p.getByLabel("Notes").fill("Morning check-in; Ngozi says the class is noisy.");
  await p.getByRole("button", { name: "Add", exact: true }).click();
  await p.locator("li", { hasText: "Morning check-in; Ngozi says the class is noisy." }).waitFor();
  await p.getByLabel("What", { exact: true }).selectOption("review");
  await p.getByLabel("Notes").fill("First review: no incidents since the plan began.");
  await p.getByRole("button", { name: "Add", exact: true }).click();
  await p.locator("li", { hasText: "First review: no incidents" }).waitFor();
  await shot(p, "intervention-with-a-session-and-a-review");
  await p.getByRole("link", { name: "Wellbeing", exact: true }).click();
  await p.getByRole("heading", { name: "Interventions", exact: true }).waitFor();
  await p.getByRole("cell", { name: "Ngozi Amadi" }).waitFor();
  await shot(p, "pastoral-lead-wellbeing-page");
});

// 3. The head records damage by Chiamaka and suspends her; her parent is told.
await as("head@central.example", async (p) => {
  await p.getByRole("link", { name: "Behaviour", exact: true }).click();
  await p.getByLabel("Child", { exact: true }).fill("Chiamaka");
  await p.getByRole("option", { name: /Chiamaka Okafor/ }).click();
  await record(p, "negative", "damage", 5, "−5 damage to property recorded for Chiamaka Okafor.");
  await p.getByRole("link", { name: "Chiamaka Okafor" }).first().click();
  await p.getByRole("heading", { name: "Chiamaka Okafor" }).waitFor();
  await p.getByLabel("Sanction", { exact: true }).selectOption("suspension");
  await p.getByLabel("School days").fill("2");
  await p.getByLabel("Reason", { exact: true }).fill("Broke a classroom window on purpose");
  await p.getByRole("button", { name: "Set", exact: true }).click();
  await p.getByText(/Suspension of 2 school days from/).first().waitFor();
  await p.getByText("parents told").first().waitFor();
  await shot(p, "head-suspends");
  await p.getByRole("link", { name: "Monitoring" }).click();
  await p.getByRole("heading", { name: "Behaviour and wellbeing" }).waitFor();
  await p.getByLabel("Behaviour and wellbeing").scrollIntoViewIfNeeded();
  await shot(p, "dashboard-counts");
});

// 4. Chiamaka's parent sees the suspension, with the reason.
await as("parent.okafor@example.com", async (p) => {
  await p.getByRole("link", { name: "Behaviour", exact: true }).click();
  await p.getByRole("heading", { name: "Chiamaka Okafor" }).waitFor();
  await p.getByText(/Suspension of 2 school days from/).waitFor();
  await p.getByText("Broke a classroom window on purpose").waitFor();
  await shot(p, "parent-sees-behaviour");
});

// 5. Ifeoma (JSS 1) checks in from her phone and asks to talk.
await as(
  "ifeoma@example.org",
  async (p) => {
    await p.getByRole("link", { name: "Behaviour and check-in" }).click();
    await p.getByRole("heading", { name: "How are you today?" }).waitFor();
    await p.getByLabel("Low", { exact: true }).check();
    await p.getByLabel("I would like to talk to someone").check();
    await p.getByRole("button", { name: "Check in" }).click();
    await p.getByText("Someone from the pastoral team will find you today.").waitFor();
    await shot(p, "learner-checks-in");
  },
  { width: 390, height: 844 },
);

// 6. The secondary school's pastoral lead follows it up.
await as("pastoral@secondary.example", async (p) => {
  await p.getByRole("link", { name: "Wellbeing", exact: true }).click();
  await p.getByRole("heading", { name: "Checks to follow up" }).waitFor();
  await p.getByText("Wants to talk").waitFor();
  await shot(p, "pastoral-lead-sees-the-check");
  await p.getByLabel("What you did").fill("Met Ifeoma at break; she is worried about exams.");
  await p.getByRole("button", { name: "Followed up" }).click();
  await p.getByText("Nobody waiting").waitFor();
});

await browser.close();
assert.deepEqual(errors, []);
console.log(`behaviour walk-through passed (${step} screenshots in ${SHOTS})`);
