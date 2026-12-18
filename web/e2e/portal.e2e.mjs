// The learner portal (ADR-039): the secondary school's registrar gives Nneka (SSS 1) a student
// account; she signs in with an emailed code and sees her own learning, not the school's screens;
// a parent sees lessons and the installable app's manifest and offline page are served.
//   BASE=http://127.0.0.1:8077 DB=/tmp/e2e.db SHOTS=/tmp/shots node web/e2e/portal.e2e.mjs
import { createRequire } from "node:module";
import { execFileSync } from "node:child_process";
import { mkdirSync } from "node:fs";
import assert from "node:assert/strict";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const BASE = process.env.BASE ?? "http://127.0.0.1:8077";
const DB = process.env.DB;
const SHOTS = process.env.SHOTS ?? "/tmp/portal-shots";
mkdirSync(SHOTS, { recursive: true });
const browser = await chromium.launch();
const errors = [];
let step = 0;

async function page(name, viewport = { width: 1360, height: 900 }) {
  const ctx = await browser.newContext({ viewport });
  const p = await ctx.newPage();
  p.on("pageerror", (e) => errors.push(`${name}: ${e.message}`));
  p.on("console", (m) => m.type() === "error" && !/status of (401|403|404|409|422)/.test(m.text()) && errors.push(`${name}: ${m.text()}`));
  return { ctx, p };
}
async function run(name, p, ctx, fn) {
  try {
    await fn(p);
  } catch (e) {
    await p.screenshot({ path: `${SHOTS}/FAILED-${name}.png`, fullPage: true }).catch(() => {});
    throw e;
  } finally {
    await ctx.close();
  }
}
async function as(login, fn) {
  const { ctx, p } = await page(login);
  await p.goto(`${BASE}/app/`);
  await p.getByLabel("Organisation code").fill("NG-AB");
  await p.getByLabel("Login (development sign-in)").fill(login);
  await p.getByRole("button", { name: "Sign in", exact: true }).click();
  await p.getByRole("button", { name: "Sign out" }).waitFor();
  await run(login, p, ctx, fn);
}
async function shot(p, name) {
  step += 1;
  await p.screenshot({ path: `${SHOTS}/${String(step).padStart(2, "0")}-${name}.png`, fullPage: true });
}
/** The newest sign-in code queued for an address (the dispatcher is not running). */
function latestCode(address) {
  const out = execFileSync("python3", [
    "-c",
    "import sqlite3,sys,re; c=sqlite3.connect(sys.argv[1]); " +
      "rows=c.execute(\"select body from outbound_email where purpose='sign-in-code' and to_address=? order by created_at desc limit 1\", (sys.argv[2],)).fetchall(); " +
      "print(re.search(r'\\b(\\d{6})\\b', rows[0][0]).group(1) if rows else '')",
    DB,
    address,
  ]).toString().trim();
  assert.match(out, /^\d{6}$/, "a sign-in code was queued");
  return out;
}
async function byCode(address, home, fn, viewport) {
  const { ctx, p } = await page(address, viewport);
  await p.goto(`${BASE}/app/`);
  await p.getByLabel("Organisation code").fill("NG-AB");
  await p.getByRole("button", { name: "I am a parent, guardian or student" }).click();
  await p.getByLabel("Your email address").fill(address);
  await p.getByRole("button", { name: "Email me a code" }).click();
  await p.getByText(/has a parent or student account, a 6-digit code is on its way/).waitFor();
  await p.getByLabel("6-digit code").fill(latestCode(address));
  await p.getByRole("button", { name: "Sign in with the code" }).click();
  await p.getByRole("heading", { name: home }).waitFor();
  await run(address, p, ctx, fn);
}

// 1. The secondary school's registrar gives Nneka a student account from her record.
await as("registrar@secondary.example", async (p) => {
  await p.getByRole("link", { name: "Learners" }).click();
  await p.getByLabel("Find a learner").fill("Agu");
  await p.getByRole("button", { name: "Find" }).click();
  await p.getByRole("link", { name: /Nneka/ }).click();
  await p.getByRole("button", { name: "Give Nneka a student account" }).click();
  await p.getByLabel("Nneka's email address").fill("nneka.agu@example.org");
  await p.getByRole("button", { name: "Give account" }).click();
  await p.getByText("Has a student account (nneka.agu@example.org)").waitFor();
  await shot(p, "registrar-student-account");
});

// 2. Nneka signs in with an emailed code, on a phone: her own learning, nothing of the school's.
await byCode(
  "nneka.agu@example.org",
  "My learning",
  async (p) => {
    await p.getByRole("heading", { name: "My subjects" }).waitFor();
    await p.getByText("Biology").first().waitFor();
    await p.getByText(/SSS 1 Science|SSS1 Science/).first().waitFor();
    await p.getByRole("heading", { name: "Attendance", exact: true }).waitFor();
    await p.getByRole("region", { name: "Lessons this term" }).waitFor();
    assert.equal(await p.getByRole("link", { name: "Records" }).count(), 0, "students see the portal, not the records");
    assert.equal(await p.getByRole("link", { name: "Learners" }).count(), 0, "students see the portal, not the school's screens");
    assert.equal(await p.getByRole("link", { name: "My children" }).count(), 0);
    await p.getByRole("link", { name: "Messages" }).waitFor();
    const wide = await p.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
    assert.equal(wide, false, "My learning fits a phone");
    await shot(p, "student-my-learning");
  },
  { width: 390, height: 844 },
);

// 3. A parent sees their child's lessons this term alongside the report cards.
await byCode("parent.ibe@example.com", "My children", async (p) => {
  await p.getByRole("region", { name: /Lessons for/ }).first().waitFor();
  await shot(p, "parent-lessons");
});

// 4. The installable app: the manifest and the offline page are served, and the page links them.
{
  const { ctx, p } = await page("pwa");
  await run("pwa", p, ctx, async () => {
    const m = await p.request.get(`${BASE}/app/manifest.webmanifest`);
    assert.equal(m.status(), 200);
    assert.match(m.headers()["content-type"], /manifest\+json/);
    const manifest = await m.json();
    assert.equal(manifest.start_url, "/app/");
    assert.equal(manifest.display, "standalone");
    assert.equal((await p.request.get(`${BASE}/app/icons/icon-512.png`)).status(), 200);
    const off = await p.request.get(`${BASE}/app/offline.html`);
    assert.equal(off.status(), 200);
    assert.match(await off.text(), /You are offline/);
    await p.goto(`${BASE}/app/`);
    assert.equal(await p.locator('link[rel="manifest"]').getAttribute("href"), "/app/manifest.webmanifest");
    const registered = await p.evaluate(async () => {
      await navigator.serviceWorker.ready;
      return (await navigator.serviceWorker.getRegistration("/app/"))?.active?.scriptURL ?? "";
    });
    assert.match(registered, /\/app\/sw\.js$/);
  });
}

await browser.close();
assert.deepEqual(errors, [], `no page errors:\n${errors.join("\n")}`);
console.log(`portal walk-through passed; ${step} screenshots in ${SHOTS}`);
