// Army education (ADR-049): the Depot Nigerian Army Nursery and Primary School, Osogbo, run day
// to day. Each member of staff signs in at the school and opens every module their post gives
// them (head teacher, assistant head, registrar, bursar, safeguarding lead, SEND coordinator,
// pastoral lead, records officer, the Primary 4A class teacher and a parent), then the Army's own
// officers open theirs (the Education Corps, the Directorate, its inspector, HR and finance, the
// curriculum and certificate authorities, SEND, archives and data protection). Every page must
// load without an error, and each one is photographed.
//   BASE=http://127.0.0.1:8077 SHOTS=/tmp/shots node web/e2e/army-depot.e2e.mjs
import { createRequire } from "node:module";
import { mkdirSync, writeFileSync } from "node:fs";
import assert from "node:assert/strict";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const BASE = process.env.BASE ?? "http://127.0.0.1:8077";
const SHOTS = process.env.SHOTS ?? "/tmp/army-depot-shots";
mkdirSync(SHOTS, { recursive: true });
const browser = await chromium.launch();
const errors = [];
const visited = [];
let step = 0;

const PEOPLE = [
  ["head.depot@army.example", "Head teacher"],
  ["admin.depot@army.example", "Assistant head (administration)"],
  ["registrar.depot@army.example", "Registrar"],
  ["bursar.depot@army.example", "Bursar"],
  ["teacher.p4a.depot@army.example", "Class teacher, Primary 4A"],
  ["dsl.depot@army.example", "Safeguarding lead"],
  ["senco.depot@army.example", "SEND coordinator"],
  ["pastoral.depot@army.example", "Pastoral lead"],
  ["records.depot@army.example", "Records officer"],
  ["commander.naec@army.example", "Commander, Education Corps"],
  ["director.dcss@army.example", "Director, Command Schools"],
  ["esd.mod@army.example", "MoD Education Services"],
  ["inspector.dcss@army.example", "Inspector of Command Schools"],
  ["hr.dcss@army.example", "Command Schools HR"],
  ["finance.dcss@army.example", "Command Schools finance"],
  ["curriculum@army.example", "Army curriculum authority"],
  ["certificates@army.example", "Army certificate authority"],
  ["send@army.example", "Army SEND officer"],
  ["archives@army.example", "Army archives"],
  ["dpo@army.example", "Army data protection"],
];

const slug = (t) => t.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");

async function settle(p) {
  await p.waitForLoadState("networkidle").catch(() => {});
  await p.locator(".loading").first().waitFor({ state: "detached", timeout: 15000 }).catch(() => {});
  await p.waitForTimeout(150);
}

async function walk(login, role) {
  const ctx = await browser.newContext({ viewport: { width: 1360, height: 900 } });
  const p = await ctx.newPage();
  p.on("pageerror", (e) => errors.push(`${login}: ${e.message}`));
  p.on("console", (m) => m.type() === "error" && !/status of (401|403|404|409|422)/.test(m.text()) && errors.push(`${login}: ${m.text()}`));
  try {
    await p.goto(`${BASE}/app/`);
    await p.getByLabel("Organisation code").fill("NG-ARMY");
    await p.getByLabel("Login (development sign-in)").fill(login);
    await p.getByRole("button", { name: "Sign in", exact: true }).click();
    await p.getByRole("button", { name: "Sign out" }).waitFor();
    await settle(p);
    step += 1;
    const who = String(step).padStart(2, "0");
    await p.screenshot({ path: `${SHOTS}/${who}-00-${slug(role)}-home.png`, fullPage: true });
    const nav = p.getByRole("navigation", { name: "Main" });
    const labels = (await nav.getByRole("link").allInnerTexts()).map((t) => t.replace(/\s+\d+\+?$/, "").trim());
    let n = 0;
    for (const label of labels) {
      if (!label || label === "Records") continue;
      await nav.getByRole("link", { name: label, exact: false }).first().click();
      await settle(p);
      const alerts = await p.locator(".note-error").allInnerTexts();
      if (alerts.length) errors.push(`${login} ${label}: ${alerts.join(" | ")}`);
      n += 1;
      await p.screenshot({ path: `${SHOTS}/${who}-${String(n).padStart(2, "0")}-${slug(role)}-${slug(label)}.png`, fullPage: true });
      visited.push(`${role}: ${label}`);
    }
  } catch (e) {
    await p.screenshot({ path: `${SHOTS}/FAILED-${slug(login)}.png`, fullPage: true }).catch(() => {});
    throw e;
  } finally {
    await ctx.close();
  }
}

for (const [login, role] of PEOPLE) await walk(login, role);
await browser.close();
writeFileSync(`${SHOTS}/visited.txt`, visited.join("\n") + "\n");
assert.deepEqual(errors, []);
console.log(`army-depot: ${visited.length} pages for ${PEOPLE.length} people, ${step} sign-ins, in ${SHOTS}`);
