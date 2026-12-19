// Online applications with passport photos (ADR-065): the head sets up and opens an intake with
// a fee and an interview time; a family signs in with an emailed code on a phone, fills the form
// over the steps, uploads the birth certificate and the child's photo; the registrar records the
// fee paid at the office; the family submits and gets a reference; the registrar approves the
// photo (the family uploaded it) and starts the review; the family books the interview.
//   BASE=http://127.0.0.1:8077 DB=/tmp/e2e.db FIXTURES=web/e2e/fixtures SHOTS=/tmp/shots node web/e2e/apply.e2e.mjs
import { createRequire } from "node:module";
import { execFileSync } from "node:child_process";
import { mkdirSync } from "node:fs";
import assert from "node:assert/strict";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const BASE = process.env.BASE ?? "http://127.0.0.1:8077";
const DB = process.env.DB;
const FIXTURES = process.env.FIXTURES ?? "web/e2e/fixtures";
const SHOTS = process.env.SHOTS ?? "/tmp/apply-shots";
mkdirSync(SHOTS, { recursive: true });
const browser = await chromium.launch();
const errors = [];
let step = 0;
const PHONE = { width: 390, height: 844 };
const DESKTOP = { width: 1360, height: 900 };
const EMAIL = "chiamaka.family@example.com";

async function shot(p, name) {
  step += 1;
  await p.screenshot({ path: `${SHOTS}/${String(step).padStart(2, "0")}-${name}.png`, fullPage: true });
}
function watch(p, who) {
  p.on("pageerror", (e) => errors.push(`${who}: ${e.message}`));
  p.on("console", (m) => m.type() === "error" && !/status of (401|403|404|409|422|429)/.test(m.text()) && errors.push(`${who}: ${m.text()}`));
}
async function staff(login, fn) {
  const ctx = await browser.newContext({ viewport: DESKTOP });
  const p = await ctx.newPage();
  watch(p, login);
  await p.goto(`${BASE}/app/`);
  await p.getByLabel("Organisation code").fill("NG-AB");
  await p.getByLabel("Login (development sign-in)").fill(login);
  await p.getByRole("button", { name: "Sign in", exact: true }).click();
  await p.getByRole("button", { name: "Sign out" }).waitFor();
  try {
    await p.goto(`${BASE}/app/admissions`);
    await p.getByRole("heading", { name: "Admissions", exact: true }).waitFor();
    return await fn(p);
  } catch (e) {
    await p.screenshot({ path: `${SHOTS}/FAILED-${login}.png`, fullPage: true }).catch(() => {});
    throw e;
  } finally {
    await ctx.close();
  }
}
function code(address) {
  const out = execFileSync("python3", [
    "-c",
    "import sqlite3,sys,re; c=sqlite3.connect(sys.argv[1]); " +
      "rows=c.execute(\"select body from outbound_email where purpose='applicant-code' and to_address=? order by created_at desc limit 1\", (sys.argv[2],)).fetchall(); " +
      "print(re.search(r'\\b(\\d{6})\\b', rows[0][0]).group(1) if rows else '')",
    DB,
    address,
  ]).toString().trim();
  assert.match(out, /^\d{6}$/, "a sign-in code was queued");
  return out;
}
function localIn(hours) {
  const d = new Date(Date.now() + hours * 3600_000);
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}
const day = (n) => new Date(Date.now() + n * 86400_000).toISOString().slice(0, 10);

// 1. The head sets up an intake with a fee, opens it, and adds an interview time.
const link = await staff("head@central.example", async (p) => {
  await p.getByRole("tab", { name: "Places and letters" }).click();
  const panel = p.getByRole("region", { name: "Online applications" });
  await panel.getByText("Set up an intake").click();
  await panel.getByLabel("Title").fill("Primary 1, September");
  await panel.getByLabel("Opens").fill(day(-1));
  await panel.getByLabel("Closes").fill(day(30));
  await panel.getByLabel("Application fee (₦)").fill("2500");
  await panel.getByLabel("Primary 1", { exact: true }).check();
  await panel.getByLabel("Birth certificate (required)").check();
  await panel.getByLabel("A question of the school's own (optional)").fill("What does your child enjoy most?");
  await panel.getByRole("button", { name: "Save the intake" }).click();
  await panel.getByRole("button", { name: "Open Primary 1, September" }).click();
  const intake = panel.getByRole("region", { name: "Intake Primary 1, September" });
  await intake.getByText("Add an interview or test time families can book").click();
  await intake.getByLabel("When").fill(localIn(72));
  await intake.getByLabel("Where").fill("Head's office");
  await intake.getByRole("button", { name: "Add the time" }).click();
  await intake.getByText(/0 of 10 booked/).waitFor();
  await shot(p, "head-online-intake");
  return (await panel.locator(".mono").first().textContent()).trim();
});
assert.match(link, /\/app\/apply\?school=[0-9a-f-]+&state=NG-AB$/);

// 2. The family, on a phone: the intake, sign-in by code, the form step by step.
const fam = await browser.newContext({ viewport: PHONE });
const f = await fam.newPage();
watch(f, "family");
try {
  await f.goto(link);
  await f.getByRole("heading", { name: /^Apply to / }).waitFor();
  await f.getByText(/Primary 1, September/).first().waitFor();
  await shot(f, "family-intakes-phone");
  await f.getByLabel("Email address").fill(EMAIL);
  await f.getByLabel(/I am not a robot/).check();
  await f.getByRole("button", { name: "Email me a code" }).click();
  await f.getByLabel("Code from the email").fill(code(EMAIL));
  await f.getByRole("button", { name: "Sign in" }).click();
  await f.getByRole("button", { name: "Apply to Primary 1, September" }).click();
  await f.getByRole("group", { name: "The child" }).waitFor();
  await f.getByLabel("Given name").fill("Chiamaka");
  await f.getByLabel("Family name").fill("Obi");
  await f.getByLabel("Date of birth").fill("2021-01-15");
  await f.getByLabel("Sex").selectOption("F");
  await f.getByLabel("Year applying for").selectOption({ label: "Primary 1" });
  await shot(f, "family-step-child-phone");
  await f.getByRole("button", { name: "Save and continue" }).click();
  await f.getByLabel("Full name").fill("Ngozi Obi");
  await f.getByLabel("Phone").fill("0803 222 3344");
  await f.getByLabel("Relationship to the child").selectOption("mother");
  await f.getByRole("button", { name: "Save and continue" }).click();
  await f.getByLabel("School name (or \"none\")").fill("Bright Beginnings Nursery");
  await f.getByLabel("Allergies").fill("None known");
  await f.getByLabel(/What does your child enjoy most/).fill("Singing and drawing");
  await shot(f, "family-step-more-phone");
  await f.getByRole("button", { name: "Save and continue" }).click();
  await f.getByLabel("File", { exact: true }).setInputFiles(`${FIXTURES}/mid-term-letter.pdf`);
  await f.getByText(/Birth certificate: mid-term-letter.pdf/).waitFor();
  await f.getByLabel("Choose the photo").setInputFiles(`${FIXTURES}/passport-demo.jpg`);
  await f.getByText(/Photo uploaded .*, valid until/).waitFor();
  await shot(f, "family-step-photo-phone");
  await f.getByRole("button", { name: "Save and continue" }).click();
  await f.getByLabel(/I agree that the school may use these details/).check();
  await f.getByRole("button", { name: "Save", exact: true }).click();
  await f.getByText(/Still needed: the application fee/).waitFor();
  await shot(f, "family-check-fee-due-phone");
} catch (e) {
  await f.screenshot({ path: `${SHOTS}/FAILED-family.png`, fullPage: true }).catch(() => {});
  throw e;
}

// 3. The registrar records the fee paid in cash at the office.
await staff("registrar@central.example", async (p) => {
  await p.getByRole("tab", { name: "Places and letters" }).click();
  const panel = p.getByRole("region", { name: "Online applications" });
  await panel.getByText(/APPLY-[0-9A-F]{8}: Chiamaka Obi/).waitFor();
  await panel.getByRole("button", { name: /Record APPLY-[0-9A-F]{8} paid/ }).click();
  await panel.getByText(/APPLY-[0-9A-F]{8}: Chiamaka Obi/).waitFor({ state: "detached" });
});

// 4. The family submits and gets a reference (desktop now).
let reference = "";
try {
  await f.setViewportSize(DESKTOP);
  await f.reload();
  await f.getByRole("button", { name: "Continue" }).click();
  await f.getByRole("button", { name: /5\. Check and submit/ }).click();
  await f.getByText("Everything is in.", { exact: false }).waitFor();
  await f.getByRole("button", { name: "Submit the application" }).click();
  reference = (await f.getByText(/^Reference ADM-\d{4}-\d{6}$/).textContent()).replace("Reference ", "");
  await f.getByText("Received by the school").first().waitFor();
  await shot(f, "family-submitted");
} catch (e) {
  await f.screenshot({ path: `${SHOTS}/FAILED-family-submit.png`, fullPage: true }).catch(() => {});
  throw e;
}

// 5. The registrar sees the online form and the photo, approves it and starts the review.
await staff("registrar@central.example", async (p) => {
  await p.getByRole("tab", { name: "Applications" }).click();
  await p.getByRole("button", { name: reference }).click();
  const app = p.getByRole("region", { name: new RegExp(`Application ${reference}`) });
  await app.getByRole("img", { name: "Passport photo of Chiamaka Obi" }).waitFor();
  await app.getByText("Singing and drawing").waitFor();
  await app.getByRole("button", { name: /Birth certificate: mid-term-letter.pdf/ }).waitFor();
  await shot(p, "registrar-online-application");
  await app.getByRole("button", { name: "Approve the photo" }).click();
  await app.getByText(/Approved/).first().waitFor();
  await app.getByRole("button", { name: "Start the review" }).click();
  await app.getByText("Under review").first().waitFor();
});

// 6. The family books the interview time.
try {
  await f.reload();
  await f.getByRole("button", { name: "Open" }).click();
  await f.getByText("Being reviewed").first().waitFor();
  await f.getByRole("button", { name: "Book this time" }).click();
  await f.getByText(/Interview: .*, Head's office \(scheduled\)/).waitFor();
  await shot(f, "family-interview-booked");
  await f.setViewportSize(PHONE);
  await shot(f, "family-interview-booked-phone");
} finally {
  await fam.close();
}

await browser.close();
assert.deepEqual(errors, [], "no page errors");
console.log(`online applications walk-through passed; screenshots in ${SHOTS}`);
