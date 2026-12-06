// Learner 360 (ADR-046): one record of a learner, put together from every part of the platform.
// The secondary school's registrar opens Ifeoma's whole record from her learner page and sees
// what is still missing; Chiamaka's father opens her whole record from My children on his phone;
// Ifeoma signs in with her own account and sees My record, with how the portal found it.
//   BASE=http://127.0.0.1:8077 SHOTS=/tmp/shots node web/e2e/learner360.e2e.mjs
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
import assert from "node:assert/strict";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const BASE = process.env.BASE ?? "http://127.0.0.1:8077";
const SHOTS = process.env.SHOTS ?? "/tmp/learner360-shots";
mkdirSync(SHOTS, { recursive: true });
const browser = await chromium.launch();
const errors = [];
let step = 0;
const PHONE = { width: 390, height: 844 };

async function as(login, fn, viewport = { width: 1360, height: 900 }) {
  const ctx = await browser.newContext({ viewport });
  const p = await ctx.newPage();
  p.on("pageerror", (e) => errors.push(e.message));
  p.on("console", (m) => m.type() === "error" && !/status of (401|403|404|409|422)/.test(m.text()) && errors.push(m.text()));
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

// 1. The registrar opens Ifeoma's whole record: what the school holds, from where, and what is
//    missing. SEND and safeguarding are not opened from here.
await as("registrar@secondary.example", async (p) => {
  await p.getByRole("link", { name: "Learners" }).click();
  await p.getByLabel("Find a learner").fill("Obi");
  await p.getByRole("button", { name: "Find" }).click();
  await p.getByRole("link", { name: /Ifeoma/ }).click();
  await p.getByRole("link", { name: "Learner 360 record" }).click();
  await p.getByRole("heading", { name: "Is the record complete?" }).waitFor();
  const done = p.getByRole("region", { name: "Is the record complete" });
  await done.getByText("✗ Enrolled and placed in a class").waitFor();
  await done.getByText("✓ The learner's own account (JSS 1 and above)").waitFor();
  await p.getByText("Own account", { exact: true }).waitFor();
  const send = p.getByRole("region", { name: "Support (SEND)" });
  await send.getByText(/special category information/).waitFor();
  await p.getByRole("region", { name: "Safeguarding" }).getByText(/never shown here/).waitFor();
  await p.getByRole("region", { name: "Fees" }).getByText(/for the bursary and the head/).waitFor();
  await p.getByRole("region", { name: "Schools and classes" }).getByText(/JSS 1 · active/).waitFor();
  await shot(p, "registrar-opens-the-whole-record");
});

// 2. Chiamaka's father opens her whole record from My children, on his phone.
await as(
  "parent.okafor@example.com",
  async (p) => {
    await p.getByRole("link", { name: "Whole record" }).first().click();
    await p.getByRole("heading", { name: /Chiamaka/ }).waitFor();
    await p.getByRole("region", { name: "This term" }).waitFor();
    assert.equal(await p.getByRole("heading", { name: "Is the record complete?" }).count(), 0, "no school checklist for a parent");
    await p.getByRole("region", { name: "Fees" }).waitFor();
    await shot(p, "parent-opens-a-childs-whole-record");
  },
  PHONE,
);

// 3. Ifeoma signs in with her own account: My record, and how the portal found it.
await as(
  "ifeoma@example.org",
  async (p) => {
    await p.getByRole("link", { name: "My record" }).click();
    await p.getByRole("heading", { name: "My record" }).waitFor();
    await p.getByText("How we found your record").click();
    await p.getByText("Role:").waitFor();
    await p.getByText(/The learner record of that person:\s*Ifeoma Obi/).waitFor();
    await p.getByText(/Enrolled now at:.*JSS 1/).waitFor();
    await p.getByRole("region", { name: "Fees" }).getByText(/for the family and the bursary/).waitFor();
    await shot(p, "student-sees-my-record-and-how-it-was-found");
  },
  PHONE,
);

await browser.close();
assert.deepEqual(errors, [], `browser errors:\n${errors.join("\n")}`);
console.log(`learner 360 walk-through passed: ${step} screenshots in ${SHOTS}`);
