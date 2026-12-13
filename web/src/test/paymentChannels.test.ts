import { describe, expect, it } from "vitest";
import { CHANNEL_LABEL, SECRET_PATTERN, kobo, naira } from "../pages/PaymentChannels";

describe("payment channels", () => {
  it("reads naira typed by a person as kobo", () => {
    expect(kobo("12,500")).toBe(1_250_000);
    expect(kobo("₦ 99.5")).toBe(9_950);
    expect(kobo("0")).toBeNull();
    expect(kobo("12.345")).toBeNull();
    expect(kobo("abc")).toBeNull();
  });

  it("checks a gateway secret's shape before it is sent, and never needs to show it", () => {
    expect(SECRET_PATTERN.test("sk_live_" + "a".repeat(30))).toBe(true);
    expect(SECRET_PATTERN.test("pk_live_" + "a".repeat(30))).toBe(false);
    expect(SECRET_PATTERN.test("sk_test_short")).toBe(false);
  });

  it("names every channel and shows amounts in naira", () => {
    for (const c of ["card", "bank_transfer", "cash_deposit", "paystack", "cash", "cheque", "pos"]) expect(CHANNEL_LABEL[c]).toBeTruthy();
    expect(naira(1_250_000)).toMatch(/12,500\.00/);
  });
});
