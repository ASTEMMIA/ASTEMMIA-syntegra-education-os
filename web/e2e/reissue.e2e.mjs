// Certificate reissue for past students (ADR-058). Run after the certificates walk-through, which
// issues Adaeze Eze's Primary School Leaving Certificate. Without signing in, Adaeze applies (NIN,
// affidavit, police report), confirms her email with the code; NIMC is not reachable in
// development, so the State's certificate authority reviews and approves; she pays the fee on the
// test gateway; the new certificate is issued and emailed with its PDF; the signed QR link
// verifies it as a reissue, and a tampered one is refused. On a phone too.
//   BASE=http://127.0.0.1:8077 DB=/tmp/e2e.db SHOTS=/tmp/shots node web/e2e/reissue.e2e.mjs
import { createRequire } from "node:module";
import { execFileSync } from "node:child_process";
import { mkdirSync, writeFileSync } from "node:fs";
import assert from "node:assert/strict";

const require = createRequire(import.meta.url);
const { chromium, devices } = require("playwright");
const BASE = process.env.BASE ?? "http://127.0.0.1:8077";
const DB = process.env.DB;
const SHOTS = process.env.SHOTS ?? "/tmp/reissue-shots";
mkdirSync(SHOTS, { recursive: true });
const EMAIL = "adaeze.eze@example.com";
const AFFIDAVIT = `${SHOTS}/affidavit.pdf`;
const POLICE = `${SHOTS}/police-report.pdf`;
writeFileSync(AFFIDAVIT, "%PDF-1.4\n% sworn affidavit of loss\n%%EOF\n");
writeFileSync(POLICE, "%PDF-1.4\n% police extract\n%%EOF\n");
const browser = await chromium.launch();
const errors = [];
let step = 0;

function latest(address, purpose) {
  return execFileSync("python3", [
    "-c",
    "import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); " +
      "r=c.execute('select body from outbound_email where to_address=? and purpose=? order by created_at desc limit 1', (sys.argv[2], sys.argv[3])).fetchone(); " +
      "print(r[0] if r else '')",
    DB,
    address,
    purpose,
  ]).toString();
}

async function page(options = { viewport: { width: 1280, height: 900 } }) {
  const ctx = await browser.newContext(options);
  const p = await ctx.newPage();
  p.on("pageerror", (e) => errors.push(e.message));
  p.on("console", (m) => m.type() === "error" && !/status of (401|403|404|409|422|429)/.test(m.text()) && errors.push(m.text()));
  return { ctx, p };
}
async function shot(p, name) {
  step += 1;
  await p.screenshot({ path: `${SHOTS}/${String(step).padStart(2, "0")}-${name}.png`, fullPage: true });
}

// 1. Adaeze applies and confirms her email.
let reference, key;
{
  const { ctx, p } = await page();
  try {
    await p.goto(`${BASE}/app/verify`);
    await p.getByRole("link", { name: "Apply to have it reissued" }).click();
    await p.getByRole("heading", { level: 1 }).count();
    await p.getByText("Reissue a lost certificate").first().waitFor();
    const who = p.getByLabel("Who issued the certificate");
    await who.locator("option").first().waitFor({ state: "attached" });
    const options = await who.locator("option").allInnerTexts();
    assert.ok(options.length >= 1 && options.every((o) => !o.startsWith("DEMO")), `authorities only: ${options}`);
    await who.selectOption({ label: options.find((o) => o.startsWith("Abia")) });
    await p.getByLabel("Full name, as on the certificate").fill("Adaeze Eze");
    await p.getByLabel("Date of birth").fill("2015-05-01");
    await p.getByLabel("NIN (National Identification Number)").fill("1234 5678 901");
    await p.getByLabel("Email address (the certificate is sent here)").fill(EMAIL);
    await p.getByLabel("Phone number").fill("08036660021");
    await p.getByLabel("How and when it was lost").fill("Lost when we moved house in Aba in October; reported to the police.");
    await p.getByLabel("Sworn affidavit of loss (PDF, JPEG or PNG, at most 5 MB)").setInputFiles(AFFIDAVIT);
    await p.getByLabel("Police report (PDF, JPEG or PNG, at most 5 MB)").setInputFiles(POLICE);
    await p.getByLabel(/I declare that these details are true/).check();
    await p.getByLabel(/I am not a robot/).check();
    await shot(p, "apply");
    await p.getByRole("button", { name: "Apply" }).click();
    await p.getByText(/Application RI-\d{4}-\d{6} received/).waitFor();
    const text = await p.getByRole("status").innerText();
    reference = text.match(/RI-\d{4}-\d{6}/)[0];
    key = text.match(/Key: (\S+)/)[1];
    await shot(p, "received");
    await p.getByRole("button", { name: "Enter the code" }).click();
    const code = latest(EMAIL, "reissue-code").match(/code is (\d{6})/)[1];
    await p.getByLabel("The 6-digit code from the email").fill(code);
    await p.getByRole("button", { name: "Confirm and check my details" }).click();
    await p.getByText("The certificate authority is checking your application").waitFor();
    await shot(p, "under-review");
  } catch (e) {
    await p.screenshot({ path: `${SHOTS}/FAILED-apply.png`, fullPage: true }).catch(() => {});
    throw e;
  } finally {
    await ctx.close();
  }
}

// 2. The certificate authority reviews the checks and approves it.
{
  const { ctx, p } = await page();
  try {
    await p.goto(`${BASE}/app/`);
    await p.getByLabel("Organisation code").fill("NG-AB");
    await p.getByLabel("Login (development sign-in)").fill("certificates@abia.example");
    await p.getByRole("button", { name: "Sign in", exact: true }).click();
    await p.getByRole("button", { name: "Sign out" }).waitFor();
    await p.goto(`${BASE}/app/certificates/reissues`);
    const app = p.getByRole("region", { name: `Application ${reference}` });
    await app.getByText("Needs a person").first().waitFor();
    await app.getByText("development answer").or(app.getByText("NIMC: unverified")).first().waitFor();
    await shot(p, "authority-review");
    await app.getByLabel("Your reason (sent to the applicant if refused)").fill("Record and documents checked with the school");
    await app.getByRole("button", { name: "Approve: on to payment" }).click();
    await p.getByText("Nothing here").waitFor();
  } catch (e) {
    await p.screenshot({ path: `${SHOTS}/FAILED-authority.png`, fullPage: true }).catch(() => {});
    throw e;
  } finally {
    await ctx.close();
  }
}

// 3. Back on her phone: pays, and the new certificate is issued and emailed.
{
  const { ctx, p } = await page({ ...devices["Pixel 7"] });
  try {
    await p.goto(`${BASE}/app/certificates/reissue`);
    await p.getByText("Already applied? Come back to your application").click();
    await p.getByLabel("Organisation code (for example NG-AB)").fill("NG-AB");
    await p.getByLabel("Reference").fill(reference);
    await p.getByLabel("Key").fill(key);
    await p.getByRole("button", { name: "Open my application" }).click();
    await p.getByRole("button", { name: /Pay ₦5,000\.00 online/ }).click();
    await p.getByRole("button", { name: /Complete test payment/ }).click();
    await p.getByText("Your new certificate has been emailed to you.").waitFor();
    const overflow = await p.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    assert.ok(overflow <= 0, `phone: no sideways scroll (${overflow}px)`);
    await shot(p, "issued-phone");
  } catch (e) {
    await p.screenshot({ path: `${SHOTS}/FAILED-pay.png`, fullPage: true }).catch(() => {});
    throw e;
  } finally {
    await ctx.close();
  }
}

// 4. The emailed (signed) QR link verifies it as a reissue; a tampered signature is refused.
const mail = latest(EMAIL, "reissue-certificate");
assert.match(mail, /It replaces/);
const link = mail.match(/https?:\/\/\S+\/app\/verify\?\S+/)[0];
const path = link.replace(/^https?:\/\/[^/]+/, "");
{
  const { ctx, p } = await page();
  try {
    await p.goto(`${BASE}${path}`);
    await p.getByText("From a QR code: its signature will be checked too.").waitFor();
    await p.getByRole("button", { name: "Check" }).click();
    await p.getByText(/Valid\..*Reissued: it replaces certificate .* The QR code carries the authority's signature\./).waitFor();
    await shot(p, "verify-signed-qr");
    const forged = path.replace(/&s=[^&]+/, `&s=${"A".repeat(86)}`);
    await p.goto(`${BASE}${forged}`);
    await p.getByRole("button", { name: "Check" }).click();
    await p.getByText(/Not genuine/).waitFor();
    await shot(p, "verify-forged-qr");
  } catch (e) {
    await p.screenshot({ path: `${SHOTS}/FAILED-verify.png`, fullPage: true }).catch(() => {});
    throw e;
  } finally {
    await ctx.close();
  }
}
assert.match(latest("exams@education.ab.example", "reissue-notice"), /Payment: receipt RCT-.*gateway reference SYN-/);

await browser.close();
assert.deepEqual(errors, []);
console.log(`reissue walk-through passed (${step} screenshots in ${SHOTS})`);
