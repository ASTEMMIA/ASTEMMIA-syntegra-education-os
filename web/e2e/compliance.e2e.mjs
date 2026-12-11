// Curriculum compliance (ADR-052): the head sees every class measured against its curriculum,
// opens Primary 4A's gaps and keeps a snapshot; the State officer keeps the State's snapshot and
// follows it down to a school, and sees it on the monitoring dashboard; a parent opens a child's
// learning profile from the whole record, on a phone; the Army dashboard carries each school's
// compliance from the nightly snapshot.
// Runs after the other Abia walk-throughs (lesson registers, plans and results already taken).
//   BASE=http://127.0.0.1:8077 SHOTS=/tmp/shots node web/e2e/compliance.e2e.mjs
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
import assert from "node:assert/strict";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const BASE = process.env.BASE ?? "http://127.0.0.1:8077";
const SHOTS = process.env.SHOTS ?? "/tmp/compliance-shots";
const PHONE = { width: 390, height: 844 };
mkdirSync(SHOTS, { recursive: true });
const browser = await chromium.launch();
const errors = [];
let step = 0;

async function as(login, fn, { viewport = { width: 1360, height: 900 }, org = "NG-AB" } = {}) {
  const ctx = await browser.newContext({ viewport });
  const p = await ctx.newPage();
  p.on("pageerror", (e) => errors.push(`${login}: ${e.message}`));
  p.on("console", (m) => m.type() === "error" && !/status of (401|403|404|409|422)/.test(m.text()) && errors.push(`${login}: ${m.text()}`));
  await p.goto(`${BASE}/app/`);
  await p.getByLabel("Organisation code").fill(org);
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
async function noSidewaysScroll(p, what) {
  const overflow = await p.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  assert.ok(overflow <= 0, `${what}: no sideways scroll (${overflow}px)`);
}

// 1. The head: every class measured now, Primary 4A's gaps, and a snapshot for the trend.
await as("head@central.example", async (p) => {
  await p.getByRole("link", { name: "Curriculum compliance" }).click();
  const classes = p.getByRole("region", { name: "Classes" });
  await classes.getByRole("link", { name: "Primary 4A" }).waitFor();
  await p.getByRole("region", { name: "Headline figures" }).getByText("Compliance score").waitFor();
  await p.getByRole("region", { name: "Snapshots" }).getByText(/No snapshots yet/).waitFor();
  await shot(p, "head-school");
  await classes.getByRole("link", { name: "Primary 4A" }).click();
  await p.getByRole("heading", { name: "Primary 4A" }).waitFor();
  const subjects = p.getByRole("region", { name: "Subjects" });
  await subjects.getByRole("cell", { name: /^Mathematics/ }).first().waitFor();
  const gaps = p.getByRole("region", { name: "Gaps" });
  await gaps.getByRole("columnheader", { name: "Severity" }).waitFor();
  assert.ok((await gaps.getByRole("row").count()) > 1, "the class has gaps to show");
  await shot(p, "head-class-gaps");
  await p.getByRole("link", { name: "All classes" }).click();
  await p.getByRole("button", { name: "Keep a snapshot now" }).click();
  await p.getByRole("region", { name: "Snapshots" }).getByRole("table", { name: "Trend" }).waitFor();
  await shot(p, "head-snapshot");
});

// 2. The State officer keeps the State's snapshot, follows it down to a school, and finds it on
//    the monitoring dashboard.
await as("dps@abia.example", async (p) => {
  await p.getByRole("link", { name: "Curriculum compliance" }).click();
  await p.getByRole("heading", { name: /Abia/ }).waitFor();
  await p.getByRole("button", { name: "Keep a snapshot now" }).click();
  const beneath = p.getByRole("region", { name: "Beneath this office" });
  await beneath.waitFor();
  await p.getByText(/Latest snapshot/).waitFor();
  await shot(p, "state-rollup");
  for (let level = 0; level < 6 && (await beneath.count()) > 0; level += 1) {
    const before = await p.getByRole("heading", { level: 1 }).textContent();
    await beneath.getByRole("button").first().click();
    await p.waitForFunction((t) => document.querySelector("h1")?.textContent !== t, before);
    await p.getByRole("region", { name: "Snapshots" }).waitFor();
  }
  await p.getByRole("region", { name: "Snapshots" }).getByRole("table", { name: "Trend" }).waitFor();
  await shot(p, "state-drills-down-to-a-school");
  await p.getByRole("button", { name: "Back to my office" }).click();
  await beneath.waitFor();
  await p.getByRole("link", { name: "Monitoring" }).click();
  const region = p.getByRole("region", { name: "Curriculum compliance" });
  await region.getByText("Compliance score").waitFor();
  await region.getByText("Topics covered").waitFor();
  await shot(p, "monitoring-dashboard");
});

// 3. Chiamaka's father opens her learning profile from her whole record, on his phone.
await as(
  "parent.okafor@example.com",
  async (p) => {
    await p.getByRole("link", { name: "Whole record" }).first().click();
    const section = p.getByRole("region", { name: "Learning profile" });
    await section.getByText(/Curriculum compliance \(ADR-052\)/).waitFor();
    await section.getByRole("link", { name: "Open the learning profile" }).click();
    await p.getByRole("heading", { name: "Learning profile" }).waitFor();
    await p.getByRole("region", { name: "To look at" }).waitFor();
    await p.getByText(/Decision support/).waitFor();
    await noSidewaysScroll(p, "the learning profile on a phone");
    await shot(p, "parent-learning-profile");
  },
  { viewport: PHONE },
);

// 4. The Army dashboard carries each school's compliance from the nightly snapshot.
await as(
  "commander.naec@army.example",
  async (p) => {
    await p.getByRole("link", { name: "Army dashboard" }).click();
    const tiles = p.getByRole("region", { name: "Headline figures" });
    await tiles.getByText("Curriculum compliance").waitFor();
    await tiles.getByText(/of due topics taught · latest snapshot/).waitFor();
    await p.getByRole("region", { name: "Every school" }).getByRole("columnheader", { name: "Curriculum" }).waitFor();
    await shot(p, "army-dashboard-compliance");
  },
  { org: "NG-ARMY" },
);

await browser.close();
assert.deepEqual(errors, [], `browser errors:\n${errors.join("\n")}`);
console.log(`compliance walk-through passed: ${step} screenshots in ${SHOTS}`);
