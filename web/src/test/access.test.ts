import { describe, expect, it } from "vitest";
import { assignedNote } from "../pages/Access";

describe("staff access", () => {
  it("says whether a role is given now or waits for a second administrator", () => {
    expect(assignedNote({ grant_id: "g", request_id: null })).toMatch(/the role is theirs now/);
    expect(assignedNote({ grant_id: null, request_id: "r" })).toMatch(/second administrator/);
    expect(assignedNote(null)).toMatch(/invitation/);
  });
});
