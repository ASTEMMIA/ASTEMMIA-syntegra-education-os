// Safeguarding (ADR-041): Ada reports a concern about Ngozi from her class and keeps only a
// receipt; the DSL is told, opens a case, adds to the chronology, records a referral and a decision
// to withhold from a parent; the head sees only that a case exists, opens it by break-glass with a
// reason; the DSL sees the opening in the log and reviews it.
//   BASE=http://127.0.0.1:8077 SHOTS=/tmp/shots node web/e2e/safeguarding.e2e.mjs
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
import assert from "node:assert/strict";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const BASE = process.env.BASE ?? "http://127.0.0.1:8077";
const SHOTS = process.env.SHOTS ?? "/tmp/safeguarding-shots";
mkdirSync(SHOTS, { recursive: true });
const browser = await chromium.launch();
const errors = [];
let step = 0;
const SAW = "Ngozi said she has not eaten since yesterday and is scared to go home.";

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

// 1. Ada reports a concern about a child in her class, and keeps only a receipt.
await as("teacher@central.example", async (p) => {
  assert.equal(await p.getByRole("link", { name: "Safeguarding", exact: true }).count(), 0);
  await p.getByRole("link", { name: "Report a concern" }).click();
  await p.getByRole("heading", { name: "Report a concern" }).waitFor();
  await p.getByLabel("Class", { exact: true }).selectOption({ label: "Primary 4A" });
  await p.getByLabel("Child", { exact: true }).selectOption({ label: "Amadi, Ngozi" });
  await p.getByText("About Ngozi Amadi").waitFor();
  await p.getByLabel("What kind of concern").selectOption("neglect");
  await p.getByLabel("What you saw or were told").fill(SAW);
  await p.getByLabel("The child may be in immediate danger").check();
  await shot(p, "teacher-reports-a-concern");
  await p.getByRole("button", { name: "Pass this on" }).click();
  await p.getByRole("heading", { name: "Concern passed on" }).waitFor();
  await p.getByText("You will not see it again").waitFor();
  await shot(p, "teacher-keeps-a-receipt");
});

// 2. The DSL is told, triages the concern into a case and works it.
await as("dsl@central.example", async (p) => {
  await p.getByRole("link", { name: /^Notifications/ }).click();
  await p.getByText("Safeguarding concern: a child may be in immediate danger").first().waitFor();
  await p.getByRole("link", { name: "Safeguarding", exact: true }).click();
  await p.getByRole("heading", { name: "Concerns to triage" }).waitFor();
  const card = p.getByRole("article", { name: "Concern about Ngozi Amadi" });
  await card.getByText(SAW).waitFor();
  await card.getByText("Immediate danger").waitFor();
  await shot(p, "dsl-concern-to-triage");
  await card.getByLabel("Decision").selectOption("open");
  await card.getByLabel("Risk").selectOption("high");
  await card.getByRole("button", { name: "Record decision" }).click();
  await p.getByText("No concerns waiting").waitFor();
  await p.getByRole("row").filter({ hasText: "Ngozi Amadi" }).getByRole("link").click();
  await p.getByRole("heading", { name: /^Case SG-/ }).waitFor();
  await p.getByText(`Concern (neglect, immediate danger): ${SAW}`).first().waitFor();
  await p.getByLabel("Kind").selectOption("contact");
  await p.getByLabel("What happened").fill("Phoned the aunt; she will collect Ngozi today.");
  await p.getByRole("button", { name: "Add entry" }).click();
  await p.getByText("Phoned the aunt; she will collect Ngozi today.").first().waitFor();
  await p.getByLabel("Office or person").fill("Abia Social Welfare, Aba");
  await p.getByRole("button", { name: "Record referral" }).click();
  await p.getByText("Referred to Abia Social Welfare, Aba (social welfare)").first().waitFor();
  const disc = p.getByRole("region", { name: "Disclosure decisions" }).or(p.locator("section", { has: p.getByRole("heading", { name: "Disclosure decisions" }) }));
  await disc.getByLabel("Who").fill("Ngozi's father");
  await disc.getByLabel("What was asked for or released").fill("The chronology");
  await disc.getByLabel("Reason").fill("Would place the child at risk");
  await disc.getByRole("button", { name: "Record decision" }).click();
  await p.getByText("Withheld to Ngozi's father: The chronology.", { exact: false }).first().waitFor();
  await shot(p, "dsl-case");
});

// 3. The head knows the case exists, and opens it only by break-glass.
await as("head@central.example", async (p) => {
  await p.getByRole("link", { name: "Safeguarding", exact: true }).click();
  const row = p.getByRole("row").filter({ hasText: "open it only by break-glass" });
  await row.getByText("Not shown").waitFor();
  await shot(p, "head-sees-a-case-exists");
  await row.getByRole("link").click();
  await p.getByRole("heading", { name: "This case is closed to you" }).waitFor();
  await p.getByLabel("Why you must open it now").fill("Social welfare officer at the gate asking for the plan now.");
  await shot(p, "head-break-glass");
  await p.getByRole("button", { name: "Open the case" }).click();
  await p.getByText("You opened this case by break-glass").waitFor();
  await p.getByText("Ngozi Amadi").first().waitFor();
  assert.equal(await p.getByRole("button", { name: "Add entry" }).count(), 0);
  await shot(p, "head-reads-the-case");
});

// 4. The DSL is told, sees the opening in the log, and reviews it.
await as("dsl@central.example", async (p) => {
  await p.getByRole("link", { name: /^Notifications/ }).click();
  await p.getByText(/Break-glass access to case SG-/).first().waitFor();
  await p.getByRole("link", { name: "Safeguarding", exact: true }).click();
  await p.getByRole("row").filter({ hasText: "Ngozi Amadi" }).getByRole("link").click();
  await p.getByRole("heading", { name: "Break-glass openings" }).waitFor();
  await p.getByText("To review within 24 hours").waitFor();
  await p.getByLabel("Your review").fill("Confirmed with the head and social welfare; justified.");
  await p.getByRole("button", { name: "Record review" }).click();
  await p.getByText("Confirmed with the head and social welfare; justified.").last().waitFor();
  await p.getByRole("heading", { name: "Who opened this case" }).waitFor();
  assert.ok((await p.getByText(/break-glass$/).count()) >= 1);
  await shot(p, "dsl-reviews-break-glass");
});

await browser.close();
assert.deepEqual(errors, []);
console.log(`safeguarding walk-through: ${step} screenshots in ${SHOTS}`);
