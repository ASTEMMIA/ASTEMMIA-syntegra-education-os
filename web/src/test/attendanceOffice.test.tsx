import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { codesFor, type Code } from "../pages/Attendance";
import { MarksPie, RateBars, pct } from "../pages/AttendanceOffice";

const C = (code: string, meaning: Code["meaning"]): Code => ({ code, label: code, meaning, status: "present", active: true });
const CODES = [C("/", "present"), C("B", "off_site"), C("L", "late"), C("U", "unauthorised"), C("N", "unauthorised"), C("O", "unauthorised"), C("I", "authorised"), C("M", "authorised")];

describe("attendance, complete", () => {
  it("offers only the codes that fit the mark", () => {
    expect(codesFor(CODES, "excused").map((c) => c.code)).toEqual(["I", "M"]);
    expect(codesFor(CODES, "absent").map((c) => c.code)).toEqual(["N", "O"]); // U comes from the arrival time
    expect(codesFor(CODES, "present").map((c) => c.code)).toEqual(["/", "B"]);
    expect(codesFor(CODES, "late")).toEqual([]);
  });

  it("shows rates as percentages and flags those under 90%", () => {
    expect(pct(0.8333)).toBe("83.3%");
    expect(pct(null)).toBe("—");
    render(<RateBars label="By class" rows={[{ name: "Primary 4A", rate: 0.95 }, { name: "Primary 4B", rate: 0.8 }]} />);
    const bars = screen.getByRole("list", { name: "By class" }).querySelectorAll(".hbar");
    expect(bars[0]?.classList.contains("hbar-warn")).toBe(false);
    expect(bars[1]?.classList.contains("hbar-warn")).toBe(true);
  });

  it("draws each kind of mark as a slice, named for screen readers", () => {
    render(<MarksPie counts={{ present: 6, late: 1, excused: 1, absent: 2 }} />);
    const pie = screen.getByRole("img");
    expect(pie.getAttribute("aria-label")).toBe("Present 6, Late 1, Authorised absence 1, Unauthorised absence 2");
    expect(pie.querySelectorAll("path")).toHaveLength(4);
  });
});
