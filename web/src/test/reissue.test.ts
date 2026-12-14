import { describe, expect, it } from "vitest";
import { ageOn, elevenDigits, naira } from "../pages/Reissue";
import { outcomeText } from "../pages/Certificates";

describe("certificate reissue", () => {
  it("counts age the way the server does, for the BVN rule", () => {
    const on = new Date(2026, 11, 14);
    expect(ageOn("2010-12-14", on)).toBe(16);
    expect(ageOn("2010-12-15", on)).toBe(15);
    expect(ageOn("not a date", on)).toBeNull();
  });
  it("takes NIN and BVN as eleven digits, spaces allowed", () => {
    expect(elevenDigits("123 4567 8901")).toBe(true);
    expect(elevenDigits("1234567890")).toBe(false);
  });
  it("shows the fee in naira", () => {
    expect(naira(500000)).toBe("₦5,000.00");
    expect(naira(null)).toBe("");
  });
  it("says a verified certificate is a reissue, with a signed QR code", () => {
    const t = outcomeText({ outcome: "valid", award: "PSLC", initials: "A.O.", issued_on: "2026-12-14", issuer: "Abia State", replaces: "NG-AB-2026-000010", qr_signed: true });
    expect(t.text).toMatch(/replaces certificate NG-AB-2026-000010/);
    expect(t.text).toMatch(/authority's signature/);
  });
});
