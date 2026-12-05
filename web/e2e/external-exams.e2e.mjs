// External examinations (ADR-036): the head opens a NECO common entrance (NCEE) series at Central
// School, its centre; enters Primary 6A's two pupils for every paper; closes the entries and
// downloads the entry list; imports the results file; Chiamaka's father sees her scores.
//   BASE=http://127.0.0.1:8077 SHOTS=/tmp/shots node web/e2e/external-exams.e2e.mjs
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
import assert from "node:assert/strict";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const BASE = process.env.BASE ?? "http://127.0.0.1:8077";
const SHOTS = process.env.SHOTS ?? "/tmp/external-exams-shots";
mkdirSync(SHOTS, { recursive: true });
const browser = await chromium.launch();
const errors = [];
let step = 0;
const YEAR = new Date().getFullYear() + 1;

async function as(login, fn) {
  const ctx = await browser.newContext({ viewport: { width: 1360, height: 900 }, acceptDownloads: true });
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

// 1. The head opens the series, enters the candidates, closes the entries and imports the results.
await as("head@central.example", async (p) => {
  await p.getByRole("link", { name: "External exams" }).click();
  await p.getByRole("heading", { name: "External examinations" }).waitFor();
  await p.getByRole("button", { name: "Open a series" }).click();
  const form = p.getByRole("form", { name: "New examination series" });
  await form.getByLabel("Examination").selectOption({ label: "NECO · National Common Entrance Examination (centre 2601001)" });
  await form.getByText(/Results: score out of 100\. 5 subjects\. For P5 or P6\./).waitFor();
  await form.getByLabel("Year").fill(String(YEAR));
  await form.getByLabel("Sitting").fill("Main");
  await shot(p, "new-series");
  await form.getByRole("button", { name: "Open series" }).click();
  await p.getByRole("link", { name: "NECO · National Common Entrance Examination" }).click();
  await p.getByRole("heading", { name: "National Common Entrance Examination" }).waitFor();

  const enter = p.getByRole("form", { name: "Enter candidates" });
  await enter.getByLabel("Class").selectOption({ label: "Primary 6A" });
  await enter.getByLabel(/Nnaji, Tobenna/).check();
  await enter.getByLabel(/Okafor, Chiamaka/).check();
  assert.ok(await enter.getByLabel("Verbal Aptitude").isChecked(), "every NCEE paper is taken");
  await enter.getByText("5 chosen.").waitFor();
  await enter.getByRole("button", { name: "Enter 2 candidates" }).click();
  await p.getByText("2 candidates entered.").waitFor();
  await p.getByRole("cell", { name: "2601001001" }).waitFor();
  await p.getByRole("cell", { name: "2601001002" }).waitFor();
  await shot(p, "entered");

  await p.getByRole("button", { name: "Close entries" }).click();
  await p.getByText("Entries closed. Download the entry list").waitFor();
  const [dl] = await Promise.all([p.waitForEvent("download"), p.getByRole("button", { name: "Download entry list" }).click()]);
  assert.equal(dl.suggestedFilename(), "entries.csv");

  const numbers = await p.getByRole("cell", { name: /^260100100[12]$/ }).allInnerTexts();
  const rows = numbers.flatMap((n, i) =>
    ["MTH", "ENG", "GP", "QA", "VA"].map((code, j) => `${n},${code},,${60 + 5 * i + j},`),
  );
  const results = p.getByRole("form", { name: "Import results" });
  await results.getByLabel("Results (CSV)").fill(["candidate_number,subject,grade,score,status", ...rows].join("\n"));
  await results.getByRole("button", { name: "Import results" }).click();
  await p.getByText("Results imported: 2 released, 0 withheld, 0 changed.").waitFor();
  await p.getByText(/^Total \d+ in 5 subjects$/).first().waitFor();
  await shot(p, "results");
});

// 2. Chiamaka's father is told, and sees her scores on "My children".
await as("parent.okafor@example.com", async (p) => {
  await p.getByRole("heading", { name: "My children" }).waitFor();
  const exams = p.getByRole("region", { name: "External examinations for Chiamaka" });
  await exams.getByText(`NECO National Common Entrance Examination, Main ${YEAR}`).waitFor();
  await exams.getByText(/^Total \d+ in 5 subjects$/).waitFor();
  await exams.getByText(/Verbal Aptitude:/).waitFor();
  await shot(p, "parent");
  await p.getByRole("link", { name: /Notifications, \d+ unread/ }).click();
  await p.getByRole("button", { name: /National Common Entrance Examination \d+ results/ }).waitFor();
});

await browser.close();
assert.deepEqual(errors, [], "no page errors");
console.log(`external examinations walk-through passed; screenshots in ${SHOTS}`);
