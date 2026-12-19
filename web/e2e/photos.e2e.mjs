// Passport photos after registration (ADR-066): the registrar sees learners with no photo,
// adds one; the head (not the uploader) approves it and it becomes current. Desktop and phone.
//   BASE=http://127.0.0.1:8077 FIXTURES=web/e2e/fixtures SHOTS=/tmp/shots node web/e2e/photos.e2e.mjs
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
import assert from "node:assert/strict";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const BASE = process.env.BASE ?? "http://127.0.0.1:8077";
const FIXTURES = process.env.FIXTURES ?? "web/e2e/fixtures";
const SHOTS = process.env.SHOTS ?? "/tmp/photos-shots";
mkdirSync(SHOTS, { recursive: true });
const browser = await chromium.launch();
const errors = [];
let step = 0;
const PHONE = { width: 390, height: 844 };
const DESKTOP = { width: 1360, height: 900 };

async function as(login, fn, viewport = DESKTOP) {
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
    await p.goto(`${BASE}/app/photos`);
    await p.getByRole("heading", { name: "Passport photos", exact: true }).waitFor();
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

let who = "";
await as("registrar@central.example", async (p) => {
  const learners = p.getByRole("region", { name: "Learners photos" });
  await learners.getByText("on roll").waitFor();
  await shot(p, "registrar-photos");
  const add = p.getByLabel(/^Add a photo for /).first();
  const name = (await p.getByRole("row").nth(1).getByRole("cell").first().textContent()).replace(/(Learner|Staff)$/, "").trim();
  who = name;
  await add.setInputFiles(`${FIXTURES}/passport-demo.jpg`);
  await p.getByLabel("Show").selectOption("pending");
  await p.getByRole("cell", { name: new RegExp(who) }).first().waitFor();
  await shot(p, "registrar-photo-waiting");
  assert.equal(await p.getByRole("button", { name: `Approve ${who}'s photo` }).count(), 1, "the registrar sees it");
  await p.getByRole("button", { name: `Approve ${who}'s photo` }).click();
  await p.getByText(/someone other than the uploader/).waitFor(); // maker-checker
});
for (const [vp, suffix] of [
  [DESKTOP, ""],
  [PHONE, "-phone"],
]) {
  await as(
    "head@central.example",
    async (p) => {
      await p.getByRole("region", { name: "Staff photos" }).getByText("on roll").waitFor();
      if (suffix === "") {
        await p.getByLabel("Show").selectOption("pending");
        await p.getByRole("img", { name: `New photo of ${who}` }).waitFor();
        await shot(p, "head-approve");
        await p.getByRole("button", { name: `Approve ${who}'s photo` }).click();
        await p.getByLabel("Show").selectOption("current");
        await p.getByRole("cell", { name: new RegExp(who) }).first().waitFor();
      }
      await shot(p, `head-photos${suffix}`);
    },
    vp,
  );
}
await browser.close();
assert.deepEqual(errors, [], "no page errors");
console.log(`photos walk-through passed; screenshots in ${SHOTS}`);
