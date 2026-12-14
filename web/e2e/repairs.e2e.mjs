// Building repairs with video (ADR-056). The head of the central school reports a leaking roof
// with a video (name, time and description of the event); the works department sees it, schedules
// it and finishes it with a video of the repaired roof; the head sends it back once, then confirms.
// The same screens on a phone.
//   BASE=http://127.0.0.1:8077 SHOTS=/tmp/shots node web/e2e/repairs.e2e.mjs
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
import assert from "node:assert/strict";

const require = createRequire(import.meta.url);
const { chromium, devices } = require("playwright");
const BASE = process.env.BASE ?? "http://127.0.0.1:8077";
const SHOTS = process.env.SHOTS ?? "/tmp/repairs-shots";
mkdirSync(SHOTS, { recursive: true });
const browser = await chromium.launch();
const errors = [];
let step = 0;
const MP4 = Buffer.concat([Buffer.from([0, 0, 0, 0x18]), Buffer.from("ftypmp42"), Buffer.alloc(512)]);
const video = (name) => ({ name, mimeType: "video/mp4", buffer: MP4 });

async function as(login, fn, options = { viewport: { width: 1360, height: 900 } }) {
  const ctx = await browser.newContext(options);
  const p = await ctx.newPage();
  p.on("pageerror", (e) => errors.push(`${login}: ${e.message}`));
  p.on("console", (m) => m.type() === "error" && !/status of (401|403|404|409|422)/.test(m.text()) && errors.push(`${login}: ${m.text()}`));
  try {
    await p.goto(`${BASE}/app/`);
    await p.getByLabel("Organisation code").fill("NG-AB");
    await p.getByLabel("Login (development sign-in)").fill(login);
    await p.getByRole("button", { name: "Sign in", exact: true }).click();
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

async function fillVideo(p, name, description, file) {
  await p.getByLabel("Name of the event").fill(name);
  await p.getByLabel("Description of the event").fill(description);
  await p.getByLabel("Video", { exact: true }).setInputFiles(file);
}

// 1. The head reports the roof, with its video; a missing description is caught first.
await as("head@central.example", async (p) => {
  await p.getByRole("link", { name: "Repairs" }).click();
  await p.getByRole("heading", { name: "Building repairs" }).waitFor();
  await p.getByLabel("What needs repair").selectOption("roof");
  await p.getByLabel("How urgent").selectOption("urgent");
  await p.getByLabel("Where").fill("Block B, Primary 4 classroom");
  await p.getByLabel("Name of the event").fill("Roof leaking over Primary 4");
  await p.getByLabel("Video", { exact: true }).setInputFiles(video("roof.mp4"));
  await p.getByLabel("Description of the event").fill("wet");
  await p.getByRole("button", { name: "Send report to the works department" }).click();
  // The browser holds the form back: the description is too short to describe anything.
  assert.equal(await p.getByLabel("Description of the event").evaluate((e) => e.validity.tooShort || e.validity.valueMissing || !e.checkValidity()), true);
  assert.equal(await p.getByRole("link", { name: /^RP-/ }).count(), 0);
  await p.getByLabel("Description of the event").fill("Rain came through the roof sheets this morning; two desks are soaked.");
  await shot(p, "head-report");
  await p.getByRole("button", { name: "Send report to the works department" }).click();
  await p.getByText("Block B, Primary 4 classroom").waitFor();
  await p.getByRole("button", { name: /Download Roof_leaking_over_Primary_4-.*\.mp4/ }).waitFor();
  await shot(p, "head-report-sent");
});

// 2. The works department: told, schedules it, starts, finishes with a video.
await as("works@abia.example", async (p) => {
  await p.getByRole("link", { name: "Repairs" }).click();
  await p.getByRole("link", { name: /^RP-/ }).click();
  await p.getByRole("heading", { name: "Roof leaking over Primary 4" }).waitFor();
  await p.getByLabel("Team or contractor").fill("Aba North LGEA works team");
  await p.getByRole("button", { name: "Save schedule" }).click();
  await p.getByRole("button", { name: "Work has started" }).click();
  await p.getByRole("heading", { name: "Finish: video of the repaired building" }).waitFor();
  const finish = p.locator("form", { has: p.getByRole("heading", { name: "Finish: video of the repaired building" }) });
  await finish.getByLabel("Name of the event").fill("Roof sheets replaced");
  await finish.getByLabel("Description of the event").fill("Six new sheets fitted over Primary 4 and the ceiling board replaced.");
  await finish.getByLabel("Video", { exact: true }).setInputFiles(video("done.mp4"));
  await shot(p, "works-finish");
  await finish.getByRole("button", { name: "Mark as completed" }).click();
  await p.getByText("Waiting for the school to confirm the repair.").waitFor();
  await shot(p, "works-completed");
});

// 3. The head sends it back once, the department finishes again, the head confirms.
await as("head@central.example", async (p) => {
  await p.getByRole("link", { name: "Repairs" }).click();
  await p.getByRole("link", { name: /^RP-/ }).click();
  await p.getByRole("heading", { name: "Is the repair done?" }).waitFor();
  await p.getByLabel("Note").fill("Still drips by the door");
  await p.getByRole("button", { name: "Send back" }).click();
  await p.getByText("Sent back by the school").waitFor();
});
await as("works@abia.example", async (p) => {
  await p.getByRole("link", { name: "Repairs" }).click();
  await p.getByRole("link", { name: /^RP-/ }).click();
  const finish = p.locator("form", { has: p.getByRole("heading", { name: "Finish: video of the repaired building" }) });
  await finish.getByLabel("Name of the event").fill("Door flashing sealed");
  await finish.getByLabel("Description of the event").fill("Flashing over the door resealed; tested with a hose.");
  await finish.getByLabel("Video", { exact: true }).setInputFiles(video("door.mp4"));
  await finish.getByRole("button", { name: "Mark as completed" }).click();
  await p.getByText("Waiting for the school to confirm the repair.").waitFor();
});
await as(
  "head@central.example",
  async (p) => {
    await p.goto(`${BASE}/app/infrastructure/repairs`);
    await p.getByRole("link", { name: /^RP-/ }).click();
    await p.getByRole("button", { name: "Confirm the repair" }).click();
    await p.getByText("Confirmed by the school").waitFor();
    assert.equal(await p.getByRole("button", { name: /^Download / }).count(), 3);
    const overflow = await p.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    assert.ok(overflow <= 0, `phone: no sideways scroll (${overflow}px)`);
    await shot(p, "head-confirmed-phone");
  },
  { ...devices["Pixel 7"] },
);

await browser.close();
assert.deepEqual(errors, []);
console.log(`repairs walk-through passed (${step} screenshots in ${SHOTS})`);
