// Army education (ADR-049): an Education Corps officer signs in to the Nigerian Army, sees the
// whole estate (143 schools, colleges and training institutions) by body and formation, filters
// it to Training and Doctrine Command and to the records still to confirm, opens the nursing
// college's record with its sources, and opens the Depot Nigerian Army Nursery and Primary School,
// Osogbo, with its classes from Creche to Primary 5 (three arms a year). Then the Army performance
// dashboard: every school from attendance to examinations, by body and type.
//   BASE=http://127.0.0.1:8077 SHOTS=/tmp/shots node web/e2e/army.e2e.mjs
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
import assert from "node:assert/strict";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const BASE = process.env.BASE ?? "http://127.0.0.1:8077";
const SHOTS = process.env.SHOTS ?? "/tmp/army-shots";
mkdirSync(SHOTS, { recursive: true });
const browser = await chromium.launch();
const errors = [];
let step = 0;

async function shot(p, name) {
  step += 1;
  await p.screenshot({ path: `${SHOTS}/${String(step).padStart(2, "0")}-${name}.png`, fullPage: true });
}

const ctx = await browser.newContext({ viewport: { width: 1360, height: 900 } });
const p = await ctx.newPage();
p.on("pageerror", (e) => errors.push(e.message));
p.on("console", (m) => m.type() === "error" && !/status of (401|403|404)/.test(m.text()) && errors.push(m.text()));
try {
  await p.goto(`${BASE}/app/`);
  await p.getByLabel("Organisation code").fill("NG-ARMY");
  await p.getByLabel("Login (development sign-in)").fill("commander.naec@army.example");
  await p.getByRole("button", { name: "Sign in", exact: true }).click();
  await p.getByRole("button", { name: "Sign out" }).waitFor();

  // 1. The estate: four education bodies, ten formations, 143 schools and institutions.
  await p.getByRole("link", { name: "Army education" }).click();
  await p.getByRole("heading", { name: "Army education" }).waitFor();
  const bodies = p.getByRole("region", { name: "Education bodies" });
  await bodies.getByText("Nigerian Army Education Corps").waitFor();
  await bodies.getByText("Directorate of Command Schools Services").waitFor();
  await bodies.getByText("Ministry of Defence, Education Services Department").waitFor();
  await bodies.getByText("Training and Doctrine Command").waitFor();
  await p.locator(".tile", { hasText: "Records confirmed" }).getByText("89", { exact: true }).waitFor();
  await p.getByText("54 still to confirm").waitFor();
  const list = p.getByRole("region", { name: "Schools and institutions" });
  for (const name of [
    "Depot Nigerian Army Nursery and Primary School",
    "Nigerian Army College of Education",
    "Nigerian Army University Biu",
    "Nigerian Defence Academy",
    "Armed Forces Command and Staff College",
    "National Defence College",
  ])
    await list.getByRole("link", { name, exact: true }).waitFor();
  await list.getByText("(143 of 143)").waitFor();
  await shot(p, "army-estate");

  // 2. Training and Doctrine Command: its training, corps and medical schools.
  await list.getByLabel("Body").selectOption("TRADOC");
  await list.getByText("(28 of 143)").waitFor();
  await list.getByRole("link", { name: "Nigerian Army School of Infantry" }).waitFor();
  await shot(p, "army-estate-tradoc");

  // 3. Every record still to confirm, across the bodies.
  await list.getByLabel("Body").selectOption("");
  await list.getByLabel("Record").selectOption("to_confirm");
  await list.getByText("(54 of 143)").waitFor();
  await shot(p, "army-estate-to-confirm");

  // 4. A medical school's record: confirmed, with its sources.
  await list.getByLabel("Record").selectOption("");
  await list.getByLabel("Search").fill("nursing");
  await list.getByRole("link", { name: "Nigerian Army College of Nursing, Yaba" }).click();
  const record = p.getByRole("region", { name: "Record" });
  await record.getByText("Confirmed").waitFor();
  await record.getByRole("link").first().waitFor();
  await shot(p, "army-college-of-nursing");
  await p.getByRole("link", { name: "All Army schools" }).click();
  await p.getByRole("heading", { name: "Army education" }).waitFor();

  // 5. The Depot school, Osogbo: its profile and its 19 classes.
  await list.getByRole("link", { name: "Depot Nigerian Army Nursery and Primary School" }).click();
  await p.getByText("Oke Baale Street, Osogbo, Osun State 230211, Nigeria").waitFor();
  const classes = p.getByRole("region", { name: "Classes" });
  await classes.getByText("(19 classes)").waitFor();
  for (const year of ["Creche", "Nursery 1", "Nursery 2", "Kindergarten 1", "Primary 5"])
    await classes.getByRole("cell", { name: year, exact: true }).waitFor();
  await classes.getByText("Primary 5A, Primary 5B, Primary 5C").waitFor();
  await shot(p, "depot-school-classes");

  // 6. Back to the estate, and the National Defence College in Abuja.
  await p.getByRole("link", { name: "All Army schools" }).click();
  await p.getByRole("link", { name: "National Defence College", exact: true }).click();
  await p.getByRole("heading", { name: "National Defence College" }).waitFor();
  await p.getByText("Abuja Municipal, Federal Capital Territory").waitFor();
  await shot(p, "national-defence-college");

  // 7. The Army performance dashboard: every school from attendance and lectures to examinations.
  await p.getByRole("link", { name: "Army dashboard" }).click();
  await p.getByRole("heading", { name: "Army performance dashboard" }).waitFor();
  // Five schools, and the Army College of Education with its students (ADR-051).
  await p.getByText("6 of 143", { exact: true }).waitFor();
  const every = p.getByRole("region", { name: "Every school" });
  for (const name of ["Command Secondary School, Kaduna", "Depot Nigerian Army Nursery and Primary School"])
    await every.getByRole("link", { name }).waitFor();
  await p.getByRole("region", { name: "By body" }).getByText("Training and Doctrine Command").waitFor();
  // Lectures delivered in the classroom and online, linked from the learning system (ADR-050).
  await p.getByRole("region", { name: "Headline figures" }).getByText("Lectures, 30 days").waitFor();
  await every.getByRole("columnheader", { name: "Lecture attendance" }).waitFor();
  await shot(p, "army-performance-dashboard");

  // 8. The schools not yet reporting, and one school's results to date.
  await every.getByLabel("Show").selectOption("quiet");
  await every.getByText("(137 shown)").waitFor();
  await shot(p, "army-performance-not-yet-reporting");
} catch (e) {
  await p.screenshot({ path: `${SHOTS}/FAILED.png`, fullPage: true }).catch(() => {});
  throw e;
} finally {
  await browser.close();
}
assert.deepEqual(errors, []);
console.log(`army: ${step} screenshots in ${SHOTS}`);
