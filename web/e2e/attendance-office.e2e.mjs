// Attendance, complete (ADR-064), at the demonstration school with twenty days of registers:
// the head reads today (missing registers, early leavers, the fire roll), chases and resolves
// an absence with no reason, reviews persistent absence and its interventions, reads the
// analytics, the trips and fixtures, sets the school day and adds a code; the State's officer
// reads the attendance return. Desktop and phone.
//   BASE=http://127.0.0.1:8077 SHOTS=/tmp/shots node web/e2e/attendance-office.e2e.mjs
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
import assert from "node:assert/strict";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const BASE = process.env.BASE ?? "http://127.0.0.1:8077";
const SHOTS = process.env.SHOTS ?? "/tmp/attendance-office-shots";
mkdirSync(SHOTS, { recursive: true });
const browser = await chromium.launch();
const errors = [];
let step = 0;
const PHONE = { width: 390, height: 844 };
const DESKTOP = { width: 1360, height: 900 };

async function as(login, fn, viewport = DESKTOP) {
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
    await p.goto(`${BASE}/app/attendance-office`);
    await p.getByRole("heading", { name: "Attendance office", exact: true }).waitFor();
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
const tab = (p, name) => p.getByRole("tab", { name }).click();

for (const [vp, suffix] of [
  [DESKTOP, ""],
  [PHONE, "-phone"],
]) {
  await as(
    "admissions@demo.example",
    async (p) => {
      // Today: the early leaver the demonstration recorded, and the fire roll.
      await p.getByRole("region", { name: "Early leavers" }).getByText("Dental appointment").waitFor();
      await p.getByRole("button", { name: "Show the roll now" }).click();
      await p.getByText(/learners and \d+ staff should be on site/).waitFor();
      await shot(p, `today${suffix}`);
      // Follow-up: chase, call, resolve with a reason.
      await tab(p, "Follow-up");
      const cards = p.getByRole("region", { name: /^Follow-up / });
      await cards.first().waitFor();
      if (!suffix) {
        const first = cards.first();
        const who = (await first.getAttribute("aria-label")).replace("Follow-up ", "");
        await first.getByLabel("What happened").fill("Rang the mother: fever since Monday");
        await first.getByRole("button", { name: "Record the call" }).click();
        await p.getByRole("region", { name: `Follow-up ${who}` }).getByText(/1 contact\b/).waitFor();
        const again = p.getByRole("region", { name: `Follow-up ${who}` });
        await again.getByLabel("Reason code").selectOption("I");
        await again.getByRole("button", { name: "Reason received" }).click();
        await p.getByRole("region", { name: `Follow-up ${who}` }).waitFor({ state: "detached" });
      }
      await shot(p, `follow-up${suffix}`);
      await tab(p, "Persistent absence");
      await p.getByRole("heading", { name: "Interventions under way" }).waitFor();
      await shot(p, `persistent-absence${suffix}`);
      await tab(p, "Analytics");
      const an = p.getByLabel("Attendance analytics");
      await an.getByRole("list", { name: "Attendance by class" }).waitFor();
      await an.getByText("Demonstration data").first().waitFor();
      await shot(p, `analytics${suffix}`);
      await tab(p, "Trips and fixtures");
      await p.getByRole("region", { name: "DEMO Inter-school football, Umuahia" }).waitFor();
      await shot(p, `trips${suffix}`);
      await tab(p, "School day and codes");
      await p.getByRole("region", { name: "Attendance codes" }).getByText("Medical or dental appointment").waitFor();
      if (!suffix) {
        const codes = p.getByRole("region", { name: "Attendance codes" });
        await codes.getByLabel("Code").fill("W");
        await codes.getByLabel("Meaning", { exact: true }).fill("Work experience");
        await codes.getByLabel("Counts as").selectOption("off_site");
        await codes.getByRole("button", { name: "Save the code" }).click();
        await codes.getByText("Work experience · Off site (counted as present)").waitFor();
        const day = p.getByRole("region", { name: "School day" });
        await day.getByLabel("am register closes").fill("08:20");
        await day.getByRole("button", { name: "Save the school day" }).click();
        await day.getByText("Default").waitFor({ state: "detached" });
      }
      await shot(p, `school-day${suffix}`);
    },
    vp,
  );
}

// The State's officer: the return for every school beneath the office.
await as("dps@abia.example", async (p) => {
  const ret = p.getByLabel("Attendance return");
  await ret.getByRole("cell", { name: "TEST Pilot Primary School" }).waitFor();
  const row = ret.getByRole("row").filter({ hasText: "TEST Pilot Primary School" });
  assert.match(await row.textContent(), /\d+(\.\d)?%/, "the demonstration school has a rate");
  await shot(p, "state-return");
});

await browser.close();
assert.deepEqual(errors, [], `browser errors:\n${errors.join("\n")}`);
console.log(`attendance office walk-through passed; ${step} screenshots in ${SHOTS}`);
