// The curriculum catalogue (ADR-059). The State's curriculum authority sees every class year from
// Creche to doctorate with its framework, downloads a topic template, is refused when loading
// NERDC content without a permission reference, loads it with one, and sees the load recorded.
// A university programme's template is downloaded too. The same screen on a phone.
//   BASE=http://127.0.0.1:8077 SHOTS=/tmp/shots node web/e2e/catalogue.e2e.mjs
import { createRequire } from "node:module";
import { mkdirSync, readFileSync } from "node:fs";
import assert from "node:assert/strict";

const require = createRequire(import.meta.url);
const { chromium, devices } = require("playwright");
const BASE = process.env.BASE ?? "http://127.0.0.1:8077";
const SHOTS = process.env.SHOTS ?? "/tmp/catalogue-shots";
mkdirSync(SHOTS, { recursive: true });
const browser = await chromium.launch();
const errors = [];
let step = 0;

async function as(login, fn, options = { viewport: { width: 1360, height: 900 } }) {
  const ctx = await browser.newContext({ ...options, acceptDownloads: true });
  const p = await ctx.newPage();
  p.on("pageerror", (e) => errors.push(`${login}: ${e.message}`));
  p.on("console", (m) => m.type() === "error" && !/status of (401|403|404|409|422)/.test(m.text()) && errors.push(`${login}: ${m.text()}`));
  try {
    await p.goto(`${BASE}/app/`);
    await p.getByLabel("Organisation code").fill("NG-AB");
    await p.getByLabel("Login (development sign-in)").fill(login);
    await p.getByRole("button", { name: "Sign in", exact: true }).click();
    await p.getByRole("button", { name: "Sign out" }).waitFor();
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

const TOPICS = [
  "year,subject_code,subject,term,week,title,outcomes",
  "P4,MTH,Mathematics,1,1,Whole numbers to 10 000,Read and write numbers to 10 000",
  "P4,MTH,Mathematics,1,2,Place value,Say the value of each digit",
  "P4,ENG,English Studies,1,1,Phonics: blends,Read words with consonant blends",
].join("\n");

await as("curriculum@abia.example", async (p) => {
  await p.getByRole("link", { name: "Curriculum catalogue" }).click();
  await p.getByRole("heading", { name: "Curriculum catalogue" }).waitFor();
  const years = p.getByRole("region", { name: "Class years" });
  await years.getByRole("cell", { name: "Creche", exact: true }).waitFor();
  assert.ok(await years.getByRole("cell", { name: "Doctorate", exact: true }).isVisible());
  const frameworks = p.getByRole("region", { name: "Frameworks" });
  await frameworks.getByText("219 programmes", { exact: false }).waitFor();
  assert.ok(await frameworks.getByText("Military education institutions").isVisible());
  assert.equal(await p.getByText("Years without a curriculum").count(), 0);
  await shot(p, "coverage");

  // A template for Primary 4 and 5.
  const t = p.getByRole("region", { name: "Topic template" });
  await t.getByLabel("Years").fill("P4, P5");
  const [dl] = await Promise.all([p.waitForEvent("download"), t.getByRole("button", { name: "Download template" }).click()]);
  assert.equal(dl.suggestedFilename(), "nerdc-basic-senior-2025-topics.csv");
  const csv = readFileSync(await dl.path(), "utf8");
  assert.ok(csv.startsWith("year,subject_code,subject,term,week,title,outcomes"));
  assert.ok(csv.includes("P5,BDL,Basic Digital Literacy"));

  // A university programme's template.
  await t.getByLabel("Framework").selectOption("nuc-ccmas-2023");
  assert.ok(await t.getByRole("button", { name: "Download template" }).isDisabled());
  await t.getByLabel("Find a programme").fill("computer science");
  await t.getByLabel("Programme", { exact: true }).selectOption("b-sc-computer-science");
  await t.getByLabel("Years").fill("");
  const [dl2] = await Promise.all([p.waitForEvent("download"), t.getByRole("button", { name: "Download template" }).click()]);
  assert.equal(dl2.suggestedFilename(), "nuc-ccmas-2023-b-sc-computer-science-topics.csv");
  await shot(p, "template");

  // Loading NERDC content needs the permission reference; without one, the button stays off.
  const l = p.getByRole("region", { name: "Load topics" });
  await l.getByLabel("Where the topics come from").selectOption("nerdc-curriculum-content");
  await l.getByLabel("Filled-in template (CSV)").setInputFiles({ name: "p4.csv", mimeType: "text/csv", buffer: Buffer.from(TOPICS) });
  assert.ok(await l.getByRole("button", { name: "Load topics" }).isDisabled());
  await l.getByLabel("Permission reference").fill("NERDC/LIC/2027/014");
  await shot(p, "load-form");
  await l.getByRole("button", { name: "Load topics" }).click();
  await l.getByText("Loaded 3 topics from p4.csv").waitFor();
  const loaded = p.getByRole("region", { name: "Loads" });
  await loaded.getByRole("cell", { name: "NERDC/LIC/2027/014" }).waitFor();
  await shot(p, "loaded");

  // A bad file is refused whole, with the rows that are wrong.
  await l.getByLabel("Filled-in template (CSV)").setInputFiles({
    name: "bad.csv",
    mimeType: "text/csv",
    buffer: Buffer.from("year,subject_code,subject,term,week,title,outcomes\nP4,MTH,Mathematics,5,1,Fractions,\n"),
  });
  await l.getByRole("button", { name: "Load topics" }).click();
  await l.getByText("row 2: term is 1 to 3", { exact: false }).waitFor();
  assert.equal(await l.getByText("Loaded 3 topics").count(), 0);
  await shot(p, "refused");
});

await as(
  "curriculum@abia.example",
  async (p) => {
    await p.goto(`${BASE}/app/curriculum-catalogue`);
    await p.getByRole("heading", { name: "Curriculum catalogue" }).waitFor();
    await p.getByRole("region", { name: "Frameworks" }).waitFor();
    await shot(p, "phone");
  },
  { ...devices["Pixel 7"] },
);

await browser.close();
assert.deepEqual(errors, []);
console.log(`catalogue: ${step} screenshots in ${SHOTS}`);
