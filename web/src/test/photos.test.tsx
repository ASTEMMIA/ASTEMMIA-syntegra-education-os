import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { LABEL, Tiles } from "../pages/Photos";

describe("passport photos", () => {
  it("counts everyone on roll and flags renewals, expiries and missing photos", () => {
    render(<Tiles title="Staff" c={{ current: 5, due: 2, overdue: 1, pending: 1, missing: 0 }} />);
    const panel = screen.getByRole("region", { name: "Staff photos" });
    const tiles = Array.from(panel.querySelectorAll(".stat"));
    const text = tiles.map((t) => t.textContent);
    expect(text).toEqual(["9on roll", "5current", "2renewal due", "1expired", "0no photo", "1waiting"]);
    expect(tiles.filter((t) => t.classList.contains("stat-warn")).map((t) => t.textContent)).toEqual(["2renewal due", "1expired"]);
  });

  it("names each state in plain words", () => {
    expect(LABEL.overdue).toBe("Expired");
    expect(LABEL.pending).toBe("Waiting for approval");
    expect(LABEL.missing).toBe("No photo");
  });
});
