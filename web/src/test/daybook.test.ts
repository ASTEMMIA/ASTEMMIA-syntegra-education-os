import { describe, expect, it } from "vitest";
import { KIND_LABEL, myActions, priorityTone, progress, taskBody } from "../pages/Daybook";

const draft = {
  kind: "learner" as const,
  subject: "Home visit",
  body: "",
  priority: "high" as const,
  due_on: "2026-12-07",
  remind_on: "",
  needs_acceptance: true,
  assignee_ids: ["u1"],
  group: "teachers",
  learner: { learner_id: "l1", name: "Chidi Eze", number: "LRN-1" },
  history_keys: ["mark:1"],
};

describe("the Daybook", () => {
  it("names the task types and colours priorities", () => {
    expect(Object.values(KIND_LABEL)).toEqual(["Learner", "Personal", "Announcement", "Notification"]);
    expect(priorityTone("urgent")).toBe("tone-bad");
    expect(priorityTone("high")).toBe("tone-warn");
    expect(priorityTone("low")).toBe("tone-muted");
    expect(priorityTone("normal")).toBe("");
  });

  it("counts finished people, declined included", () => {
    const a = (status: "new" | "accepted" | "declined" | "done") => ({ user_id: "x", name: "x", status, note: null, updated_at: "" });
    expect(progress({ assignees: [a("done"), a("declined"), a("accepted")] })).toBe("2 of 3 done");
  });

  it("offers only what fits where I am with the task", () => {
    const t = { status: "open" as const, kind: "learner" as const, needs_acceptance: true, my_status: "new" as const };
    expect(myActions(t)).toEqual(["accept", "decline"]);
    expect(myActions({ ...t, my_status: "accepted" })).toEqual(["complete", "decline"]);
    expect(myActions({ ...t, needs_acceptance: false })).toEqual(["complete", "decline"]);
    expect(myActions({ ...t, kind: "personal", needs_acceptance: false })).toEqual(["complete"]);
    expect(myActions({ ...t, kind: "announcement" })).toEqual(["read"]);
    expect(myActions({ ...t, kind: "notification" })).toEqual(["seen"]);
    expect(myActions({ ...t, my_status: "done" })).toEqual([]);
    expect(myActions({ ...t, my_status: "declined" })).toEqual([]);
    expect(myActions({ ...t, my_status: null })).toEqual([]);
    expect(myActions({ ...t, status: "cancelled" })).toEqual([]);
  });

  it("sends only what the task type uses", () => {
    expect(taskBody(draft)).toEqual({
      kind: "learner",
      subject: "Home visit",
      body: null,
      priority: "high",
      due_on: "2026-12-07",
      remind_on: null,
      needs_acceptance: true,
      assignee_ids: ["u1"],
      group: "teachers",
      learner_id: "l1",
      history_keys: ["mark:1"],
    });
    const personal = taskBody({ ...draft, kind: "personal" });
    expect([personal.assignee_ids, personal.group, personal.learner_id, personal.history_keys, personal.needs_acceptance]).toEqual([[], null, null, [], false]);
    const notice = taskBody({ ...draft, kind: "announcement", group: "", learner: null });
    expect([notice.group, notice.learner_id, notice.needs_acceptance]).toEqual([null, null, false]);
  });
});
