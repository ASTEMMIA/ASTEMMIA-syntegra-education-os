import { describe, expect, it } from "vitest";
import { naira, toMinor } from "../pages/Fees";

describe("fees money", () => {
  it("reads naira as kobo", () => {
    expect(toMinor("12,500")).toBe(1_250_000);
    expect(toMinor("₦ 99.5")).toBe(9_950);
    expect(toMinor("0.01")).toBe(1);
    expect(toMinor("12.345")).toBeNull();
    expect(toMinor("abc")).toBeNull();
    expect(toMinor("")).toBeNull();
  });
  it("shows kobo as naira", () => {
    expect(naira(1_250_000)).toBe("₦12,500.00");
    expect(naira(5)).toBe("₦0.05");
  });
});
