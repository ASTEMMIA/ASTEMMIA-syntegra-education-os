import { describe, expect, it } from "vitest";
import { MAX_VIDEO_MB, localNow, videoProblem } from "../components/Video";
import { categoryLabel } from "../pages/Repairs";

function file(type: string, size = 1000): File {
  const f = new File(["x"], "clip", { type });
  Object.defineProperty(f, "size", { value: size });
  return f;
}

describe("every video carries a name, a time and a description", () => {
  const now = new Date("2026-12-14T10:00:00Z");
  const when = localNow(new Date("2026-12-14T09:00:00Z"));
  const ok = file("video/mp4");
  it("accepts a complete video", () => {
    expect(videoProblem(ok, "Roof leak", when, "Rain through Block B roof.", now)).toBeNull();
  });
  it("names what is missing", () => {
    expect(videoProblem(null, "Roof leak", when, "Rain through Block B roof.", now)).toMatch(/Choose the video/);
    expect(videoProblem(file("application/pdf"), "Roof leak", when, "Rain through the roof.", now)).toMatch(/MP4/);
    expect(videoProblem(file("video/mp4", MAX_VIDEO_MB * 1024 * 1024 + 1), "Roof", when, "Rain through the roof.", now)).toMatch(/50 MB/);
    expect(videoProblem(ok, " ", when, "Rain through the roof.", now)).toMatch(/Name the event/);
    expect(videoProblem(ok, "Roof leak", "", "Rain through the roof.", now)).toMatch(/when the event happened/);
    expect(videoProblem(ok, "Roof leak", localNow(new Date("2026-12-14T12:00:00Z")), "Rain through the roof.", now)).toMatch(/future/);
    expect(videoProblem(ok, "Roof leak", when, "wet", now)).toMatch(/Describe the event/);
  });
  it("gives the local time for the time picker", () => {
    expect(localNow()).toMatch(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/);
  });
  it("labels repair categories", () => {
    expect(categoryLabel("doors_windows")).toBe("Doors and windows");
    expect(categoryLabel("odd_thing")).toBe("Odd thing");
  });
});
