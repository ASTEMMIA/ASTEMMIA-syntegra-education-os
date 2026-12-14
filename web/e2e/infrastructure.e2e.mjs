// Infrastructure and inspections (ADR-040). The head surveys the central school (broadband and
// solar already report hourly) and reports and resolves an outage; the State installs broadband at
// the Township school and writes an inspection framework; an inspector conducts and publishes an
// inspection; the head answers the improvement action and the inspector verifies it; the
// monitoring dashboard counts it all.
//   BASE=http://127.0.0.1:8077 SHOTS=/tmp/shots node web/e2e/infrastructure.e2e.mjs
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
import assert from "node:assert/strict";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const BASE = process.env.BASE ?? "http://127.0.0.1:8077";
const SHOTS = process.env.SHOTS ?? "/tmp/infrastructure-shots";
mkdirSync(SHOTS, { recursive: true });
const browser = await chromium.launch();
const errors = [];
let step = 0;
const CENTRAL = "TEST Central School Aba";
const TOWNSHIP = "TEST Township School Umuahia";

async function as(login, fn, viewport = { width: 1360, height: 900 }) {
  const ctx = await browser.newContext({ viewport });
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
async function noSidewaysScroll(p, what) {
  const overflow = await p.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  assert.ok(overflow <= 0, `${what}: no sideways scroll (${overflow}px)`);
}

// 1. The head surveys the school and reports an outage, then marks it resolved.
await as("head@central.example", async (p) => {
  await p.getByRole("link", { name: "Infrastructure" }).click();
  await p.getByRole("heading", { name: "Sites" }).waitFor();
  const row = p.getByRole("row", { name: new RegExp(CENTRAL) });
  await row.getByText("Connected").waitFor();
  await row.getByText("Solar").waitFor();
  await row.getByRole("link", { name: CENTRAL }).click();
  await p.getByRole("heading", { name: CENTRAL }).waitFor();
  await p.getByRole("list", { name: "Broadband uptime by hour" }).waitFor();
  await p.getByText("Not surveyed yet").waitFor();
  await p.getByRole("button", { name: "Record a survey" }).click();
  await p.getByLabel("Classrooms", { exact: true }).fill("12");
  await p.getByLabel("Usable classrooms").fill("10");
  await p.getByLabel("Working learner devices").fill("40");
  await p.getByLabel("Working staff devices").fill("6");
  await p.getByLabel("Electricity").selectOption("grid_and_solar");
  await p.getByLabel("Internet").selectOption("broadband");
  await p.getByRole("button", { name: "Save survey" }).click();
  await p.getByText("10 usable of 12").waitFor();
  assert.equal(await p.getByRole("button", { name: "Install a link" }).count(), 0, "a head cannot install");
  await p.getByLabel("What is wrong").fill("Router lights are off in the ICT room");
  await p.getByRole("button", { name: "Report an outage" }).click();
  await p.getByText("Router lights are off in the ICT room").waitFor();
  await shot(p, "head-site");
  await p.getByLabel("What fixed it").fill("Router restarted");
  await p.getByRole("button", { name: "Mark resolved" }).click();
  await p.getByText(/resolved .*: Router restarted/).waitFor();
});

// 2. The State installs broadband at Township and publishes an inspection framework.
await as("infra@abia.example", async (p) => {
  await p.getByRole("link", { name: "Infrastructure" }).click();
  const row = p.getByRole("row", { name: new RegExp(TOWNSHIP) });
  await row.getByText("No broadband link").waitFor();
  await row.getByRole("link", { name: TOWNSHIP }).click();
  await p.getByRole("button", { name: "Install a link" }).click();
  await p.getByLabel("Backhaul").selectOption("satellite");
  await p.getByLabel("Bandwidth (Mbps)").fill("50");
  await p.getByLabel("Wi-Fi access points").fill("2");
  await p.getByRole("button", { name: "Save installation" }).click();
  await p.getByText(/Satellite, 50 Mbps, 2 Wi-Fi access points/).waitFor();
  await p.getByText("No telemetry yet").first().waitFor();
  await shot(p, "state-install");

  await p.getByRole("link", { name: "Inspections" }).click();
  await p.getByRole("heading", { name: "Frameworks" }).waitFor();
  await p.getByLabel("Code").fill("SQA");
  await p.getByLabel("Name", { exact: true }).fill("School quality framework");
  await p.getByLabel("Issued by").fill("Abia SUBEB Quality Assurance");
  await p.getByLabel("Areas judged").fill("LEAD Leadership and management\nTEACH Teaching and learning");
  await p.getByLabel("Grades, best first").fill("OUT Outstanding\nGOOD Good\nRI Requires improvement");
  await p.getByRole("button", { name: "Save draft" }).click();
  await p.getByRole("button", { name: "Publish v1" }).click();
  await p.getByText("Published", { exact: true }).waitFor();
  await shot(p, "framework");
});

// 3. An inspector plans, conducts, submits and publishes a focused inspection.
await as("inspector@abia.example", async (p) => {
  await p.getByRole("link", { name: "Inspections" }).click();
  await p.getByRole("button", { name: "Plan an inspection" }).click();
  await p.getByLabel("Institution to inspect").selectOption({ label: `${CENTRAL} · Aba North` });
  await p.getByLabel("Framework").selectOption({ label: "School quality framework (v1)" });
  await p.getByLabel("Kind").selectOption("focused");
  await p.getByRole("button", { name: "Plan it" }).click();
  await p.getByRole("heading", { name: CENTRAL }).waitFor();
  await p.getByRole("button", { name: "Start the inspection" }).click();
  await p.getByLabel("Evidence for", { exact: true }).selectOption({ label: "Teaching and learning" });
  await p.getByLabel("What you saw or were shown").fill("Observed a JSS 1 mathematics lesson");
  await p.getByRole("button", { name: "Save evidence" }).click();
  await p.getByText("Unchanged since captured").waitFor();
  // Video evidence carries the name, time and description of the event (ADR-056).
  await p.getByLabel("Video evidence for").selectOption({ label: "Teaching and learning" });
  await p.getByLabel("Name of the event").fill("JSS 1 mathematics lesson");
  await p.getByLabel("Description of the event").fill("Pupils working in pairs on fractions; the teacher checks each table.");
  await p.getByLabel("Video", { exact: true }).setInputFiles({
    name: "lesson.mp4",
    mimeType: "video/mp4",
    buffer: Buffer.concat([Buffer.from([0, 0, 0, 0x18]), Buffer.from("ftypmp42"), Buffer.alloc(256)]),
  });
  await p.getByRole("button", { name: "Send video" }).click();
  await p.getByRole("button", { name: /Download JSS_1_mathematics_lesson-.*\.mp4/ }).waitFor();
  await p.getByLabel("Area judged").selectOption({ label: "Teaching and learning" });
  await p.getByLabel("Judgement").selectOption({ label: "Good" });
  await p.getByLabel("What you found").fill("Lessons are well planned; checks on understanding are rare.");
  await p.getByLabel("Weakness").selectOption("minor");
  await p.getByLabel("What the school must do").fill("Train staff in questioning techniques");
  await p.getByLabel("By").fill("2027-03-31");
  await p.getByRole("button", { name: "Save finding" }).click();
  await p.getByText("Lessons are well planned; checks on understanding are rare.").waitFor();
  await p.getByLabel("Overall grade").selectOption({ label: "Good" });
  await p.getByLabel("Summary").fill("A good school whose teaching is improving steadily.");
  await p.getByRole("button", { name: "Submit", exact: true }).click();
  await p.getByRole("button", { name: "Publish to the school" }).click();
  await p.getByRole("heading", { name: "Improvement actions" }).waitFor();
  await shot(p, "inspector-published");
});

// 4. The head reads the report (without the evidence) and answers the action.
await as("head@central.example", async (p) => {
  await p.getByRole("link", { name: "Inspections" }).click();
  await p.getByRole("heading", { name: "Published reports" }).waitFor();
  await p.getByRole("link", { name: CENTRAL }).first().click();
  await p.getByText("A good school whose teaching is improving steadily.").waitFor();
  assert.equal(await p.getByRole("heading", { name: "Evidence" }).count(), 0, "the school does not see the evidence");
  await p.getByLabel("Who leads it").fill("Mrs Eze, head of maths");
  await p.getByLabel("What the school has done").fill("Two questioning workshops held for all teaching staff.");
  await p.getByRole("button", { name: "Mark done" }).click();
  await p.getByText("Done, waiting for an inspector").waitFor();
  await shot(p, "head-action");
});
await as(
  "head@central.example",
  async (p) => {
    await p.getByRole("link", { name: "Inspections" }).click();
    await p.getByRole("link", { name: CENTRAL }).first().click();
    await p.getByText("Done, waiting for an inspector").waitFor();
    await noSidewaysScroll(p, "report on a phone");
    await shot(p, "head-phone");
  },
  { width: 390, height: 844 },
);

// 5. The inspector verifies it.
await as("inspector@abia.example", async (p) => {
  await p.getByRole("link", { name: "Inspections" }).click();
  await p.getByRole("link", { name: CENTRAL }).first().click();
  await p.getByRole("button", { name: "Verify" }).click();
  await p.getByText(/^Verified /).waitFor();
});

// 6. The dashboard counts the survey, the links and the published report.
await as("dps@abia.example", async (p) => {
  await p.getByRole("link", { name: "Monitoring" }).click();
  const infra = p.getByRole("region", { name: "Infrastructure" });
  await infra.getByText("Sites surveyed").waitFor();
  await infra.getByText(/^1 of \d+$/).first().waitFor();
  await infra.getByText("1 of 2", { exact: true }).waitFor(); // broadband connected: Central, not Township
  const insp = p.getByRole("region", { name: "Inspections" });
  await insp.getByRole("list", { name: "Institutions by latest overall grade" }).getByText("Good").waitFor();
  await shot(p, "monitoring");
});

await browser.close();
assert.deepEqual(errors, [], "no page errors");
console.log(`infrastructure walk-through passed; screenshots in ${SHOTS}`);
