// Staff access and privileges (ADR-057). The head gives the cook (non-teaching) and a teacher
// accounts and roles, asks for a school administrator role (which waits for a second
// administrator), and suspends and restores an account; the State officer approves the request;
// the suspended person cannot sign in. The roles catalogue, and the page on a phone.
//   BASE=http://127.0.0.1:8077 SHOTS=/tmp/shots node web/e2e/access.e2e.mjs
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
import assert from "node:assert/strict";

const require = createRequire(import.meta.url);
const { chromium, devices } = require("playwright");
const BASE = process.env.BASE ?? "http://127.0.0.1:8077";
const SHOTS = process.env.SHOTS ?? "/tmp/access-shots";
mkdirSync(SHOTS, { recursive: true });
const browser = await chromium.launch();
const errors = [];
let step = 0;

async function signIn(p, login) {
  await p.goto(`${BASE}/app/`);
  await p.getByLabel("Organisation code").fill("NG-AB");
  await p.getByLabel("Login (development sign-in)").fill(login);
  await p.getByRole("button", { name: "Sign in", exact: true }).click();
}
async function as(login, fn, options = { viewport: { width: 1360, height: 900 } }) {
  const ctx = await browser.newContext(options);
  const p = await ctx.newPage();
  p.on("pageerror", (e) => errors.push(`${login}: ${e.message}`));
  p.on("console", (m) => m.type() === "error" && !/status of (401|403|404|409|422)/.test(m.text()) && errors.push(`${login}: ${m.text()}`));
  try {
    await signIn(p, login);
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
function person(p, name) {
  return p.getByRole("listitem").filter({ has: p.getByText(name, { exact: true }) }).first();
}

// 1. The head gives accounts and roles.
await as("head@central.example", async (p) => {
  await p.getByRole("link", { name: "Staff access" }).click();
  await p.getByRole("heading", { name: "Staff access" }).waitFor();
  await p.getByLabel("Staff", { exact: true }).selectOption("non_teaching");
  const cook = person(p, "Bola Ade");
  await cook.getByRole("button", { name: "Manage access" }).click();
  await cook.getByLabel("Work email address").fill("bola.ade@central.example");
  await cook.getByLabel("First role").selectOption("NTS");
  await cook.getByLabel("Reason").fill("Kitchen staff: day book");
  await cook.getByRole("button", { name: "Make the account" }).click();
  await cook.getByText("Done: the role is theirs now.").waitFor();
  await cook.getByText("Non-teaching staff (TEST Central School Aba)").waitFor();
  await shot(p, "head-cook-account");

  await p.getByLabel("Staff", { exact: true }).selectOption("teaching");
  const uche = person(p, "Uche Nwosu");
  await uche.getByRole("button", { name: "Manage access" }).click();
  await uche.getByLabel("Work email address").fill("uche.nwosu@central.example");
  await uche.getByLabel("First role").selectOption("TCH");
  await uche.getByLabel("Reason").fill("Primary 4 class teacher");
  await uche.getByRole("button", { name: "Make the account" }).click();
  await uche.getByText("Done: the role is theirs now.").waitFor();
  await uche.getByLabel("Role", { exact: true }).selectOption("IADM");
  await uche.getByLabel("Reason", { exact: true }).fill("Runs the school office");
  await uche.getByRole("button", { name: "Give the role" }).click();
  await uche.getByText("Sent for approval: a second administrator must approve this role.").waitFor();
  await shot(p, "head-teacher-and-request");

  await p.getByRole("tab", { name: "Approvals" }).click();
  await p.getByText("Your request: another administrator decides.").waitFor();
  await p.getByRole("tab", { name: "Roles and privileges" }).click();
  await p.getByRole("heading", { name: "Non-teaching staff" }).waitFor();
  await p.getByText("Education administrator (LGEA, zone or board)").click();
  await shot(p, "roles");
});

// 2. The State officer approves the administrator role.
await as("dps@abia.example", async (p) => {
  await p.goto(`${BASE}/app/access?tab=approvals`);
  await p.getByText("Institution administrator for Uche Nwosu").waitFor();
  await p.getByRole("button", { name: "Approve" }).click();
  await p.getByText("Nothing waiting").waitFor();
});

// 3. The head suspends the cook's account; the cook cannot sign in; then restores it.
await as("head@central.example", async (p) => {
  await p.goto(`${BASE}/app/access`);
  const uche = person(p, "Uche Nwosu");
  await uche.getByText(/Institution administrator \(TEST Central School Aba\)/).waitFor();
  await p.getByLabel("Staff", { exact: true }).selectOption("non_teaching");
  const cook = person(p, "Bola Ade");
  await cook.getByRole("button", { name: "Manage access" }).click();
  await cook.getByLabel("Reason to withdraw a role or suspend").fill("Under investigation");
  await cook.getByRole("button", { name: "Suspend the account" }).click();
  await cook.getByRole("button", { name: "Restore the account" }).waitFor();
});
{
  const ctx = await browser.newContext();
  const p = await ctx.newPage();
  await signIn(p, "bola.ade@central.example");
  await p.getByRole("alert").waitFor();
  assert.equal(await p.getByRole("button", { name: "Sign out" }).count(), 0);
  await ctx.close();
}
await as(
  "head@central.example",
  async (p) => {
    await p.goto(`${BASE}/app/access?tab=staff`);
    await p.getByLabel("Staff", { exact: true }).selectOption("non_teaching");
    const cook = person(p, "Bola Ade");
    await cook.getByRole("button", { name: "Manage access" }).click();
    await cook.getByLabel("Reason to withdraw a role or suspend").fill("Cleared");
    await cook.getByRole("button", { name: "Restore the account" }).click();
    await cook.getByRole("button", { name: "Suspend the account" }).waitFor();
    const overflow = await p.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    assert.ok(overflow <= 0, `phone: no sideways scroll (${overflow}px)`);
    await shot(p, "head-restored-phone");
  },
  { ...devices["Pixel 7"] },
);
await as("bola.ade@central.example", async (p) => {
  await p.getByRole("link", { name: "Daybook" }).waitFor();
});

await browser.close();
assert.deepEqual(errors, []);
console.log(`access walk-through passed (${step} screenshots in ${SHOTS})`);
