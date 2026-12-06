// SEND open items (ADR-044), after the SEND walk-through: Uchenna's parent agrees with his plan;
// the SENCO asks the State for a statutory assessment; the State SEND officer decides to assess,
// records the psychologist's advice and issues the statutory plan; the parent disagrees with part
// of it; the head opens an NCEE series and enters Chiamaka; the SENCO gives Chiamaka extra time,
// applies to NECO, downloads the list and records NECO's approval; Ifeoma reads her own support.
//   BASE=http://127.0.0.1:8077 SHOTS=/tmp/shots node web/e2e/send-open.e2e.mjs
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
import assert from "node:assert/strict";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const BASE = process.env.BASE ?? "http://127.0.0.1:8077";
const SHOTS = process.env.SHOTS ?? "/tmp/send-open-shots";
mkdirSync(SHOTS, { recursive: true });
const browser = await chromium.launch();
const errors = [];
let step = 0;
const YEAR = new Date().getFullYear() + 2; // the external exams walk-through used next year
const PHONE = { width: 390, height: 844 };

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
const daysAgo = (n) => iso(new Date(Date.now() - n * 86400000));

// 1. Uchenna's parent agrees with the school's plan, on a phone.
await as(
  "parent.ibe@example.com",
  async (p) => {
    await p.getByRole("link", { name: "Support", exact: true }).click();
    await p.getByRole("heading", { name: "Uchenna Ibe" }).waitFor();
    await p.getByLabel("Your comments").fill("Thank you. He enjoys the reading group.");
    await p.getByRole("button", { name: "I agree with the plan" }).click();
    await p.getByText(/You agreed with this plan on .*: Thank you\. He enjoys the reading group\./).waitFor();
    await shot(p, "parent-agrees-with-the-plan");
  },
  PHONE,
);

// 2. The SENCO sees the response and asks the State for a statutory assessment.
await as("senco@central.example", async (p) => {
  await p.getByRole("link", { name: "SEND", exact: true }).click();
  await p.getByRole("link", { name: "Uchenna Ibe" }).click();
  await p.getByText("Parents' responses").waitFor();
  await p.getByText("Thank you. He enjoys the reading group.").waitFor();
  await p.getByRole("button", { name: "Ask the State for a statutory assessment" }).click();
  const form = p.getByRole("form", { name: "Ask for a statutory assessment" });
  await form
    .getByLabel("Why school support is not enough")
    .fill("A term of daily reading support and a phonics group: reading age has moved by three months. He needs specialist teaching the school cannot provide.");
  await form.getByLabel("Evidence sent with the request").fill("Support plan and first review\nEducational psychologist's letter, October\nReading age record, September to December");
  await form.getByLabel("Parents gave consent on").fill(daysAgo(2));
  await shot(p, "senco-asks-for-a-statutory-assessment");
  await form.getByRole("button", { name: "Send to the State" }).click();
  await p.getByText("With the State to decide").waitFor();
  await p.getByText(/decision due/).waitFor();
  await shot(p, "request-with-the-state");
});

// 3. The State SEND officer decides to assess, records the advice and issues the plan.
await as("send@abia.example", async (p) => {
  await p.getByRole("link", { name: "Statutory SEND" }).click();
  await p.getByRole("heading", { name: "Statutory assessments" }).waitFor();
  await p.getByRole("cell", { name: "TEST Central School Aba" }).waitFor();
  await shot(p, "state-queue");
  await p.getByRole("link", { name: "Uchenna Ibe" }).click();
  await p.getByText("You are reading this profile for a statutory assessment. The reading is logged.").waitFor();
  await p.getByText("Educational psychologist's letter, October").waitFor();
  await p.getByLabel("Note").fill("Agreed at the SEND panel this week.");
  await shot(p, "state-reads-the-request");
  await p.getByRole("button", { name: "Assess the learner's needs" }).click();
  await p.getByText("Being assessed").first().waitFor();

  const advice = p.getByRole("form", { name: "Record advice" });
  await advice.getByLabel("From").selectOption("educational_psychologist");
  await advice.getByLabel("Professional").fill("Mrs Okonkwo, State psychology service");
  await advice.getByLabel("Received on").fill(daysAgo(1));
  await advice
    .getByLabel("Summary of the advice")
    .fill("Specific learning difficulty (dyslexia), severe. Needs structured literacy teaching daily from a trained teacher, and a reader in examinations.");
  await advice.getByRole("button", { name: "Record the advice" }).click();
  await p.getByText("Mrs Okonkwo, State psychology service").waitFor();

  const issue = p.getByRole("region", { name: "Issue the statutory plan" });
  await issue.getByLabel("Outcomes").fill("Reads a Primary 3 book on his own by July\nWrites a short paragraph with a word bank");
  await issue.getByLabel("Provision").fill("Structured literacy teaching, 45 minutes daily, from the State's specialist teacher; a reader in tests and examinations.");
  await shot(p, "state-records-advice-and-writes-the-plan");
  await issue.getByRole("button", { name: "Issue the plan" }).click();
  await p.getByText("The statutory plan was issued.").waitFor();
  await shot(p, "statutory-plan-issued");
});

// 4. The parent reads the statutory plan and disagrees with part of it.
await as(
  "parent.ibe@example.com",
  async (p) => {
    await p.getByRole("link", { name: "Support", exact: true }).click();
    await p.getByRole("heading", { name: "Statutory plan" }).waitFor();
    await p.getByText("Reads a Primary 3 book on his own by July").waitFor();
    await p.getByLabel("Your comments").fill("We would like the specialist teaching to start before the holiday.");
    await p.getByRole("button", { name: "I disagree" }).click();
    await p.getByText(/You disagreed with this plan on/).waitFor();
    await shot(p, "parent-disagrees-with-the-statutory-plan");
  },
  PHONE,
);

// 5. The head opens an NCEE series and enters Chiamaka.
await as("head@central.example", async (p) => {
  await p.getByRole("link", { name: "External exams" }).click();
  await p.getByRole("button", { name: "Open a series" }).click();
  const form = p.getByRole("form", { name: "New examination series" });
  await form.getByLabel("Examination").selectOption({ label: "NECO · National Common Entrance Examination (centre 2601001)" });
  await form.getByLabel("Year").fill(String(YEAR));
  await form.getByLabel("Sitting").fill("Main");
  await form.getByRole("button", { name: "Open series" }).click();
  await p.getByRole("row", { name: new RegExp(`Main ${YEAR}`) }).getByRole("link").click();
  const enter = p.getByRole("form", { name: "Enter candidates" });
  await enter.getByLabel("Class").selectOption({ label: "Primary 6A" });
  await enter.getByLabel(/Okafor, Chiamaka/).check();
  await enter.getByRole("button", { name: "Enter candidate", exact: true }).click();
  await p.getByText("1 candidate entered.").waitFor();
});

// 6. The SENCO gives Chiamaka extra time, applies to NECO and records NECO's decision.
await as("senco@central.example", async (p) => {
  await p.getByRole("link", { name: "SEND", exact: true }).click();
  await p.getByLabel("Child", { exact: true }).fill("Chiamaka");
  await p.getByRole("option", { name: /Chiamaka Okafor/ }).click();
  await p.getByLabel("Main need").selectOption("physical");
  await p.getByLabel("Stage").selectOption("school_support");
  await p.getByRole("button", { name: "Add to the register" }).click();
  await p.getByRole("heading", { name: "Chiamaka Okafor" }).waitFor();
  await p.getByLabel("Arrangement", { exact: true }).selectOption("extra_time");
  await p.getByLabel("Extra time (%)").fill("25");
  await p.getByLabel("Evidence").fill("Hypermobility in both hands; occupational therapist's report, November.");
  await p.getByRole("button", { name: "Add the arrangement" }).click();
  await p.getByText("Extra time (25%)").waitFor();
  const apply = p.getByRole("form", { name: "Apply to the exam board for Extra time (25%)" });
  await apply.getByLabel("Exam series").selectOption({ index: 0 });
  await apply.getByRole("button", { name: "Apply to the board" }).click();
  await p.getByText(new RegExp(`NECO NCEE Main ${YEAR} · Applied`)).waitFor();
  await shot(p, "senco-applies-to-neco");

  await p.getByRole("link", { name: "Exam boards: send the lists and record decisions" }).click();
  await p.getByRole("heading", { name: "Exam access arrangements" }).waitFor();
  const series = p.getByRole("region", { name: `NECO NCEE Main ${YEAR}` });
  await series.getByRole("cell", { name: /Chiamaka Okafor/ }).waitFor();
  const [dl] = await Promise.all([p.waitForEvent("download"), series.getByRole("button", { name: "Download the list for the board" }).click()]);
  assert.equal(dl.suggestedFilename(), "access-arrangements.csv");
  await shot(p, "arrangements-list-for-neco");
  await series.getByRole("button", { name: "Record the board's decision" }).click();
  await series.getByLabel("Board's reference").fill(`NECO/AA/${YEAR}/0147`);
  await series.getByRole("button", { name: "Approved", exact: true }).click();
  await series.getByText("Approved by the board").waitFor();
  await series.getByText(`NECO/AA/${YEAR}/0147`).waitFor();
  await shot(p, "neco-approves");
});

// 7. Ifeoma's SENCO adds an adjustment; Ifeoma reads her own support on her phone.
await as("senco@secondary.example", async (p) => {
  await p.getByRole("link", { name: "SEND", exact: true }).click();
  await p.getByLabel("Child", { exact: true }).fill("Ifeoma");
  await p.getByRole("option", { name: /Ifeoma Obi/ }).click();
  await p.getByLabel("Main need").selectOption("vision");
  await p.getByLabel("Stage").selectOption("monitoring");
  await p.getByRole("button", { name: "Add to the register" }).click();
  await p.getByRole("heading", { name: "Ifeoma Obi" }).waitFor();
  await p.getByLabel("Kind of adjustment").selectOption("materials");
  await p.getByLabel("What the teacher should do").fill("Give Ifeoma handouts in 16-point print and sit her at the front.");
  await p.getByRole("button", { name: "Add the adjustment" }).click();
  await p.getByText("Give Ifeoma handouts in 16-point print and sit her at the front.").first().waitFor();
});
await as(
  "ifeoma@example.org",
  async (p) => {
    await p.getByRole("link", { name: "My support" }).click();
    await p.getByRole("heading", { name: "Ifeoma Obi" }).waitFor();
    await p.getByText("Give Ifeoma handouts in 16-point print and sit her at the front.").waitFor();
    assert.equal(await p.getByRole("button", { name: "I agree with the plan" }).count(), 0);
    await shot(p, "learner-reads-her-own-support");
  },
  PHONE,
);

await browser.close();
assert.deepEqual(errors, []);
console.log(`send-open walk-through passed (${step} screenshots in ${SHOTS})`);
