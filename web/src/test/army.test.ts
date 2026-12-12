import { describe, expect, it } from "vitest";
import { concessionValue, serviceLabel, toBasisPoints } from "../pages/ArmyPeople";

describe("Army wards and concessions (ADR-051)", () => {
  it("says what a concession takes off", () => {
    expect(concessionValue({ percent_bp: 2500, amount_minor: null })).toBe("25%");
    expect(concessionValue({ percent_bp: 1250, amount_minor: null })).toBe("12.50%");
    expect(concessionValue({ percent_bp: null, amount_minor: 500_000 })).toBe("₦5,000.00 a period");
    expect(concessionValue({ percent_bp: null, amount_minor: null })).toBe("—");
  });
  it("reads a percentage as basis points, within 0.01% and 100%", () => {
    expect(toBasisPoints("25")).toBe(2500);
    expect(toBasisPoints("12.5 %")).toBe(1250);
    expect(toBasisPoints("0")).toBeNull();
    expect(toBasisPoints("101")).toBeNull();
    expect(toBasisPoints("abc")).toBeNull();
  });
  it("names a member's service, killed in service first", () => {
    expect(serviceLabel({ service_status: "serving", killed_in_service: false })).toBe("Serving");
    expect(serviceLabel({ service_status: "deceased", killed_in_service: true })).toBe("Deceased (killed in service)");
  });
});
