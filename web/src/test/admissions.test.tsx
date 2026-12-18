import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { FunnelBars, instant, naira, pct } from "../pages/AdmissionsPipeline";
import { accentOf } from "../pages/Enquire";

describe("the admissions pipeline", () => {
  it("shows money in naira from kobo, and ratios as percentages", () => {
    expect(naira(5_000_000)).toBe("₦50,000");
    expect(naira(0)).toBe("₦0");
    expect(naira(null)).toBe("—");
    expect(pct(0.333)).toBe("33.3%");
    expect(pct(1)).toBe("100%");
    expect(pct(null)).toBe("—");
  });

  it("sends a local date and time as an instant", () => {
    expect(instant("2026-12-20T09:30")).toBe(new Date("2026-12-20T09:30").toISOString());
  });

  it("draws the funnel against enquiries, with each step's ratio", () => {
    render(
      <FunnelBars
        f={{
          counts: { enquiries: 10, visited: 6, applied: 4, offered: 3, accepted: 2, enrolled: 2 },
          ratios: { visited: 0.6, applied: 0.667, offered: 0.75, accepted: 0.667, enrolled: 1 },
          conversion: 0.2,
        }}
      />,
    );
    const bars = screen.getByRole("list", { name: "Conversion funnel" });
    const rows = Array.from(bars.querySelectorAll("li"));
    const [, visited, , , , enrolled] = rows as HTMLElement[];
    expect(rows).toHaveLength(6);
    expect(visited!.textContent).toContain("Visited");
    expect(visited!.textContent).toContain("60%");
    expect((visited!.querySelector(".hbar") as HTMLElement).style.width).toBe("60%");
    expect(enrolled!.textContent).toContain("100%");
  });

  it("takes a school's accent colour only as a six-digit hex colour", () => {
    expect(accentOf("#005a9c")).toBe("#005a9c");
    expect(accentOf("#05c")).toBeNull();
    expect(accentOf("red")).toBeNull();
    expect(accentOf("#005a9c;background:url(x)")).toBeNull();
    expect(accentOf(null)).toBeNull();
  });
});
