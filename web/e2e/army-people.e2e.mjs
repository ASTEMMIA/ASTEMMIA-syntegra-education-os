// Army education for the Army's own people (ADR-051), in the browser, on the demonstration data:
// the Depot school's registrar sees the wards of personnel; an Education Corps officer verifies a
// pending ward and records an NAEC course result; the Directorate's deputy approves a ward's fee
// concession (the director proposed it: four eyes); the director opens the posting order; the
// receiving school's head sees the ward coming after the posting, with its reason; the College of
// Education's registrar admits a student; and a parent sees their own child's Army sponsor.
// Every page must load without an error, and each step is photographed.
//   BASE=http://127.0.0.1:8077 SHOTS=/tmp/shots node web/e2e/army-people.e2e.mjs
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
import assert from "node:assert/strict";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const BASE = process.env.BASE ?? "http://127.0.0.1:8077";
const SHOTS = process.env.SHOTS ?? "/tmp/army-people-shots";
mkdirSync(SHOTS, { recursive: true });
const browser = await chromium.launch();
const errors = [];
let shot = 0;

async function settle(p) {
  await p.waitForLoadState("networkidle").catch(() => {});
  await p.locator(".loading").first().waitFor({ state: "detached", timeout: 15000 }).catch(() => {});
  await p.waitForTimeout(150);
}

async function snap(p, name) {
  shot += 1;
  await p.screenshot({ path: `${SHOTS}/${String(shot).padStart(2, "0")}-${name}.png`, fullPage: true });
}

async function as(login, fn) {
  const ctx = await browser.newContext({ viewport: { width: 1360, height: 900 } });
  const p = await ctx.newPage();
  p.on("pageerror", (e) => errors.push(`${login}: ${e.message}`));
  p.on("console", (m) => m.type() === "error" && !/status of (401|403|404|409|422)/.test(m.text()) && errors.push(`${login}: ${m.text()}`));
  try {
    await p.goto(`${BASE}/app/`);
    await p.getByLabel("Organisation code").fill("NG-ARMY");
    await p.getByLabel("Login (development sign-in)").fill(login);
    await p.getByRole("button", { name: "Sign in", exact: true }).click();
    await p.getByRole("button", { name: "Sign out" }).waitFor();
    await settle(p);
    await fn(p);
    const alerts = await p.locator(".note-error").allInnerTexts();
    if (alerts.length) errors.push(`${login}: ${alerts.join(" | ")}`);
  } catch (e) {
    await p.screenshot({ path: `${SHOTS}/FAILED-${login.replace(/[^a-z0-9]+/g, "-")}.png`, fullPage: true }).catch(() => {});
    throw e;
  } finally {
    await ctx.close();
  }
}

const nav = (p, name) => p.getByRole("navigation", { name: "Main" }).getByRole("link", { name, exact: true }).click();

// 1. The Depot school's registrar sees the school's wards, with each sponsor's Army number and service.
await as("registrar.depot@army.example", async (p) => {
  await nav(p, "Wards of personnel");
  await settle(p);
  await p.getByRole("heading", { name: "Wards of personnel" }).waitFor();
  const rows = p.getByRole("region", { name: "Wards" }).locator("tbody tr");
  assert.equal(await rows.count(), 5);
  assert.match(await p.getByRole("region", { name: "Wards" }).innerText(), /DEMO\/NA\/0004[\s\S]*Deceased \(killed in service\)/);
  await p.getByText("Demonstration data").first().waitFor();
  await snap(p, "registrar-wards");
});

// 2. An Education Corps officer verifies the pending ward, then records a course result.
await as("eco.naec@army.example", async (p) => {
  await nav(p, "Wards of personnel");
  await settle(p);
  await p.getByLabel("Status").selectOption("pending");
  await settle(p);
  await p.locator("tr", { hasText: "Aisha Demo-Bello" }).getByRole("link").first().click();
  await settle(p);
  await snap(p, "eco-pending-ward");
  await p.getByRole("button", { name: "Verify the ward" }).click();
  await settle(p);
  await p.getByRole("region", { name: "Ward" }).locator(".status", { hasText: "Verified" }).waitFor();
  assert.match(await p.getByRole("region", { name: "Trail" }).innerText(), /verified by Education Corps officer/);
  await snap(p, "eco-verified-ward");
  await nav(p, "NAEC courses");
  await settle(p);
  await p.getByRole("region", { name: "Catalogue" }).getByText("Army Education Young Officers' Course").waitFor();
  await snap(p, "eco-courses");
  await p.getByRole("region", { name: "Sittings" }).getByRole("link", { name: "2027/1" }).click();
  await settle(p);
  await p.getByLabel("Score for Chidi Demo-Eze").fill("68");
  await p.getByRole("button", { name: "Record" }).click();
  await settle(p);
  await p.getByRole("region", { name: "Students" }).getByText("Passed").waitFor();
  await p.getByRole("button", { name: "Close the sitting" }).click();
  await settle(p);
  await p.getByRole("region", { name: "Students" }).getByText("Closed").waitFor();
  await snap(p, "eco-sitting-closed");
});

// 3. The Directorate's deputy approves the concession the director proposed (four eyes).
await as("deputy.dcss@army.example", async (p) => {
  await nav(p, "Wards of personnel");
  await settle(p);
  await p.getByRole("region", { name: "Fee concessions" }).getByText("Children of personnel killed in service: no fees").waitFor();
  await p.locator("tr", { hasText: "Musa Demo-Ibrahim" }).getByRole("link").first().click();
  await settle(p);
  await p.getByRole("button", { name: "Approve the concession" }).click();
  await settle(p);
  await p.getByRole("region", { name: "Fee concession" }).getByText("in the fees module").waitFor();
  assert.match(await p.getByRole("region", { name: "Trail" }).innerText(), /concession approved by Deputy Director/);
  await snap(p, "deputy-concession-approved");
});

// 4. The director opens the posting order and the ward's transfer it started.
await as("director.dcss@army.example", async (p) => {
  await nav(p, "Postings");
  await settle(p);
  await p.getByRole("link", { name: "DEMO/MS/2026/014" }).click();
  await settle(p);
  const wards = await p.getByRole("region", { name: "Wards" }).innerText();
  assert.match(wards, /Command Children School, Mokola Barracks, Ibadan/);
  assert.match(wards, /Requested/);
  await snap(p, "director-posting");
});

// 5. The receiving school's head sees the ward coming, with the posting's reason.
await as("head.ccs-mokola@army.example", async (p) => {
  await nav(p, "Wards of personnel");
  await settle(p);
  const coming = p.getByRole("region", { name: "Transfers from postings" });
  await coming.waitFor();
  assert.match(await coming.innerText(), /DEMO\/MS\/2026\/014[\s\S]*Posted to 2 Division Headquarters/);
  await snap(p, "receiving-head");
});

// 6. The College of Education's registrar admits a student to an open intake.
await as("registrar.nacoe@army.example", async (p) => {
  await nav(p, "NACOE");
  await settle(p);
  const students = p.getByRole("region", { name: "Students" }).locator("tbody tr");
  await students.nth(4).waitFor();
  assert.equal(await students.count(), 5);
  await p.getByRole("region", { name: "Programmes" }).getByText("Tai Solarin University of Education").first().waitFor();
  const admit = p.getByRole("region", { name: "Admit a student" });
  await admit.getByLabel("Intake").selectOption({ index: 1 });
  await admit.getByLabel("Given name").fill("Halima");
  await admit.getByLabel("Family name").fill("Demo-Sani");
  await admit.getByLabel("Date of birth").fill("2003-05-14");
  await admit.getByLabel("Next of kin", { exact: true }).fill("Sani Demo-Sani");
  await admit.getByLabel("Next of kin's phone").fill("+2348039990001");
  await admit.getByRole("button", { name: "Admit" }).click();
  await settle(p);
  await p.getByRole("region", { name: "Students" }).getByText("Halima Demo-Sani").waitFor();
  assert.equal(await students.count(), 6);
  await snap(p, "nacoe-admitted");
});

// 7. A parent sees only their own child's Army sponsor.
await as("parent1.depot@example.com", async (p) => {
  await nav(p, "Army sponsor");
  await settle(p);
  const rows = p.getByRole("region", { name: "Wards" }).locator("tbody tr");
  assert.equal(await rows.count(), 1);
  assert.match(await rows.first().innerText(), /Tunde Demo-Adeyemi/);
  await snap(p, "parent-sponsor");
});

await browser.close();
assert.deepEqual(errors, []);
console.log(`army-people: ${shot} screens in ${SHOTS}`);
