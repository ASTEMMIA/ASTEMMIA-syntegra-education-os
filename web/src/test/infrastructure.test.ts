import { describe, expect, it } from "vitest";
import { hourBars, learnersPerDevice, tone, uptimeText, type Hour } from "../pages/Infrastructure";
import { actionState, parsePairs, unjudged, type Action, type Framework } from "../pages/Inspections";
import { ofText } from "../pages/Monitoring";

const hour = (o: Partial<Hour>): Hour => ({
  hour: "2026-12-05T09:00:00",
  link_up_minutes: 60,
  latency_ms: null,
  grid_minutes: 0,
  solar_minutes: 0,
  battery_minutes: 0,
  battery_soc_min: null,
  ...o,
});

describe("infrastructure", () => {
  it("colours statuses", () => {
    expect(tone("connected")).toBe("good");
    expect(tone("offline")).toBe("bad");
    expect(tone("no_telemetry")).toBe("muted");
  });
  it("says uptime in words", () => {
    expect(uptimeText(null, 0)).toBe("No hours reported");
    expect(uptimeText(0.925, 640)).toBe("92.5% over 640 hours");
    expect(uptimeText(1, 1)).toBe("100% over 1 hour");
  });
  it("counts learners per device", () => {
    expect(learnersPerDevice(100, null)).toBe("—");
    expect(learnersPerDevice(100, 0)).toBe("—");
    expect(learnersPerDevice(100, 30)).toBe("3.3");
  });
  it("draws each hour by uptime and main power source", () => {
    const bars = hourBars([hour({ link_up_minutes: 30, solar_minutes: 40, grid_minutes: 20 }), hour({ link_up_minutes: 0 })]);
    expect(bars.map((b) => [b.up, b.source])).toEqual([
      [0.5, "solar"],
      [0, "none"],
    ]);
  });
});

const fw: Framework = {
  id: "f",
  code: "SQA",
  name: "School quality",
  authority: "SUBEB",
  version: 1,
  status: "published",
  areas: [
    { code: "LEAD", name: "Leadership" },
    { code: "TEACH", name: "Teaching" },
  ],
  grades: [{ code: "GOOD", label: "Good" }],
  published_at: null,
};

const action = (o: Partial<Action>): Action => ({
  id: "a",
  inspection_id: "i",
  institution_id: "s",
  institution_name: "School",
  area_code: "TEACH",
  severity: "minor",
  required_action: "Train staff",
  due_on: "2027-02-01",
  overdue: false,
  owner: null,
  status: "open",
  response: null,
  done_at: null,
  verified_at: null,
  verify_note: null,
  ...o,
});

describe("inspections", () => {
  it("reads framework lines", () => {
    expect(parsePairs("lead Leadership and management\n\n  GOOD Good  ")).toEqual([
      { code: "LEAD", name: "Leadership and management" },
      { code: "GOOD", name: "Good" },
    ]);
  });
  it("lists the areas still to judge", () => {
    const f = { id: "x", area_code: "LEAD", area: "", judgement: "GOOD", judgement_label: "", note: "", severity: "none" as const, required_action: null, due_on: null };
    expect(unjudged(fw, [f]).map((a) => a.code)).toEqual(["TEACH"]);
  });
  it("says how an action stands", () => {
    expect(actionState(action({}))).toMatch(/^Due /);
    expect(actionState(action({ overdue: true }))).toMatch(/^Overdue since /);
    expect(actionState(action({ verify_note: "Show records" }))).toBe("Sent back by the inspector");
    expect(actionState(action({ status: "done" }))).toBe("Done, waiting for an inspector");
    expect(actionState(action({ status: "verified", verified_at: "2027-01-10T10:00:00" }))).toMatch(/^Verified /);
  });
  it("says when a dashboard figure is not recorded", () => {
    expect(ofText(3, 12, true)).toBe("3 of 12");
    expect(ofText(0, 0, false)).toBe("Not recorded");
  });
});
