import { describe, expect, it } from "vitest";
import { quietError, route } from "../pages/Notifications";
import { scheduleIso } from "../pages/Broadcasts";
import { deliverySummary, scanNote, type AttachmentRef } from "../pages/Messages";

describe("notifications", () => {
  it("turns the API's links into app routes", () => {
    expect(route("/app/messages/abc")).toBe("/messages/abc");
    expect(route("/fees")).toBe("/fees");
    expect(route("https://elsewhere.example/x")).toBeNull();
    expect(route(null)).toBeNull();
  });
  it("wants both ends of quiet hours, or neither", () => {
    expect(quietError("", "")).toBeNull();
    expect(quietError("21:00", "07:00")).toBeNull();
    expect(quietError("21:00", "")).toMatch(/both/);
    expect(quietError("07:00", "07:00")).toMatch(/same time/);
  });
});

describe("broadcasts", () => {
  it("sends the scheduled time with its zone", () => {
    expect(scheduleIso("")).toBeNull();
    expect(scheduleIso("not a time")).toBeNull();
    expect(scheduleIso("2026-12-05T09:00")).toBe(new Date("2026-12-05T09:00").toISOString());
  });
});

describe("messages", () => {
  const att = (scan_status: AttachmentRef["scan_status"]): AttachmentRef => ({ id: "a", name: "n.pdf", mime: "application/pdf", size_bytes: 1, scan_status });
  it("holds documents until they are checked", () => {
    expect(scanNote(att("clean"))).toBeNull();
    expect(scanNote(att("pending"))).toMatch(/checked/);
    expect(scanNote(att("not_scanned"))).toMatch(/checked/);
    expect(scanNote(att("infected"))).toMatch(/malware/);
  });
  it("says how each person was told", () => {
    const d = { user_id: "u", name: "Ngozi", notified_at: null };
    expect(deliverySummary({ ...d, read: true, channels: { in_app: "sent" } })).toBe("Read");
    expect(deliverySummary({ ...d, read: false, channels: {} })).toBe("Not yet told");
    expect(deliverySummary({ ...d, read: false, channels: { in_app: "sent", push: "pending", sms: "failed", email: "skipped" } })).toBe(
      "Told by app, push (waiting), text (failed)",
    );
  });
});
