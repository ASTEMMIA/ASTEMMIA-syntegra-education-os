// School set-up (ADR-068). The secondary school's head adds the school's own fields (a House,
// and Allergies kept by the office), renames "Class" to "Form" and issues a read-only API key,
// which reads the roll, is refused staff, and stops when revoked. The registrar records Kene's
// house and allergies. Mrs Eze sees his house but not his allergies, saves a list of the Blue
// house and downloads it as CSV, and reads the menu in Hausa; the list fits a phone.
//   BASE=http://127.0.0.1:8077 SHOTS=/tmp/shots node web/e2e/school-setup.e2e.mjs
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
import assert from "node:assert/strict";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const BASE = process.env.BASE ?? "http://127.0.0.1:8077";
const SHOTS = process.env.SHOTS ?? "/tmp/school-setup-shots";
mkdirSync(SHOTS, { recursive: true });
const browser = await chromium.launch();
const PHONE = { width: Number(process.env.PHONE_WIDTH ?? 390), height: 844 };
const errors = [];
let step = 0;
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

// 1. The head adds the school's own fields, renames "Class" to "Form" and issues an API key.
await as("head@secondary.example", async (p) => {
  await p.getByRole("link", { name: "School set-up" }).click();
  const add = p.getByRole("form", { name: "Add a field" });
  await add.getByLabel("Field name").fill("House");
  await add.getByLabel("Kind").selectOption("choice");
  await add.getByLabel("Choices").fill("Red\nBlue\nGreen");
  await add.getByRole("button", { name: "Add the field" }).click();
  await p.getByRole("cell", { name: "House", exact: true }).waitFor();
  await add.getByLabel("Field name").fill("Allergies");
  await add.getByLabel("Kind").selectOption("text");
  await add.getByLabel(/Sensitive/).check();
  await add.getByRole("button", { name: "Add the field" }).click();
  await p.getByRole("cell", { name: "Allergies", exact: true }).waitFor();
  await shot(p, "head-adds-the-schools-fields");
  await p.getByRole("tab", { name: "Terminology" }).click();
  await p.getByLabel("Class", { exact: true }).fill("Form");
  await p.getByRole("button", { name: "Save the words" }).click();
  await p.getByText("Saved.").waitFor();
  await shot(p, "head-sets-the-schools-words");
  await p.getByRole("tab", { name: "API keys" }).click();
  const issue = p.getByRole("form", { name: "Issue a key" });
  await issue.getByLabel("The system that will use it").fill("School website");
  await issue.getByRole("button", { name: "Issue the key" }).click();
  const key = await p.getByLabel("The new key").textContent();
  assert.match(key, /^sk_[0-9a-f]{12}_/);
  await shot(p, "head-issues-a-read-only-key");
  const roll = await p.request.get(`${BASE}/v1/integration/learners`, { headers: { "X-Api-Key": key } });
  assert.equal(roll.status(), 200);
  assert.ok((await roll.json()).count >= 2, "the key reads the school's roll");
  const staff = await p.request.get(`${BASE}/v1/integration/staff`, { headers: { "X-Api-Key": key } });
  assert.equal(staff.status(), 403, "the key reads only what it names");
  await p.getByRole("button", { name: "I have copied it" }).click();
  await p.getByRole("button", { name: "Revoke School website" }).click();
  await p.getByRole("cell", { name: "Revoked" }).waitFor();
  const after = await p.request.get(`${BASE}/v1/integration/learners`, { headers: { "X-Api-Key": key } });
  assert.equal(after.status(), 401, "a revoked key stops at once");
});

// 2. The registrar records Kene's house and allergies; the school's word for class shows.
await as("registrar@secondary.example", async (p) => {
  await p.getByRole("link", { name: "Learners", exact: true }).click();
  await p.getByLabel("Find a learner").fill("Obi");
  await p.getByRole("button", { name: "Find" }).click();
  await p.getByRole("columnheader", { name: "Form" }).waitFor();
  await p.getByRole("link", { name: /Kene/ }).first().click();
  const panel = p.getByRole("region", { name: "School fields" });
  await panel.getByRole("button", { name: "Change" }).click();
  await panel.getByLabel("House").selectOption("Blue");
  await panel.getByLabel("Allergies").fill("Peanuts");
  await panel.getByRole("button", { name: "Save" }).click();
  await panel.getByText("Peanuts").waitFor();
  await shot(p, "registrar-records-the-school-fields");
});

// 3. Mrs Eze sees the house but not the sensitive field, saves a list of the Blue house and
//    downloads it, and reads the menu in Hausa; the list fits a phone.
await as("uju@secondary.example", async (p) => {
  await p.getByRole("link", { name: "Lists", exact: true }).click();
  await p.getByRole("button", { name: "New list" }).click();
  const form = p.getByRole("form", { name: "New list" });
  await form.getByLabel("List name").fill("Blue house");
  await form.getByLabel("School field").selectOption({ label: "House" });
  await form.getByLabel("House is").selectOption("Blue");
  await form.getByRole("button", { name: "Save the list" }).click();
  await p.waitForURL(/\/lists\/[0-9a-f-]{36}$/);
  const listUrl = p.url();
  await p.getByRole("link", { name: /Obi, Kene/ }).waitFor();
  const [dl] = await Promise.all([p.waitForEvent("download"), p.getByRole("button", { name: "Download CSV" }).click()]);
  assert.equal(dl.suggestedFilename(), "Blue house.csv");
  await shot(p, "teacher-saves-a-list-of-the-blue-house");
  await p.getByRole("link", { name: /Obi, Kene/ }).click();
  const panel = p.getByRole("region", { name: "School fields" });
  await panel.getByText("Blue").waitFor();
  assert.equal(await panel.getByText("Allergies").count(), 0, "sensitive fields are the office's");
  assert.equal(await panel.getByRole("button", { name: "Change" }).count(), 0, "teachers do not change them");
  await p.getByLabel("Language").selectOption("ha");
  await p.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Saƙonni" }).waitFor();
  assert.equal(await p.evaluate(() => document.documentElement.lang), "ha");
  await shot(p, "teacher-reads-the-menu-in-hausa");
  await p.getByLabel("Harshe").selectOption("en");
  await p.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Messages" }).waitFor();
  await p.setViewportSize(PHONE);
  await p.goto(listUrl);
  await p.getByRole("link", { name: /Obi, Kene/ }).waitFor();
  await fits(p, "the list at phone width");
  await shot(p, "phone-the-list");
});

await browser.close();
assert.deepEqual(errors, [], "no page errors");
console.log(`school set-up walk-through passed; screenshots in ${SHOTS}`);
