// Entrance examinations, Primary 6 to JSS 1 (ADR-045). The State's examinations officer writes
// an item, sets up the State placement examination, chooses the questions for Papers I and II,
// shares out JSS 1 places and opens registration; Central School's registrar registers Chiamaka
// and Tobenna from the school's records and prints their slips; the officer starts the sitting;
// both children sit on the CBT kiosk (large text, one question at a time, a countdown); the
// officer ends the sitting, publishes results, reads the item analysis and proposes the
// allocation; a second State officer approves it; Chiamaka's father sees her place on his
// phone, and Tobenna's family checks his result at the kiosk with the slip.
//   BASE=http://127.0.0.1:8077 SHOTS=/tmp/shots node web/e2e/entrance.e2e.mjs
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
import assert from "node:assert/strict";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const BASE = process.env.BASE ?? "http://127.0.0.1:8077";
const SHOTS = process.env.SHOTS ?? "/tmp/entrance-shots";
mkdirSync(SHOTS, { recursive: true });
const browser = await chromium.launch();
const errors = [];
let step = 0;
const YEAR = new Date().getFullYear() + 1;
const PHONE = { width: 390, height: 844 };
const TABLET = { width: 1024, height: 768 };
const NAME = `Abia State Placement Examination ${YEAR}`;

// The right answer to each question in the seeded bank (tests/integration/test_e2e_seed.py).
const KEY = {
  "What is 3/4 of 24?": "18",
  "What is 15% of 200?": "30",
  "Write 49 in Roman numerals.": "XLIX",
  "Ada buys 3 pencils at ₦45 each. How much change from ₦200?": "₦65",
  "How many degrees are there in a right angle?": "90",
  "Choose the word nearest in meaning to RAPID.": "quick",
  "Choose the right word: The children ___ playing football.": "are",
  "Which word is spelt correctly?": "receive",
  "Which sentence ends with the right mark?": "Where is my bag?",
  "Choose the word opposite in meaning to ANCIENT.": "modern",
  "Which of these is a mammal?": "Goat",
  "Which disease is spread by the female Anopheles mosquito?": "Malaria",
  "Which material lets electricity pass through it?": "Copper",
  "A solar panel turns sunlight into ___ energy.": "electrical",
  "Which of these is an input device of a computer?": "Keyboard",
  "What colours are on the Nigerian flag?": "Green and white",
  "Who is the head of a State government in Nigeria?": "The Governor",
  "The New Yam Festival is celebrated mostly by which people?": "Igbo",
  "Your father's sister is your ___.": "aunt",
  "Which of these helps to stop soil erosion?": "Planting trees",
  "What comes next? 2, 5, 11, 23, ___": "47",
  "What comes next? 81, 27, 9, 3, ___": "1",
  "If 3 ★ 4 = 19 and 2 ★ 5 = 15, what is 4 ★ 3?": "19",
  "4 is to 16 as 6 is to ___": "36",
  "Half of a number is 7 more than 5. What is the number?": "24",
  "Bird is to nest as bee is to ___": "hive",
  "Which is the odd one out?": null, // two questions share this stem: answered by elimination below
  "Doctor is to hospital as teacher is to ___": "school",
  "Hot is to cold as tall is to ___": "short",
};
const ODD = ["Cassava", "Ghana"];

async function page(viewport) {
  const ctx = await browser.newContext({ viewport });
  const p = await ctx.newPage();
  p.on("pageerror", (e) => errors.push(e.message));
  p.on("console", (m) => m.type() === "error" && !/status of (401|403|404|409|422)/.test(m.text()) && errors.push(m.text()));
  return { ctx, p };
}

async function as(login, fn, viewport = { width: 1360, height: 900 }) {
  const { ctx, p } = await page(viewport);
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
const iso = (d) => d.toISOString().slice(0, 10);
const today = iso(new Date());
const yesterday = iso(new Date(Date.now() - 86400000));

async function openExam(p) {
  await p.getByRole("link", { name: "Entrance exams", exact: true }).click();
  await p.getByRole("link", { name: NAME }).click();
  await p.getByRole("heading", { name: NAME }).waitFor();
}

// 1. The State's examinations officer writes an item and sets up the placement examination.
await as("infra@abia.example", async (p) => {
  await p.getByRole("link", { name: "Entrance exams", exact: true }).click();
  await p.getByRole("heading", { name: "Entrance examinations" }).waitFor();
  await p.getByRole("link", { name: "Item bank" }).click();
  await p.getByText("What is 3/4 of 24?").waitFor();
  const form = p.getByRole("form", { name: "Write an item" });
  await form.getByLabel("Topic").selectOption("ratio");
  await form.getByLabel("Question").fill("Share ₦600 between Ada and Emeka in the ratio 1:2. How much does Emeka get?");
  for (const [k, v] of ["₦200", "₦300", "₦400", "₦450"].entries()) await form.getByLabel(`Option ${"ABCD"[k]}`, { exact: true }).fill(v);
  await form.getByLabel("Option C is the key").check();
  await form.getByRole("button", { name: "Add to the bank" }).click();
  await p.getByText("Share ₦600 between Ada and Emeka").waitFor();
  await shot(p, "officer-writes-items-for-the-bank");

  await p.getByRole("link", { name: "Examinations" }).click();
  const create = p.getByRole("form", { name: "Set up an examination" });
  await create.getByLabel("Kind").selectOption("state_placement");
  await create.getByLabel("Name").fill(NAME);
  await create.getByLabel("Venue").fill("Designated CBT centres, Abia State");
  await create.getByLabel("Registration opens").fill(yesterday);
  await create.getByLabel("Registration closes").fill(today);
  await create.getByLabel("Examination day").fill(today);
  await shot(p, "officer-sets-up-the-placement-examination");
  await create.getByRole("button", { name: "Set up the examination" }).click();
  await p.getByRole("link", { name: NAME }).click();
  await p.getByText("Places shared").waitFor();

  // Every core section takes the bank's questions for its area.
  for (const area of ["Mathematics", "English Language", "Basic Science and Technology", "Social Studies and National Values", "Quantitative Reasoning", "Verbal Reasoning"]) {
    const row = p.getByRole("row").filter({ has: p.getByRole("cell", { name: area, exact: true }) });
    await row.getByRole("button", { name: "Choose items" }).click();
    await p.getByRole("button", { name: /Save the section \(\d+ items\)/ }).click();
    await row.getByRole("cell", { name: /^[5-9]$/ }).waitFor();
    await row.getByRole("button", { name: "Close" }).click();
  }
  // JSS 1 places at the two schools with junior secondary classes.
  const places = p.getByRole("form", { name: "Set places" });
  const schools = (await places.getByLabel("School").locator("option").allTextContents()).filter((t) => t !== "Choose a school");
  assert.ok(schools.length >= 1, "a school with JSS classes");
  for (const [i, school] of schools.slice(0, 2).entries()) {
    await places.getByLabel("School").selectOption({ label: school });
    await places.getByLabel("Places").fill(i === 0 ? "1" : "40");
    await places.getByRole("button", { name: "Set places" }).click();
    await p.getByRole("cell", { name: school.split(" · ")[0], exact: true }).waitFor();
  }
  await shot(p, "papers-sections-and-places");
  await p.getByRole("button", { name: "Open registration" }).click();
  await p.getByText("Registration open", { exact: true }).waitFor();
});

// 2. Central School's registrar registers two Primary 6 pupils from the school's records.
const slips = {};
await as("registrar@central.example", async (p) => {
  await openExam(p);
  for (const [name, lga] of [["Chiamaka", "Aba North"], ["Tobenna", "Osisioma"]]) {
    const form = p.getByRole("form", { name: "Register a pupil" });
    await form.getByLabel("Find the pupil in this school's records").fill(name);
    await form.getByRole("button", { name: "Find", exact: true }).click();
    await form.getByRole("button", { name: new RegExp(name) }).click();
    await form.getByText(/Linked to the school's record/).waitFor();
    await form.getByLabel("Local government area where the family lives").fill(lga);
    await form.getByLabel("Choice 1").selectOption({ index: 1 });
    await form.getByLabel("Choice 2 (optional)").selectOption({ index: 2 }).catch(() => {});
    if (name === "Chiamaka") await shot(p, "registrar-registers-a-pupil-from-school-records");
    await form.getByRole("button", { name: "Register and print the slip" }).click();
    const slip = p.getByRole("article", { name: "Examination slip" });
    await slip.waitFor();
    slips[name] = {
      number: (await slip.locator("dt", { hasText: "Examination number" }).locator("+ dd").innerText()).trim(),
      pin: (await slip.locator("dt", { hasText: /^PIN$/ }).locator("+ dd").innerText()).trim(),
    };
    assert.match(slips[name].pin, /^\d{6}$/);
    if (name === "Chiamaka") await shot(p, "examination-slip-with-number-and-pin");
    await slip.getByRole("button", { name: "Done" }).click();
  }
  await p.getByRole("cell", { name: /Tobenna/ }).waitFor();
  await shot(p, "candidates-registered");
});

// 3. The officer starts the sitting.
await as("infra@abia.example", async (p) => {
  await openExam(p);
  await p.getByRole("button", { name: "Start the sitting" }).click();
  await p.getByText("Being sat", { exact: true }).waitFor();
});

// 4. Both children sit on the kiosk: Chiamaka knows her work; Tobenna always picks the first option.
async function sit(who, careful) {
  const { ctx, p } = await page(TABLET);
  try {
    await p.goto(`${BASE}/app/cbt?t=NG-AB`);
    await p.getByLabel("Examination number").fill(slips[who].number);
    await p.getByLabel("PIN").fill(slips[who].pin);
    if (careful) await shot(p, "kiosk-sign-in-with-the-slip");
    await p.getByRole("button", { name: "Start" }).click();
    await p.getByRole("heading", { name: `Hello, ${who}` }).waitFor();
    if (careful) await shot(p, "kiosk-papers-to-sit");
    let odd = 0;
    for (let section = 0; ; section += 1) {
      const begin = p.getByRole("button", { name: /^(Begin|Carry on)$/ }).first();
      if (!(await begin.count())) break;
      await begin.click();
      await p.getByRole("timer").waitFor();
      const total = await p.getByRole("navigation", { name: "Questions" }).getByRole("button").count();
      for (let q = 0; q < total; q += 1) {
        const stem = (await p.locator(".cbt-stem").innerText()).trim();
        let answer = KEY[stem];
        if (answer === null) answer = ODD[odd++ % 2];
        const options = p.locator(".cbt-option");
        if (careful && answer) {
          const texts = await options.allInnerTexts();
          const hit = texts.findIndex((t) => t.replace(/^[A-E]\s*/, "").trim() === answer);
          await options.nth(hit >= 0 ? hit : 0).click();
        } else {
          await options.first().click();
        }
        await p.locator(".cbt-option-on").waitFor();
        if (careful && section === 0 && q === 1) {
          await p.getByLabel("Come back to this question").click(); // saved, then shown ticked
          await p.locator(".cbt-q-flag").waitFor();
          await shot(p, "kiosk-one-question-at-a-time-with-a-countdown");
        }
        if (q < total - 1) await p.getByRole("button", { name: "Next →" }).click();
      }
      await p.getByRole("button", { name: "Hand in" }).click();
      if (careful && section === 0) await shot(p, "kiosk-check-before-handing-in");
      await p.getByRole("button", { name: "Yes, hand it in" }).click();
      await p.getByRole("heading", { name: `Hello, ${who}` }).waitFor();
    }
    await p.getByText("You have finished. Well done!").waitFor();
    if (careful) await shot(p, "kiosk-all-papers-handed-in");
  } finally {
    await ctx.close();
  }
}
await sit("Chiamaka", true);
await sit("Tobenna", false);

// 5. The officer ends the sitting, publishes, reads the item analysis and proposes the places.
await as("infra@abia.example", async (p) => {
  await openExam(p);
  await p.getByRole("button", { name: "End the sitting" }).click();
  await p.getByText("Marking", { exact: true }).waitFor();
  await p.getByRole("button", { name: "Publish results" }).click();
  await p.getByRole("heading", { name: "Results" }).waitFor();
  const top = p.getByRole("row").filter({ hasText: "Chiamaka" });
  await top.getByRole("cell", { name: "1", exact: true }).waitFor();
  await p.getByRole("button", { name: "Item analysis" }).click();
  await p.getByText(/Mathematics · 2 sat/).click();
  await shot(p, "results-ranked-with-item-analysis");
  await p.getByRole("button", { name: "Propose the allocation" }).click();
  await top.getByText(/\(Merit\)/).waitFor();
  await shot(p, "allocation-proposed");
  assert.equal(await p.getByRole("button", { name: "Approve and offer the places" }).count(), 0, "the proposer cannot approve");
});

// 6. A second State officer approves; the places become admission offers.
await as("placement@abia.example", async (p) => {
  await openExam(p);
  await p.getByRole("button", { name: "Approve and offer the places" }).click();
  await p.getByText("Places offered", { exact: true }).waitFor();
  await p.getByText(/^ADM-|^APP-|[A-Z]{2,}-\d/).first().waitFor().catch(() => {});
  await shot(p, "second-officer-approves-places-offered");
});

// 7. Chiamaka's father sees her place on his phone.
await as(
  "parent.okafor@example.com",
  async (p) => {
    await p.getByRole("link", { name: "Entrance exams" }).click();
    await p.getByRole("heading", { name: /Chiamaka/ }).waitFor();
    await p.getByText(/Offered a JSS 1 place at/).waitFor();
    await shot(p, "parent-sees-the-jss1-place");
  },
  PHONE,
);

// 8. Tobenna's family checks his result at the kiosk with the slip.
{
  const { ctx, p } = await page(PHONE);
  await p.goto(`${BASE}/app/cbt?t=NG-AB`);
  await p.getByLabel("Examination number").fill(slips.Tobenna.number);
  await p.getByLabel("PIN").fill(slips.Tobenna.pin);
  await p.getByRole("button", { name: "Check a result instead" }).click();
  await p.getByRole("heading", { name: /Tobenna/ }).waitFor();
  await shot(p, "family-checks-a-result-with-the-slip");
  await ctx.close();
}

await browser.close();
assert.deepEqual(errors, [], `browser errors:\n${errors.join("\n")}`);
console.log(`entrance walk-through passed: ${step} screenshots in ${SHOTS}`);
