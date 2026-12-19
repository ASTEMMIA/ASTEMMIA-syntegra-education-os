// The private education providers portal (ADR-054), end to end in Chromium:
// a provider opens an account, signs in with an emailed code and an authenticator app, applies for
// a school with a document; the State officer reviews it, asks for more information, approves it;
// the provider answers, then opens the school's own workspace; the dashboard shows private schools.
//   BASE=http://127.0.0.1:8077 DB=/tmp/e2e.db SHOTS=/tmp/shots node web/e2e/providers.e2e.mjs
import { createRequire } from "node:module";
import { execFileSync } from "node:child_process";
import { createHmac } from "node:crypto";
import { mkdirSync, writeFileSync } from "node:fs";
import assert from "node:assert/strict";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const BASE = process.env.BASE ?? "http://127.0.0.1:8077";
const DB = process.env.DB;
const SHOTS = process.env.SHOTS ?? "/tmp/providers-shots";
mkdirSync(SHOTS, { recursive: true });
const EMAIL = "e2e.provider@example.org";
const PDF = `${SHOTS}/premises.pdf`;
writeFileSync(PDF, "%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n");

/** The newest email body queued for an address and purpose (the dispatcher is not running). */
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

/** RFC 6238, as the authenticator app computes it. */
function totp(secret, offset = 0) {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  let bits = "";
  for (const ch of secret.replace(/\s/g, "").toUpperCase()) bits += alphabet.indexOf(ch).toString(2).padStart(5, "0");
  const key = Buffer.from(bits.match(/.{8}/g).map((b) => parseInt(b, 2)));
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30000) + offset));
  const mac = createHmac("sha1", key).update(counter).digest();
  const o = mac[mac.length - 1] & 0x0f;
  return String((mac.readUInt32BE(o) & 0x7fffffff) % 1_000_000).padStart(6, "0");
}

const browser = await chromium.launch();
const errors = [];
const watch = (p) => {
  p.on("pageerror", (e) => errors.push(e.message));
  p.on("console", (m) => m.type() === "error" && !/status of (401|403|404|409|422)/.test(m.text()) && errors.push(m.text()));
};
let secret = null;

async function providerSignIn(p) {
  await p.goto(`${BASE}/app/providers/sign-in`);
  await p.getByLabel("Your email").fill(EMAIL);
  await p.getByRole("button", { name: "Email me a code" }).click();
  await p.getByText(/If that address belongs to a provider account/).waitFor();
  const code = /is (\d{6})\./.exec(latest(EMAIL, "sign-in-code"))[1];
  await p.getByLabel("Code from the email").fill(code);
  await p.getByRole("button", { name: "Continue" }).click();
  if (!secret) {
    await p.getByRole("button", { name: "Set it up" }).click();
    secret = (await p.locator(".key").innerText()).replace(/\s/g, "");
    await p.getByLabel("6-digit code").fill(totp(secret));
    await p.getByRole("button", { name: "Continue" }).click();
    await p.getByRole("heading", { name: "Save your recovery codes" }).waitFor();
    await p.getByRole("button", { name: "I have saved them" }).click();
  } else {
    await p.getByLabel("6-digit code").fill(totp(secret, 1));
    await p.getByRole("button", { name: "Continue" }).click();
  }
  await p.getByRole("heading", { name: "Your schools and applications" }).waitFor();
}

async function officer(p) {
  await p.goto(`${BASE}/app/`);
  await p.getByLabel("Organisation code").fill("NG-AB");
  await p.getByLabel("Login (development sign-in)").fill("dps@abia.example");
  await p.getByRole("button", { name: "Sign in", exact: true }).click();
  await p.getByRole("link", { name: "Private schools" }).click();
  await p.getByRole("heading", { name: "Applications to review" }).waitFor();
}

// 1. Open an account (CAPTCHA, email confirmation), then sign in with both factors.
const prov = await browser.newContext({ viewport: { width: 1360, height: 900 } });
const pp = await prov.newPage();
watch(pp);
await pp.goto(`${BASE}/app/`);
await pp.getByRole("link", { name: /Private school providers/ }).click();
await pp.getByRole("heading", { name: "Register your private schools" }).waitFor();
await pp.screenshot({ path: `${SHOTS}/portal-landing.png`, fullPage: true });
await pp.getByRole("link", { name: "Open a provider account" }).click();
await pp.getByLabel("You are").selectOption("organisation");
await pp.getByLabel("Provider name").fill("E2E Sunrise Schools Ltd");
await pp.getByLabel("CAC number").fill("RC 8000001");
await pp.getByLabel("Contact person").fill("Ifeoma Nnaji");
await pp.getByLabel("Email").fill(EMAIL);
await pp.getByLabel("Phone").fill("0803 555 0199");
await pp.getByLabel(/I am not a robot/).check();
await pp.getByRole("button", { name: "Open the account" }).click();
await pp.getByRole("heading", { name: "Check your email" }).waitFor();
const link = /code=([\w-]+)/.exec(latest(EMAIL, "provider-verification"))[1];
await pp.goto(`${BASE}/app/providers/verify?code=${link}`);
await pp.getByRole("button", { name: "Confirm" }).waitFor();
assert.ok(!pp.url().includes("code="), "the single-use code leaves the address bar");
await pp.getByRole("button", { name: "Confirm" }).click();
await pp.getByRole("heading", { name: "Your account is open" }).waitFor();
await providerSignIn(pp);

// 1b. A second administrator: invited by email; the invitation waits for them.
const admins = pp.getByRole("region", { name: "Administrators" });
await admins.getByLabel("Colleague's name").fill("Chidi Nnaji");
await admins.getByLabel("Their email address").fill("chidi.admin@example.ng");
await admins.getByRole("button", { name: "Invite administrator" }).click();
await admins.getByText("Invited, not yet accepted").waitFor();
await admins.getByText("Founding administrator").waitFor();

// 2. Apply for a school and upload a supporting document.
await pp.getByRole("link", { name: "Add a school" }).first().click();
await pp.getByLabel("School name").fill("E2E Sunrise Academy");
await pp.getByLabel("Nursery").check();
await pp.getByLabel("Primary").check();
await pp.getByLabel("Local government area").fill("Aba North");
await pp.getByLabel("Address", { exact: true }).fill("9 Sunrise Close");
await pp.getByLabel("Town").fill("Aba");
await pp.getByLabel("Postcode").fill("450001");
await pp.getByRole("button", { name: "Apply" }).click();
await pp.getByRole("heading", { name: "E2E Sunrise Academy" }).waitFor();
const ref = /PSR-\d{4}-\d{6}/.exec(pp.url())[0];
await pp.getByLabel("Document type").selectOption("premises");
await pp.getByLabel("File").setInputFiles(PDF);
await pp.getByRole("button", { name: "Upload" }).click();
await pp.getByText("premises.pdf", { exact: true }).waitFor();
await pp.screenshot({ path: `${SHOTS}/portal-application.png`, fullPage: true });

// 3. The State officer reviews it and asks for more information: the clock stops.
const off = await browser.newContext({ viewport: { width: 1360, height: 900 } });
const op = await off.newPage();
watch(op);
await officer(op);
await op.getByRole("link", { name: ref }).click();
await op.getByRole("heading", { name: "E2E Sunrise Academy" }).waitFor();
await op.getByText("premises.pdf", { exact: true }).waitFor();
await op.getByRole("button", { name: "Start the review" }).click();
await op.getByLabel("Ask the proprietor for more information").fill("Please upload the fire safety certificate.");
await op.getByRole("button", { name: "Ask for information" }).click();
await op.getByText(/The clock is stopped/).waitFor();
await op.screenshot({ path: `${SHOTS}/regulator-application.png`, fullPage: true });

// 4. The provider sees the request and answers.
await pp.goto(`${BASE}/app/providers/portal`);
await pp.getByText(/The regulator needs more information/).first().waitFor();
await pp.getByRole("link", { name: ref }).click();
await pp.getByLabel("Your answer").fill("The certificate is uploaded as a safety document.");
await pp.getByRole("button", { name: "Send the answer" }).click();
await pp.getByText("Information sent").waitFor();

// 5. The officer completes the review; the provider opens the school's own workspace.
await op.reload();
await op.getByRole("button", { name: "Send for site inspection" }).click();
await op.getByRole("button", { name: "Approve and register the school" }).click();
await op.getByText("Approved", { exact: true }).first().waitFor();
await op.goto(`${BASE}/app/registrations/providers`);
await op.getByRole("link", { name: "E2E Sunrise Schools Ltd" }).waitFor();
await pp.goto(`${BASE}/app/providers/portal`);
// Fees across the provider's schools (ADR-055): totals only, none billed yet.
await pp.getByRole("region", { name: "Fees across your schools" }).getByRole("cell", { name: "E2E Sunrise Academy" }).waitFor();
await pp.getByRole("button", { name: "Open the workspace of E2E Sunrise Academy" }).click();
await pp.waitForURL(`${BASE}/app/`);
await pp.locator(".inst-bar strong", { hasText: "E2E Sunrise Academy" }).waitFor();
await pp.screenshot({ path: `${SHOTS}/school-workspace.png`, fullPage: true });

// 6. The dashboard: private schools alongside government ones, and on their own.
await op.getByRole("link", { name: "Monitoring" }).click();
await op.getByRole("heading", { name: "Government Monitoring Dashboard" }).waitFor();
await op.getByText(/[0-9]+ government · [0-9]+ private/).waitFor();
await op.getByRole("cell", { name: /TEST Pilot Girls Secondary School/ }).waitFor();
await op.getByLabel("Ownership").selectOption("private");
await op.getByRole("cell", { name: /TEST Pilot Girls Secondary School/ }).waitFor({ state: "detached" });
await op.getByRole("cell", { name: /DEMO Morning Star Nursery and Primary School/ }).waitFor();
await op.getByRole("cell", { name: /E2E Sunrise Academy/ }).waitFor();
assert.equal(await op.getByRole("cell", { name: /TEST Pilot Girls Secondary School/ }).count(), 0, "government schools are filtered out");
await op.screenshot({ path: `${SHOTS}/monitoring-private.png`, fullPage: true });

// 7. The portal on a phone: no sideways scroll.
const phone = await browser.newContext({ viewport: { width: 390, height: 860 } });
const ph = await phone.newPage();
watch(ph);
await providerSignIn(ph);
const overflow = await ph.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
assert.ok(overflow <= 0, `no sideways scroll on a phone (${overflow}px)`);
await ph.screenshot({ path: `${SHOTS}/portal-phone.png`, fullPage: true });

await browser.close();
assert.deepEqual(errors, [], "no page errors");
console.log(`providers portal walk-through passed; screenshots in ${SHOTS}`);
