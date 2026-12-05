// Notifications and broadcasts (ADR-034): the head writes a broadcast to the school's parents and
// cannot approve it herself; the administrator approves and it goes at once. A parent sees it
// under the bell, opens it, and sets quiet hours and channels. The teacher opens the Primary 4
// year group. The sign-in screen offers a code by text message.
// Runs after school.e2e.mjs and fees.e2e.mjs (Primary 4A and its parent account).
//   BASE=http://127.0.0.1:8077 SHOTS=/tmp/shots node web/e2e/notifications.e2e.mjs
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
import assert from "node:assert/strict";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const BASE = process.env.BASE ?? "http://127.0.0.1:8077";
const SHOTS = process.env.SHOTS ?? "/tmp/notifications-shots";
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

// 1. The head writes a broadcast; it waits for someone else.
await as("head@central.example", async (p) => {
  await p.getByRole("link", { name: "Messages" }).click();
  await p.getByRole("link", { name: "Broadcasts" }).click();
  await p.getByRole("heading", { name: "Broadcasts" }).waitFor();
  await p.getByLabel("To").selectOption("parents");
  await p.getByLabel("Title").fill("Open day on Saturday");
  await p.getByLabel("Message", { exact: true }).fill("Parents are welcome from 10am to meet the teachers and see the classrooms.");
  await p.getByRole("button", { name: "Submit for approval" }).click();
  await p.getByText("Submitted. Someone else must approve it.").waitFor();
  await p.getByText("Waiting for someone else to approve it.").waitFor();
  assert.equal(await p.getByRole("button", { name: "Approve and send" }).count(), 0, "not her own");
  await shot(p, "head-submitted");
});

// 2. The administrator approves it, and it goes.
await as("admin@central.example", async (p) => {
  await p.goto(`${BASE}/app/broadcasts`);
  await p.getByRole("button", { name: "Approve and send" }).click();
  await p.getByText(/sent .* to \d+ (person|people)/).waitFor();
  await p.getByRole("link", { name: "Open the announcement" }).waitFor();
  await shot(p, "admin-sent");
});

// 3. A parent sees it under the bell, opens it, and chooses how to be told.
await as("parent.ibe@example.com", async (p) => {
  const bell = p.getByRole("link", { name: /Notifications, \d+ unread/ });
  await bell.waitFor();
  await bell.click();
  await p.getByRole("heading", { name: "Notifications" }).waitFor();
  await p.getByRole("button", { name: /Open day on Saturday/ }).waitFor();
  await p.getByRole("heading", { name: "How you are told" }).waitFor();
  assert.ok(await p.getByLabel("Emergencies by Text message").isDisabled(), "emergencies are locked");
  await p.getByLabel("Messages by Email").check();
  await p.locator('input[type="time"]').first().fill("22:00");
  await p.locator('input[type="time"]').nth(1).fill("06:30");
  await p.getByRole("button", { name: "Save preferences" }).click();
  await p.getByText("Saved.").waitFor();
  await p.getByText("Push notifications are not switched on for this service.").waitFor();
  await shot(p, "parent-notifications");
  await p.getByRole("button", { name: /Open day on Saturday/ }).click();
  await p.waitForURL(/\/app\/messages\//);
  await p.locator(".bubble").getByText("Parents are welcome from 10am").waitFor();
  await p.getByRole("link", { name: "Notifications" }).waitFor(); // read: no unread count now
  await shot(p, "parent-announcement");
});

// 4. The teacher opens the Primary 4 year group and writes to it.
await as("teacher@central.example", async (p) => {
  await p.getByRole("link", { name: "Messages" }).click();
  await p.getByRole("button", { name: "A year group's parents" }).click();
  await p.getByLabel("Year").fill("P4");
  await p.getByRole("button", { name: "Open", exact: true }).click();
  await p.waitForURL(/\/app\/messages\//);
  await p.locator(".thread-title").getByText(/P4 parents/).waitFor();
  await p.getByLabel("Message", { exact: true }).fill("Sports day is next Friday. Please send trainers.");
  await p.getByRole("button", { name: "Send" }).click();
  await p.locator(".bubble").getByText("Sports day is next Friday.").waitFor();
  await shot(p, "teacher-year-group");
});

// 5. The sign-in screen offers a code by text message.
{
  const ctx = await browser.newContext({ viewport: { width: 420, height: 860 } });
  const p = await ctx.newPage();
  p.on("pageerror", (e) => errors.push(`sms sign-in: ${e.message}`));
  await p.goto(`${BASE}/app/`);
  await p.getByLabel("Organisation code").fill("NG-AB");
  await p.getByRole("button", { name: "I am a parent, guardian or student" }).click();
  await p.getByLabel("Text message").check();
  await p.getByLabel("Your phone number").fill("0803 000 0000");
  await p.getByRole("button", { name: "Text me a code" }).click();
  await p.getByText(/If this number has a parent or student account/).waitFor();
  await shot(p, "sms-sign-in");
  await ctx.close();
}

await browser.close();
assert.deepEqual(errors, [], "no page errors");
console.log(`notifications walk-through passed; screenshots in ${SHOTS}`);
