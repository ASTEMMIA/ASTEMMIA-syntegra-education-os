// Certificate 360 (ADR-047): the State's certificate authority keeps the qualification; Central
// School's registrar opens the Primary 6 award list, awards Emeka by exception with a reason and
// submits it; the authority approves and the certificates are signed and issued; Adaeze's
// mother downloads hers on her phone and sees it in Adaeze's whole record; an employer checks it
// on the public page; a reissue is asked for and decided by a second officer.
//   BASE=http://127.0.0.1:8077 SHOTS=/tmp/shots node web/e2e/certificates.e2e.mjs
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
import assert from "node:assert/strict";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const BASE = process.env.BASE ?? "http://127.0.0.1:8077";
const SHOTS = process.env.SHOTS ?? "/tmp/certificates-shots";
mkdirSync(SHOTS, { recursive: true });
const browser = await chromium.launch();
const errors = [];
let step = 0;
const PHONE = { width: 390, height: 844 };

function watch(p) {
  p.on("pageerror", (e) => errors.push(e.message));
  p.on("console", (m) => m.type() === "error" && !/status of (401|403|404|409|422|429)/.test(m.text()) && errors.push(m.text()));
}
async function as(login, fn, viewport = { width: 1360, height: 900 }) {
  const ctx = await browser.newContext({ viewport, acceptDownloads: true });
  const p = await ctx.newPage();
  watch(p);
  await p.goto(`${BASE}/app/`);
  await p.getByLabel("Organisation code").fill("NG-AB");
  await p.getByLabel("Login (development sign-in)").fill(login);
  await p.getByRole("button", { name: "Sign in", exact: true }).click();
  await p.getByRole("button", { name: "Sign out" }).waitFor();
  try {
    return await fn(p);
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

// 1. The certificate authority: the qualification and its rules; a micro-credential is added.
await as("certificates@abia.example", async (p) => {
  await p.getByRole("link", { name: "Certificates" }).click();
  const quals = p.getByRole("region", { name: "Qualifications" });
  await quals.getByText("Primary School Leaving Certificate").waitFor();
  await quals.getByText("Must pass ENG, MTH").waitFor();
  const add = p.getByRole("form", { name: "Add a qualification" });
  await add.getByLabel("Code").fill("READ-CHAMP");
  await add.getByLabel("Name").fill("Reading champion");
  await add.getByLabel("Kind").selectOption("micro_credential");
  await add.getByLabel("Description").fill("Awarded to pupils who read to younger classes every week for a term.");
  await add.getByRole("button", { name: "Add" }).click();
  await quals.getByText("Awarded on nomination by the school").waitFor();
  await shot(p, "authority-keeps-qualifications-and-rules");
});

// 2. The registrar opens the award list: the eligibility check for each pupil, an exception with
//    its reason, and the list submitted.
await as("registrar@central.example", async (p) => {
  await p.getByRole("link", { name: "Certificates" }).click();
  const open = p.getByRole("form", { name: "Open an award list" });
  await open.getByLabel("Award").selectOption({ label: "Primary School Leaving Certificate" });
  await open.getByRole("button", { name: "Open and check eligibility" }).click();
  await p.getByRole("link", { name: "Primary School Leaving Certificate" }).click();
  const emeka = p.getByRole("article", { name: "Emeka Nwosu" });
  await emeka.getByText(/Attendance of at least 75%: 52%/).waitFor();
  await p.getByRole("article", { name: "Adaeze Eze" }).getByText("Meets the rules").waitFor();
  await shot(p, "registrar-sees-the-eligibility-check");
  await emeka.getByLabel("Reason").fill("In hospital for five weeks in the second term; doctor's letter on file.");
  await emeka.getByRole("button", { name: "Award" }).click();
  await emeka.getByText("by exception").waitFor();
  await p.getByRole("button", { name: "Submit to the certificate authority" }).click();
  await p.getByText("Submitted").first().waitFor();
  await shot(p, "registrar-submits-with-an-exception");
});

// 3. The authority approves the list: two certificates signed and issued.
const number = await as("certificates@abia.example", async (p) => {
  await p.getByRole("link", { name: "Certificates" }).click();
  await p.getByRole("link", { name: "Primary School Leaving Certificate" }).click();
  await p.getByText("against the eligibility check").waitFor();
  await p.getByRole("button", { name: "Approve and issue" }).click();
  const link = p.getByRole("article", { name: "Adaeze Eze" }).getByRole("link", { name: /^NG-AB-/ });
  await link.waitFor();
  await shot(p, "authority-approves-and-issues");
  return (await link.textContent()).trim();
});

// 4. Adaeze's mother: the certificate on her phone, the PDF, and Adaeze's whole record.
const verifyQuery = await as(
  "parent.eze@example.com",
  async (p) => {
    await p.getByRole("link", { name: "Certificates" }).click();
    const card = p.getByRole("article", { name: "Primary School Leaving Certificate" });
    await card.getByText(number).waitFor();
    const [pdf] = await Promise.all([p.waitForEvent("download"), card.getByRole("button", { name: "Download certificate (PDF)" }).click()]);
    assert.equal(pdf.suggestedFilename(), `${number}.pdf`);
    await shot(p, "parent-downloads-the-certificate");
    await card.getByRole("link", { name: "Primary School Leaving Certificate" }).click();
    const href = await p.getByRole("link", { name: /\/app\/verify\?/ }).getAttribute("href");
    await p.getByRole("link", { name: "My children" }).click();
    await p.getByRole("link", { name: "Whole record" }).first().click();
    await p.getByRole("region", { name: "Certificates" }).getByText(new RegExp(number)).waitFor();
    await shot(p, "certificate-in-the-whole-record");
    return href.slice(href.indexOf("?"));
  },
  PHONE,
);

// 5. An employer checks it on the public page, with no account: the QR code's address.
{
  const ctx = await browser.newContext({ viewport: PHONE });
  const p = await ctx.newPage();
  watch(p);
  await p.goto(`${BASE}/app/verify${verifyQuery}`);
  await p.getByRole("button", { name: "Check" }).click();
  await p.getByRole("status", { name: "Result" }).getByText(/^Valid\. Primary School Leaving Certificate, awarded to A\. E\./).waitFor();
  await shot(p, "public-check-valid");
  await p.getByLabel("Code").fill("WRONGCODE2");
  await p.getByRole("button", { name: "Check" }).click();
  await p.getByText(/No certificate has that number and code/).waitFor();
  await ctx.close();
}

// 6. A reissue: the registrar asks, the second officer decides; the old number is superseded.
await as("registrar@central.example", async (p) => {
  await p.getByRole("link", { name: "Certificates" }).click();
  await p.getByRole("link", { name: "Certificates held" }).click();
  await p.getByRole("link", { name: "Primary School Leaving Certificate" }).first().waitFor();
  await p.getByRole("article").filter({ hasText: number }).getByRole("link", { name: "Primary School Leaving Certificate" }).click();
  const ask = p.getByRole("form", { name: "Ask for a reissue or revocation" });
  await ask.getByLabel("Reason").fill("The certificate was lost in a flood.");
  await ask.getByLabel("Evidence").fill("Police report 2026/114 and a letter from the family.");
  await ask.getByRole("button", { name: "Send to the authority" }).click();
  await p.getByText(/Reissue asked by/).waitFor();
});
await as("certificates2@abia.example", async (p) => {
  await p.getByRole("link", { name: "Certificates" }).click();
  await p.getByRole("link", { name: "Reissue and revocation requests" }).click();
  const req = p.getByRole("article", { name: `reissue ${number}` });
  await req.getByLabel("Note").fill("Reissue on the police report.");
  await shot(p, "second-officer-decides-a-reissue");
  await req.getByRole("button", { name: "Approve" }).click();
  await p.getByText("Nothing waiting").waitFor();
});
{
  const ctx = await browser.newContext({ viewport: PHONE });
  const p = await ctx.newPage();
  watch(p);
  await p.goto(`${BASE}/app/verify${verifyQuery}`);
  await p.getByRole("button", { name: "Check" }).click();
  await p.getByText(/^Replaced by a newer certificate/).waitFor();
  await shot(p, "public-check-superseded");
  await ctx.close();
}

await browser.close();
assert.deepEqual(errors, [], `browser errors:\n${errors.join("\n")}`);
console.log(`certificates walk-through passed: ${step} screenshots in ${SHOTS}`);
