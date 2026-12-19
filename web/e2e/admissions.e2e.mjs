// The admissions pipeline (ADR-063): the head sets a source, places, a criterion and the
// acknowledgement letter and copies the school's form link; a family enquires on the website;
// the registrar follows up, plans an open day and books the family on, records the application,
// schedules the interview and records its score; the head offers the place and reads the
// dashboard. Then the demonstration school's dashboard, enquiries, events, waiting list and
// settings, at desktop and phone widths.
//   BASE=http://127.0.0.1:8077 SHOTS=/tmp/shots node web/e2e/admissions.e2e.mjs
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
import assert from "node:assert/strict";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const BASE = process.env.BASE ?? "http://127.0.0.1:8077";
const SHOTS = process.env.SHOTS ?? "/tmp/admissions-shots";
const FIXTURES = process.env.FIXTURES ?? "web/e2e/fixtures";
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
  p.on("console", (m) => m.type() === "error" && !/status of (401|403|404|409|422|429)/.test(m.text()) && errors.push(`${login}: ${m.text()}`));
  await p.goto(`${BASE}/app/`);
  await p.getByLabel("Organisation code").fill("NG-AB");
  await p.getByLabel("Login (development sign-in)").fill(login);
  await p.getByRole("button", { name: "Sign in", exact: true }).click();
  await p.getByRole("button", { name: "Sign out" }).waitFor();
  try {
    await p.goto(`${BASE}/app/admissions`);
    await p.getByRole("heading", { name: "Admissions", exact: true }).waitFor();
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
const tab = (p, name) => p.getByRole("tab", { name }).click();
function localIn(hours) {
  const d = new Date(Date.now() + hours * 3600_000);
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

// 1. The head: a source, places for Primary 1, a criterion, the acknowledgement, the form link.
let formLink = "";
await as("head@central.example", async (p) => {
  await tab(p, "Places and letters");
  await p.getByRole("heading", { name: "Marketing sources" }).waitFor();
  const sources = p.locator("section").filter({ has: p.getByRole("heading", { name: "Marketing sources" }) });
  await sources.getByLabel("Name").fill("Radio advert, Flo FM");
  await sources.getByLabel("Cost (₦)").fill("150000");
  await sources.getByRole("button", { name: "Add the source" }).click();
  await sources.getByText(/Radio advert, Flo FM · Advert · cost ₦150,000/).waitFor();
  const places = p.locator("section").filter({ has: p.getByRole("heading", { name: /Places and planning/ }) });
  await places.getByLabel("Year").selectOption({ label: "Primary 1" });
  await places.getByLabel("Places").fill("30");
  await places.getByRole("button", { name: "Set the places" }).click();
  await places.getByRole("cell", { name: "Primary 1" }).waitFor();
  const crit = p.locator("section").filter({ has: p.getByRole("heading", { name: "Waiting-list criteria" }) });
  await crit.getByLabel("Code").fill("sibling");
  await crit.getByLabel("Criterion").fill("A brother or sister at the school");
  await crit.getByLabel("Points").fill("30");
  await crit.getByRole("button", { name: "Publish the criterion" }).click();
  await crit.getByText("30 points").waitFor();
  const letters = p.locator("section").filter({ has: p.getByRole("heading", { name: "Letters and emails" }) });
  await letters.getByLabel("Name").fill("Thank you for your enquiry");
  await letters.getByLabel("Subject").fill("{{school_name}}: thank you");
  await letters.getByLabel("Body").fill("Dear {{password}},");
  await letters.getByRole("button", { name: "Add the template" }).click();
  await letters.getByText("unknown merge field password").waitFor(); // merge fields are checked
  await letters.getByLabel("Body").fill("Dear {{guardian_name}},\n\nThank you for asking about {{child_first_name}}. Your reference is {{reference}}.");
  await letters.getByRole("button", { name: "Add the template" }).click();
  await letters.getByText("Thank you for your enquiry").first().waitFor();
  formLink = (await p.getByLabel("Form link").textContent()).trim();
  assert.match(formLink, /\/app\/enquire\?school=.+&state=NG-AB&accent=%230d6a4e$/);
  await shot(p, "head-settings");
});

// 2. A family enquires on the school's website, in the school's colour.
{
  const ctx = await browser.newContext({ viewport: PHONE });
  const p = await ctx.newPage();
  p.on("pageerror", (e) => errors.push(`family: ${e.message}`));
  await p.goto(formLink.replace(/^https?:\/\/[^/]+/, BASE).replace("%230d6a4e", "%23005a9c"));
  await p.getByRole("heading", { name: "Enquire about a place at TEST Central School Aba" }).waitFor();
  assert.equal(await p.locator(".enquire").evaluate((el) => getComputedStyle(el).getPropertyValue("--accent").trim()), "#005a9c");
  await p.getByLabel("Year your child would join").selectOption({ label: "Primary 1" });
  await p.getByLabel("Child's first name").fill("Kosi");
  await p.getByLabel("Child's surname").fill("Nwankwo");
  await p.getByLabel("Your first name and surname").fill("Adanna Nwankwo");
  await p.getByLabel("Your phone number").fill("0803 111 2222");
  await p.getByLabel("Your email (optional)").fill("adanna@example.com");
  await p.getByLabel("How did you hear about us?").selectOption("Radio advert, Flo FM");
  await p.getByLabel("Please send me a prospectus").check();
  await shot(p, "family-website-form-phone");
  await p.getByLabel(/I am not a robot/).check();
  await p.getByRole("button", { name: "Send the enquiry" }).click();
  await p.getByText(/Thank you\. Your reference is ENQ-\d{4}-\d{6}\./).waitFor();
  await shot(p, "family-enquiry-sent-phone");
  await ctx.close();
}

// 3. The registrar follows up, plans an open day, books the family on, and records the application.
await as("registrar@central.example", async (p) => {
  await tab(p, "Open days and tours");
  await p.getByText("Plan an event").click();
  await p.getByLabel("Title").fill("Saturday open morning");
  await p.getByLabel("Starts").fill(localIn(48));
  await p.getByLabel("Ends").fill(localIn(51));
  await p.getByLabel("Where").fill("Assembly hall");
  await p.getByLabel("Places", { exact: true }).fill("40");
  await p.getByRole("button", { name: "Plan the event" }).click();
  await p.getByRole("heading", { name: "Saturday open morning" }).waitFor();
  await tab(p, "Enquiries");
  await p.getByRole("button", { name: /ENQ-/ }).click();
  const panel = p.getByRole("region", { name: /Enquiry ENQ-/ });
  await panel.getByText("heard through Radio advert, Flo FM").waitFor();
  await panel.getByText("Thank you for your enquiry · emailed to adanna@example.com").waitFor(); // acknowledged at once
  await panel.getByRole("button", { name: "Prospectus emailed" }).click();
  await panel.getByText(/sent .* \(Email\)/).waitFor();
  await panel.getByRole("button", { name: "Contacted" }).click();
  await panel.getByText("Book a visit").click();
  const option = await panel.getByLabel("Event").locator("option", { hasText: "Saturday open morning" }).getAttribute("value");
  await panel.getByLabel("Event").selectOption(option);
  await panel.getByRole("button", { name: "Book" }).click();
  await panel.getByText(/Saturday open morning · .* · 2 people · Booked/).waitFor();
  await shot(p, "registrar-enquiry");
  await panel.getByText("The family applies").click();
  await panel.getByLabel("Date of birth").fill("2021-02-14");
  await panel.getByRole("button", { name: /Record the application/ }).click();
  await panel.getByText(/Applied · /).waitFor();
  await tab(p, "Applications");
  await p.getByRole("button", { name: /ADM-/ }).last().click();
  const app = p.getByRole("region", { name: /Application ADM-/ });
  await app.getByRole("heading", { name: /Kosi Nwankwo/ }).waitFor();
  await app.getByLabel("Add the photo").setInputFiles(`${FIXTURES}/passport-demo.jpg`);
  await app.getByRole("img", { name: "Passport photo of Kosi Nwankwo" }).waitFor();
  await shot(p, "registrar-application-photo");
  await app.getByText("Schedule an interview or assessment").click();
  await app.getByLabel("When").fill(localIn(1));
  await app.getByLabel("Where").fill("Head's office");
  await app.getByRole("button", { name: "Schedule" }).click();
  await app.getByLabel("Interview score (0-100)").fill("78");
  await app.getByLabel("Outcome").fill("Confident reader");
  await app.getByRole("button", { name: "Completed" }).click();
  await app.getByText("score 78.00").waitFor();
  await shot(p, "registrar-interview");
});

// 4. The head offers the place, and reads the dashboard.
await as("head@central.example", async (p) => {
  await tab(p, "Applications");
  await p.getByRole("button", { name: /ADM-/ }).last().click();
  const app = p.getByRole("region", { name: /Application ADM-/ });
  await app.getByRole("heading", { name: /Kosi Nwankwo/ }).waitFor();
  await app.getByRole("button", { name: "Offer a place" }).click();
  await app.getByRole("button", { name: "Family accepted" }).waitFor();
  await tab(p, "Overview");
  const dash = p.getByLabel("Admissions dashboard");
  await dash.getByRole("list", { name: "Conversion funnel" }).waitFor();
  await shot(p, "head-dashboard");
});

// 5. The demonstration school: every screen, marked as demonstration data, desktop and phone.
for (const [vp, suffix] of [
  [DESKTOP, ""],
  [PHONE, "-phone"],
]) {
  await as(
    "admissions@demo.example",
    async (p) => {
      const dash = p.getByLabel("Admissions dashboard");
      await dash.getByText("Demonstration data").first().waitFor();
      await dash.getByRole("img", { name: "Enquiries, applications and enrolments by month" }).waitFor();
      await shot(p, `demo-dashboard${suffix}`);
      await tab(p, "Enquiries");
      await p.getByRole("button", { name: /ENQ-/ }).first().click();
      await p.getByRole("region", { name: /Enquiry ENQ-/ }).waitFor();
      await shot(p, `demo-enquiries${suffix}`);
      await tab(p, "Open days and tours");
      await p.getByRole("heading", { name: /DEMO New-session open day/ }).waitFor();
      await shot(p, `demo-events${suffix}`);
      await tab(p, "Waiting list");
      await p.getByRole("cell", { name: "1", exact: true }).first().waitFor();
      await shot(p, `demo-waiting-list${suffix}`);
      await tab(p, "Places and letters");
      await p.getByText("DEMO Offer of a place").waitFor();
      await shot(p, `demo-settings${suffix}`);
    },
    vp,
  );
}

await browser.close();
assert.deepEqual(errors, [], `browser errors:\n${errors.join("\n")}`);
console.log(`admissions walk-through passed; ${step} screenshots in ${SHOTS}`);
