// Fees (ADR-033): the bursar prepares the first-term billing run, the head approves it, the
// bursar issues the invoices and records a bank payment; a parent then pays the rest online
// through the development payment page and sees the receipt.
// Runs after school.e2e.mjs (Primary 4A's pupils).
//   BASE=http://127.0.0.1:8077 SHOTS=/tmp/shots node web/e2e/fees.e2e.mjs
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
import assert from "node:assert/strict";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const BASE = process.env.BASE ?? "http://127.0.0.1:8077";
const SHOTS = process.env.SHOTS ?? "/tmp/fees-shots";
mkdirSync(SHOTS, { recursive: true });
const browser = await chromium.launch();
const errors = [];
let step = 0;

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

// 1. The bursar prepares the first-term run.
await as("bursar@central.example", async (p) => {
  await p.getByRole("link", { name: "Fees", exact: true }).click();
  await p.getByRole("tab", { name: "Billing runs" }).click();
  await p.getByLabel("Term").selectOption({ label: "First term, 2026/2027" });
  await p.getByLabel("Pay by").fill("2026-10-15");
  await p.getByRole("button", { name: "Prepare billing run" }).click();
  await p.getByText(/families pay/).waitFor();
  await p.getByText(/^preview$/i).waitFor();
  await shot(p, "bursar-preview");
  // The preparer cannot approve their own run: the button is there, the API refuses.
  await p.getByRole("button", { name: "Approve" }).click();
  await p.getByRole("alert").waitFor();
});

// 2. The head approves it.
await as("head@central.example", async (p) => {
  await p.getByRole("link", { name: "Fees", exact: true }).click();
  await p.getByRole("tab", { name: "Billing runs" }).click();
  await p.getByRole("button", { name: "Approve" }).click();
  await p.getByText(/^approved$/i).waitFor();
});

// 3. The bursar issues the invoices and records a bank transfer for Uchenna.
let invoiceNumber = "";
await as("bursar@central.example", async (p) => {
  await p.getByRole("link", { name: "Fees", exact: true }).click();
  await p.getByRole("tab", { name: "Billing runs" }).click();
  await p.getByRole("button", { name: "Issue invoices" }).click();
  await p.getByText(/invoices issued/).waitFor();
  await p.getByRole("tab", { name: "Invoices" }).click();
  const row = p.getByRole("row", { name: /Ibe/ });
  invoiceNumber = (await row.getByRole("button").first().textContent()).trim();
  assert.match(invoiceNumber, /^INV-\d{4}-\d+$/);
  await row.getByRole("button").first().click();
  await p.getByRole("cell", { name: "Tuition" }).waitFor();
  await shot(p, "bursar-invoice");
  await p.getByRole("tab", { name: "Payments" }).click();
  await p.getByLabel("How").selectOption("bank_transfer");
  await p.getByLabel("Amount (₦)").fill("10,000");
  await p.getByLabel("Bank or teller reference").fill("FBN-778812");
  await p.getByLabel("Invoice number").fill(invoiceNumber);
  await p.getByLabel("Paid by").fill("Parent Ibe");
  await p.getByRole("button", { name: "Record and receipt" }).click();
  await p.getByText(/Receipt RCT-\d{4}-\d+ for ₦10,000.00/).waitFor();
  await shot(p, "bursar-receipt");
});

// 3b. The bursar sets where the school's money goes (ADR-055): its own accounts and channels.
await as("bursar@central.example", async (p) => {
  await p.getByRole("link", { name: "Fees", exact: true }).click();
  await p.getByRole("tab", { name: "Payment account" }).click();
  for (const c of ["Card or bank app", "Bank transfer", "Cash or teller deposit"]) await p.getByLabel(c).check();
  await p.getByLabel("Paystack secret key").fill("sk_test_" + "e2e".repeat(10));
  await p.getByLabel("Bank", { exact: true }).fill("First Bank");
  await p.getByLabel("Account name").fill("Central School Aba");
  await p.getByLabel("Account number (NUBAN)").fill("0123456789");
  await p.getByRole("button", { name: "Save" }).click();
  // Where the money goes is a two-person change (ADR-062): it waits for the head.
  await p.getByText(/Saved for approval/).waitFor();
  await p.getByRole("region", { name: "Payment account change waiting for approval" }).waitFor();
  assert.equal(await p.getByRole("button", { name: "Approve change" }).count(), 0, "the bursar cannot approve");
  assert.equal(await p.getByText("sk_test_").count(), 0, "the secret is never shown again");
  await shot(p, "bursar-payment-account-waiting");
});

// 3c. The head checks the details and approves; only now does the money go there.
await as("head@central.example", async (p) => {
  await p.getByRole("link", { name: "Fees", exact: true }).click();
  await p.getByRole("tab", { name: "Payment account" }).click();
  await p.getByRole("region", { name: "Payment account change waiting for approval" }).waitFor();
  await shot(p, "head-approves-payment-account");
  await p.getByRole("button", { name: "Approve change" }).click();
  await p.getByText(/Stored \(ends /).waitFor();
  assert.equal(await p.getByText("sk_test_").count(), 0, "the secret is never shown again");
  await shot(p, "bursar-payment-account");
});

// 4. Uchenna's parent tells the school about a teller deposit; it is pending, not paid.
await as("parent.ibe@example.com", async (p) => {
  await p.getByRole("link", { name: "Fees", exact: true }).click();
  await p.getByRole("heading", { name: /Ibe/ }).waitFor();
  await p.getByText("₦15,000.00").first().waitFor(); // ₦25,000 tuition less ₦10,000 paid
  await shot(p, "parent-fees");
  await p.getByRole("button", { name: "I have paid by cash or teller deposit" }).click();
  await p.getByLabel("Amount paid (₦)").fill("5,000");
  await p.getByLabel("Teller number").fill("TLR-445566");
  await p.getByRole("button", { name: "Send to the school" }).click();
  await p.getByText(/waiting for the school to confirm/).waitFor();
  await p.getByText("₦15,000.00").first().waitFor(); // still owed until authorised
  await shot(p, "parent-deposit-pending");
});

// 5. The bursar checks it against the statement and authorises it: a receipt at once.
await as("bursar@central.example", async (p) => {
  await p.getByRole("link", { name: "Fees", exact: true }).click();
  await p.getByRole("tab", { name: "Deposits to authorise" }).click();
  await p.getByRole("button", { name: "Authorise TLR-445566" }).click();
  await p.getByText("Nothing here").waitFor();
  await p.getByRole("tab", { name: "Reconciliation" }).click();
  await p.getByRole("cell", { name: "Cash" }).waitFor();
  await shot(p, "bursar-reconciliation");
});

// 6. The parent pays the rest by card and sees the receipts.
await as("parent.ibe@example.com", async (p) => {
  await p.getByRole("link", { name: "Fees", exact: true }).click();
  await p.getByRole("heading", { name: /Ibe/ }).waitFor();
  await p.getByRole("button", { name: "Pay ₦10,000.00" }).click();
  await p.getByRole("heading", { name: "Development payment page" }).waitFor();
  await p.getByRole("button", { name: "Complete test payment" }).click();
  await p.getByText(/Thank you/).waitFor();
  await p.locator(".status", { hasText: /^paid$/i }).waitFor();
  assert.equal(await p.getByText(/^RCT-/).count(), 3, "three receipts: transfer, deposit, card");
  await shot(p, "parent-paid");
});

await browser.close();
assert.deepEqual(errors, [], "no page errors");
console.log(`fees walk-through passed; screenshots in ${SHOTS}`);
