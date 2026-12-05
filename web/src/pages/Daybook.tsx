/**
 * The Daybook (ADR-038): create, allocate, track and complete school tasks on one screen.
 * Task types: Learner (about one learner, with history copied from the record), Personal,
 * Announcement (staff notices), and Notifications written by the Daybook itself. The yellow
 * Reminder box shows reminders that have come, tasks due today and overdue tasks.
 */
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import { api } from "../api";
import { useLoad, useSession } from "../session";
import { Button, Dl, Empty, ErrorNote, Field, Loading, PageHead, useAction } from "../components/ui";
import { localToday } from "./Attendance";
import type { Items } from "../types";

// --------------------------------------------------------------------------- types

export type Kind = "learner" | "personal" | "announcement" | "notification";
export type Priority = "low" | "normal" | "high" | "urgent";
type View = "mine" | "sent" | "school" | "templates";

interface Assignee {
  user_id: string;
  name: string;
  status: "new" | "accepted" | "declined" | "done";
  note: string | null;
  updated_at: string;
}

interface TaskEvent {
  action: string;
  note: string | null;
  by: string | null;
  at: string;
}

export interface Task {
  id: string;
  kind: Kind;
  priority: Priority;
  subject: string;
  body: string | null;
  due_on: string | null;
  remind_on: string | null;
  overdue: boolean;
  needs_acceptance: boolean;
  learner_id: string | null;
  learner_name: string | null;
  history: string | null;
  group_label: string | null;
  status: "open" | "done" | "cancelled";
  created_by: string | null;
  created_by_name: string | null;
  created_at: string;
  closed_at: string | null;
  about_task_id: string | null;
  template_id: string | null;
  assignees: Assignee[];
  my_status: Assignee["status"] | null;
  events: TaskEvent[];
}

export interface Reminder {
  task_id: string;
  subject: string;
  priority: Priority;
  why: "reminder" | "due today" | "overdue";
  on: string;
}

interface Board {
  items: Task[];
  reminders: Reminder[];
  may_announce: boolean;
  may_supervise: boolean;
}

interface StaffMember {
  user_id: string;
  name: string;
  roles: string[];
}

interface Group {
  code: string;
  label: string;
  members: number;
}

interface HistoryItem {
  key: string;
  on: string;
  text: string;
}

interface LearnerHit {
  learner_id: string;
  name: string;
  number: string;
}

interface Template {
  id: string;
  name: string;
  kind: Kind;
  priority: Priority;
  subject: string;
  body: string | null;
  needs_acceptance: boolean;
  learner_name: string | null;
  assignees: string[];
  group: string | null;
  due_in_days: number | null;
  repeat_days: number | null;
  next_on: string | null;
  active: boolean;
  created_by_name: string | null;
}

export const KIND_LABEL: Record<Kind, string> = {
  learner: "Learner",
  personal: "Personal",
  announcement: "Announcement",
  notification: "Notification",
};

export const PRIORITY_LABEL: Record<Priority, string> = { low: "Low", normal: "Normal", high: "High", urgent: "Urgent" };

const STATUS_LABEL: Record<Assignee["status"], string> = { new: "Not started", accepted: "Accepted", declined: "Declined", done: "Done" };

export function priorityTone(p: Priority): string {
  return p === "urgent" ? "tone-bad" : p === "high" ? "tone-warn" : p === "low" ? "tone-muted" : "";
}

/** "2 of 3 done" across the people a task is allocated to. */
export function progress(t: Pick<Task, "assignees">): string {
  const finished = t.assignees.filter((a) => a.status === "done" || a.status === "declined").length;
  return `${finished} of ${t.assignees.length} done`;
}

/** What I can do with a task, given where I am with it. */
export function myActions(t: Pick<Task, "status" | "kind" | "needs_acceptance" | "my_status">): string[] {
  if (t.status !== "open" || !t.my_status || t.my_status === "done" || t.my_status === "declined") return [];
  if (t.kind === "announcement") return ["read"];
  if (t.kind === "notification") return ["seen"];
  const out: string[] = [];
  if (t.needs_acceptance && t.my_status === "new") out.push("accept");
  else out.push("complete");
  if (t.kind === "learner") out.push("decline");
  return out;
}

const when = (iso: string) => new Date(iso).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

// --------------------------------------------------------------------------- the page

export function DaybookPage() {
  const [params, setParams] = useSearchParams();
  const view = (params.get("tab") as View | null) ?? "mine";
  const taskId = params.get("task");
  const [kind, setKind] = useState<Kind | "">("");
  const [writing, setWriting] = useState(false);
  const board = useLoad(() => api<Board>("/v1/daybook", { query: { view: view === "templates" ? "mine" : view, on: localToday() } }), [view]);
  const show = (next: Record<string, string>) => setParams(next);
  const b = board.data;
  const tabs: [View, string][] = [
    ["mine", "For me"],
    ["sent", "Sent"],
    ["templates", "Templates"],
    ...(b?.may_supervise ? ([["school", "School"]] as [View, string][]) : []),
  ];
  return (
    <div className="page">
      <PageHead eyebrow="Staff" title="Daybook">
        <Button onClick={() => setWriting(true)}>New task</Button>
      </PageHead>
      <ReminderBox reminders={b?.reminders ?? []} onOpen={(id) => show({ tab: view, task: id })} onAdded={board.reload} />
      {writing && (
        <NewTask
          mayAnnounce={!!b?.may_announce}
          onDone={(t) => {
            setWriting(false);
            board.reload();
            if (t) show({ tab: "sent", task: t.id });
          }}
        />
      )}
      <div className="row wrap" role="tablist" aria-label="Daybook">
        {tabs.map(([v, label]) => (
          <Button key={v} kind={view === v ? "primary" : "quiet"} onClick={() => show({ tab: v })}>
            {label}
          </Button>
        ))}
      </div>
      {taskId ? (
        <TaskPanel id={taskId} onBack={() => show({ tab: view })} onChanged={board.reload} />
      ) : view === "templates" ? (
        <Templates onUsed={(t) => show({ tab: "sent", task: t.id })} />
      ) : board.loading && !b ? (
        <Loading />
      ) : board.error ? (
        <ErrorNote error={board.error} />
      ) : (
        <>
          <div className="filters">
            <Field label="Type">
              {(id) => (
                <select id={id} value={kind} onChange={(e) => setKind(e.target.value as Kind | "")}>
                  <option value="">All</option>
                  {(Object.keys(KIND_LABEL) as Kind[]).map((k) => (
                    <option key={k} value={k}>
                      {KIND_LABEL[k]}
                    </option>
                  ))}
                </select>
              )}
            </Field>
          </div>
          <TaskList view={view} tasks={(b?.items ?? []).filter((t) => !kind || t.kind === kind)} onOpen={(id) => show({ tab: view, task: id })} />
        </>
      )}
    </div>
  );
}

function ReminderBox({ reminders, onOpen, onAdded }: { reminders: Reminder[]; onOpen: (id: string) => void; onAdded: () => void }) {
  const [text, setText] = useState("");
  const [on, setOn] = useState(localToday());
  const add = useAction(
    () => api<Task>("/v1/daybook/tasks", { method: "POST", json: { kind: "personal", subject: text, remind_on: on } }),
    () => {
      setText("");
      onAdded();
    },
  );
  return (
    <section className="reminder-box stack" aria-label="Reminders">
      <h2>Reminders</h2>
      {reminders.length ? (
        <ul className="plain">
          {reminders.map((r) => (
            <li key={r.task_id}>
              <button type="button" className="link" onClick={() => onOpen(r.task_id)}>
                {r.subject}
              </button>{" "}
              <span className={r.why === "overdue" ? "tone-bad" : "muted"}>
                {r.why === "overdue" ? `overdue since ${r.on}` : r.why}
              </span>
              {r.priority !== "normal" && <span className={`status ${priorityTone(r.priority)}`}>{PRIORITY_LABEL[r.priority]}</span>}
            </li>
          ))}
        </ul>
      ) : (
        <p className="small">Nothing due. Reminders you set, tasks due today and overdue tasks appear here.</p>
      )}
      <form
        className="row wrap"
        onSubmit={(e) => {
          e.preventDefault();
          void add.run();
        }}
      >
        <Field label="Remind me to">{(id) => <input id={id} value={text} onChange={(e) => setText(e.target.value)} maxLength={200} />}</Field>
        <Field label="On">{(id) => <input id={id} type="date" value={on} onChange={(e) => setOn(e.target.value)} />}</Field>
        <Button type="submit" kind="secondary" busy={add.busy}>
          Add reminder
        </Button>
      </form>
      <ErrorNote error={add.error} />
    </section>
  );
}

function TaskList({ view, tasks, onOpen }: { view: View; tasks: Task[]; onOpen: (id: string) => void }) {
  if (!tasks.length)
    return (
      <Empty title="Nothing here">
        {view === "mine" ? "Tasks allocated to you appear here." : view === "sent" ? "Tasks you create for others appear here." : "No open tasks at the school."}
      </Empty>
    );
  return (
    <div className="table-wrap">
      <table className="table">
        <thead>
          <tr>
            <th>Priority</th>
            <th>Type</th>
            <th>Task</th>
            <th>{view === "mine" ? "From" : "To"}</th>
            <th>Due</th>
            <th>Progress</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {tasks.map((t) => (
            <tr key={t.id}>
              <td>
                <span className={`status ${priorityTone(t.priority)}`}>{PRIORITY_LABEL[t.priority]}</span>
              </td>
              <td>{KIND_LABEL[t.kind]}</td>
              <td>
                {t.subject}
                {t.learner_name && <div className="small muted">{t.learner_name}</div>}
              </td>
              <td>{view === "mine" ? (t.created_by_name ?? "The Daybook") : (t.group_label ?? t.assignees.map((a) => a.name).join(", "))}</td>
              <td className={t.overdue ? "tone-bad" : ""}>{t.due_on ? `${t.due_on}${t.overdue ? " (overdue)" : ""}` : "—"}</td>
              <td>{t.status === "open" ? (view === "mine" && t.my_status ? STATUS_LABEL[t.my_status] : progress(t)) : t.status === "done" ? "Closed" : "Cancelled"}</td>
              <td>
                <Button kind="quiet" onClick={() => onOpen(t.id)}>
                  Open
                </Button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// --------------------------------------------------------------------------- one task

function TaskPanel({ id, onBack, onChanged }: { id: string; onBack: () => void; onChanged: () => void }) {
  const s = useSession();
  const d = useLoad(() => api<Task>(`/v1/daybook/tasks/${id}`), [id]);
  const [note, setNote] = useState("");
  const [reason, setReason] = useState("");
  const [more, setMore] = useState<string[]>([]);
  const done = () => {
    setNote("");
    setReason("");
    setMore([]);
    d.reload();
    onChanged();
  };
  const act = useAction((action: string, json?: unknown) => api<Task>(`/v1/daybook/tasks/${id}/${action}`, { method: "POST", json }), done);
  const staff = useLoad(() => api<{ items: StaffMember[]; groups: Group[] }>("/v1/daybook/staff"), []);
  if (d.loading && !d.data) return <Loading />;
  if (d.error) return <ErrorNote error={d.error} />;
  const t = d.data!;
  const actions = myActions(t);
  const mineToManage = t.status === "open" && t.kind !== "notification" && t.created_by === s.me?.user_id;
  const have = new Set(t.assignees.map((a) => a.user_id));
  return (
    <section className="panel stack" aria-label="Task">
      <div className="row wrap between">
        <h2>{t.subject}</h2>
        <span className="row wrap">
          <span className={`status ${priorityTone(t.priority)}`}>{PRIORITY_LABEL[t.priority]}</span>
          <span className="status">{KIND_LABEL[t.kind]}</span>
          <span className="status">{t.status === "open" ? "Open" : t.status === "done" ? "Closed" : "Cancelled"}</span>
        </span>
      </div>
      <Dl
        rows={[
          ["From", t.created_by_name ?? "The Daybook"],
          ["To", t.group_label ? `${t.group_label} (${t.assignees.length})` : t.assignees.map((a) => a.name).join(", ")],
          ...(t.learner_name ? ([["Learner", t.learner_name]] as [string, string][]) : []),
          ...(t.body ? ([["Details", <span style={{ whiteSpace: "pre-wrap" }}>{t.body}</span>]] as [string, React.ReactNode][]) : []),
          ["Due", t.due_on ? `${t.due_on}${t.overdue ? " (overdue)" : ""}` : "—"],
          ...(t.remind_on ? ([["Reminder", t.remind_on]] as [string, string][]) : []),
          ...(t.needs_acceptance ? ([["Acceptance", "Accepted before it is done"]] as [string, string][]) : []),
        ]}
      />
      {t.history && (
        <div className="note-warn">
          <strong>From the learner's record</strong>
          <pre className="small" style={{ whiteSpace: "pre-wrap", margin: 0 }}>
            {t.history}
          </pre>
        </div>
      )}
      <h3>Who has it</h3>
      <ul className="plain">
        {t.assignees.map((a) => (
          <li key={a.user_id}>
            {a.name}: <strong>{STATUS_LABEL[a.status]}</strong>
            {a.note ? ` — ${a.note}` : ""}
          </li>
        ))}
      </ul>
      {actions.length > 0 && (
        <div className="stack">
          {(actions.includes("complete") || actions.includes("decline")) && (
            <Field label={actions.includes("decline") ? "Note (needed to decline)" : "Note"} hint="What was done, or why not. At most 500 characters.">
              {(fid) => <input id={fid} value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} />}
            </Field>
          )}
          <div className="row wrap">
            {actions.includes("accept") && (
              <Button busy={act.busy} onClick={() => void act.run("accept")}>
                Accept
              </Button>
            )}
            {actions.includes("complete") && (
              <Button busy={act.busy} onClick={() => void act.run("complete", { note: reason || null })}>
                Complete
              </Button>
            )}
            {actions.includes("read") && (
              <Button busy={act.busy} onClick={() => void act.run("complete", { note: null })}>
                Mark as read
              </Button>
            )}
            {actions.includes("seen") && (
              <Button busy={act.busy} onClick={() => void act.run("complete", { note: null })}>
                Tick off
              </Button>
            )}
            {actions.includes("decline") && (
              <Button kind="quiet" busy={act.busy} onClick={() => void act.run("decline", { reason })}>
                Decline
              </Button>
            )}
          </div>
        </div>
      )}
      {t.kind !== "notification" && (
        <form
          className="row wrap"
          onSubmit={(e) => {
            e.preventDefault();
            void act.run("notes", { note });
          }}
        >
          <Field label="Add a note">{(fid) => <input id={fid} value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} />}</Field>
          <Button type="submit" kind="secondary" busy={act.busy}>
            Add note
          </Button>
        </form>
      )}
      {mineToManage && t.kind !== "personal" && (
        <details>
          <summary>Allocate to more people, or cancel</summary>
          <div className="stack">
            <fieldset className="checks">
              <legend>Also allocate to</legend>
              {(staff.data?.items ?? [])
                .filter((m) => !have.has(m.user_id))
                .map((m) => (
                  <label key={m.user_id}>
                    <input
                      type="checkbox"
                      checked={more.includes(m.user_id)}
                      onChange={(e) => setMore(e.target.checked ? [...more, m.user_id] : more.filter((x) => x !== m.user_id))}
                    />{" "}
                    {m.name}
                  </label>
                ))}
            </fieldset>
            <Button kind="secondary" disabled={!more.length} busy={act.busy} onClick={() => void act.run("allocate", { assignee_ids: more })}>
              Allocate
            </Button>
            <Field label="Why cancel it?">{(fid) => <input id={fid} value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} />}</Field>
            <Button kind="danger" busy={act.busy} onClick={() => void act.run("cancel", { reason })}>
              Cancel the task
            </Button>
          </div>
        </details>
      )}
      <ErrorNote error={act.error} />
      <h3>Audit trail</h3>
      <ol className="small">
        {t.events.map((e, i) => (
          <li key={i}>
            {when(e.at)} · {e.action} by {e.by ?? "the Daybook"}
            {e.note ? `: ${e.note}` : ""}
          </li>
        ))}
      </ol>
      <div>
        <Button kind="quiet" onClick={onBack}>
          Back to the list
        </Button>
      </div>
    </section>
  );
}

// --------------------------------------------------------------------------- creating

interface Draft {
  kind: Kind;
  subject: string;
  body: string;
  priority: Priority;
  due_on: string;
  remind_on: string;
  needs_acceptance: boolean;
  assignee_ids: string[];
  group: string;
  learner: LearnerHit | null;
  history_keys: string[];
}

/** The request body for a task from the form. */
export function taskBody(f: Draft) {
  const forOthers = f.kind !== "personal";
  return {
    kind: f.kind,
    subject: f.subject,
    body: f.body || null,
    priority: f.priority,
    due_on: f.due_on || null,
    remind_on: f.remind_on || null,
    needs_acceptance: f.kind === "learner" && f.needs_acceptance,
    assignee_ids: forOthers ? f.assignee_ids : [],
    group: forOthers && f.group ? f.group : null,
    learner_id: f.kind === "learner" ? (f.learner?.learner_id ?? null) : null,
    history_keys: f.kind === "learner" ? f.history_keys : [],
  };
}

function NewTask({ mayAnnounce, onDone }: { mayAnnounce: boolean; onDone: (t: Task | null) => void }) {
  const [f, setF] = useState<Draft>({
    kind: "learner",
    subject: "",
    body: "",
    priority: "normal",
    due_on: "",
    remind_on: "",
    needs_acceptance: false,
    assignee_ids: [],
    group: "",
    learner: null,
    history_keys: [],
  });
  const [q, setQ] = useState("");
  const [asked, setAsked] = useState("");
  const [tpl, setTpl] = useState({ name: "", repeat_days: "", start_on: "", due_in_days: "" });
  const staff = useLoad(() => api<{ items: StaffMember[]; groups: Group[] }>("/v1/daybook/staff"), []);
  const hits = useLoad(() => (asked.length >= 2 ? api<Items<LearnerHit>>("/v1/daybook/learners", { query: { q: asked } }) : Promise.resolve(null)), [asked]);
  const lid = f.learner?.learner_id;
  const history = useLoad(() => (lid ? api<Items<HistoryItem>>(`/v1/learners/${lid}/daybook-history`) : Promise.resolve(null)), [lid]);
  useEffect(() => setF((x) => ({ ...x, history_keys: [] })), [lid]);
  const create = useAction(() => api<Task>("/v1/daybook/tasks", { method: "POST", json: taskBody(f) }), (t) => onDone(t));
  const keep = useAction(
    () => {
      const b = taskBody(f);
      return api<Template>("/v1/daybook/templates", {
        method: "POST",
        json: {
          name: tpl.name,
          kind: b.kind,
          subject: b.subject,
          body: b.body,
          priority: b.priority,
          needs_acceptance: b.needs_acceptance,
          assignee_ids: b.assignee_ids,
          group: b.group,
          learner_id: b.learner_id,
          due_in_days: tpl.due_in_days ? Number(tpl.due_in_days) : null,
          repeat_days: tpl.repeat_days ? Number(tpl.repeat_days) : null,
          start_on: tpl.repeat_days ? tpl.start_on || null : null,
        },
      });
    },
    () => onDone(null),
  );
  const set = <K extends keyof Draft>(k: K, v: Draft[K]) => setF({ ...f, [k]: v });
  const toggle = (list: string[], v: string, on: boolean) => (on ? [...list, v] : list.filter((x) => x !== v));
  return (
    <section className="panel stack" aria-label="New task">
      <h2>New task</h2>
      <div className="row wrap">
        <Field label="Type">
          {(id) => (
            <select id={id} value={f.kind} onChange={(e) => set("kind", e.target.value as Kind)}>
              <option value="learner">Learner</option>
              <option value="personal">Personal</option>
              {mayAnnounce && <option value="announcement">Announcement</option>}
            </select>
          )}
        </Field>
        <Field label="Priority">
          {(id) => (
            <select id={id} value={f.priority} onChange={(e) => set("priority", e.target.value as Priority)}>
              {(Object.keys(PRIORITY_LABEL) as Priority[]).map((p) => (
                <option key={p} value={p}>
                  {PRIORITY_LABEL[p]}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label="Due">{(id) => <input id={id} type="date" value={f.due_on} onChange={(e) => set("due_on", e.target.value)} />}</Field>
        <Field label="Reminder">{(id) => <input id={id} type="date" value={f.remind_on} onChange={(e) => set("remind_on", e.target.value)} />}</Field>
      </div>
      <Field label="Subject">{(id) => <input id={id} value={f.subject} onChange={(e) => set("subject", e.target.value)} maxLength={200} />}</Field>
      <Field label="Details">{(id) => <textarea id={id} rows={3} value={f.body} onChange={(e) => set("body", e.target.value)} maxLength={4000} />}</Field>
      {f.kind === "learner" && (
        <div className="stack">
          {f.learner ? (
            <p>
              About <strong>{f.learner.name}</strong>{" "}
              <Button kind="quiet" onClick={() => set("learner", null)}>
                Change
              </Button>
            </p>
          ) : (
            <form
              className="row wrap"
              role="search"
              onSubmit={(e) => {
                e.preventDefault();
                setAsked(q.trim());
              }}
            >
              <Field label="Learner">{(id) => <input id={id} type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Name, LRN or admission number" />}</Field>
              <Button type="submit" kind="secondary">
                Find
              </Button>
            </form>
          )}
          {!f.learner && hits.data && (
            <ul className="plain">
              {hits.data.items.length ? (
                hits.data.items.map((h) => (
                  <li key={h.learner_id}>
                    <Button kind="quiet" onClick={() => set("learner", h)}>
                      {h.name}
                    </Button>
                  </li>
                ))
              ) : (
                <li className="muted">No learner found.</li>
              )}
            </ul>
          )}
          {f.learner && (history.data?.items.length ?? 0) > 0 && (
            <fieldset className="checks">
              <legend>Copy from the learner's record</legend>
              {history.data!.items.map((h) => (
                <label key={h.key}>
                  <input type="checkbox" checked={f.history_keys.includes(h.key)} onChange={(e) => set("history_keys", toggle(f.history_keys, h.key, e.target.checked))} /> {h.text}
                </label>
              ))}
            </fieldset>
          )}
          <label>
            <input type="checkbox" checked={f.needs_acceptance} onChange={(e) => set("needs_acceptance", e.target.checked)} /> They accept it first (a visit or a request); you are told when it is accepted and done
          </label>
        </div>
      )}
      {f.kind !== "personal" && (
        <div className="stack">
          <Field label="Group">
            {(id) => (
              <select id={id} value={f.group} onChange={(e) => set("group", e.target.value)}>
                <option value="">No group</option>
                {(staff.data?.groups ?? []).map((g) => (
                  <option key={g.code} value={g.code}>
                    {g.label} ({g.members})
                  </option>
                ))}
              </select>
            )}
          </Field>
          <fieldset className="checks">
            <legend>Allocate to</legend>
            {(staff.data?.items ?? []).map((m) => (
              <label key={m.user_id}>
                <input type="checkbox" checked={f.assignee_ids.includes(m.user_id)} onChange={(e) => set("assignee_ids", toggle(f.assignee_ids, m.user_id, e.target.checked))} /> {m.name}
              </label>
            ))}
          </fieldset>
        </div>
      )}
      <ErrorNote error={create.error ?? keep.error} />
      <div className="row wrap">
        <Button busy={create.busy} onClick={() => void create.run()}>
          {f.kind === "announcement" ? "Send the announcement" : f.kind === "personal" ? "Add to my Daybook" : "Create and allocate"}
        </Button>
        <Button kind="quiet" onClick={() => onDone(null)}>
          Cancel
        </Button>
      </div>
      <details>
        <summary>Keep as a template (to use again, or repeat)</summary>
        <div className="row wrap">
          <Field label="Template name">{(id) => <input id={id} value={tpl.name} onChange={(e) => setTpl({ ...tpl, name: e.target.value })} maxLength={120} />}</Field>
          <Field label="Repeat every (days)" hint="Leave empty to use it by hand.">
            {(id) => <input id={id} type="number" min={1} max={366} value={tpl.repeat_days} onChange={(e) => setTpl({ ...tpl, repeat_days: e.target.value })} />}
          </Field>
          <Field label="First on">{(id) => <input id={id} type="date" value={tpl.start_on} onChange={(e) => setTpl({ ...tpl, start_on: e.target.value })} />}</Field>
          <Field label="Due within (days)">
            {(id) => <input id={id} type="number" min={0} max={366} value={tpl.due_in_days} onChange={(e) => setTpl({ ...tpl, due_in_days: e.target.value })} />}
          </Field>
        </div>
        <Button kind="secondary" busy={keep.busy} onClick={() => void keep.run()}>
          Save template
        </Button>
      </details>
    </section>
  );
}

// --------------------------------------------------------------------------- templates

function Templates({ onUsed }: { onUsed: (t: Task) => void }) {
  const d = useLoad(() => api<Items<Template>>("/v1/daybook/templates"), []);
  const use = useAction((id: string) => api<Task>(`/v1/daybook/templates/${id}/use`, { method: "POST" }), onUsed);
  const stop = useAction((id: string) => api<Template>(`/v1/daybook/templates/${id}/stop`, { method: "POST" }), () => d.reload());
  if (d.loading && !d.data) return <Loading />;
  if (d.error) return <ErrorNote error={d.error} />;
  const items = d.data?.items ?? [];
  if (!items.length) return <Empty title="No templates">Keep a task as a template from New task, to use it again or repeat it.</Empty>;
  return (
    <>
      <ErrorNote error={use.error ?? stop.error} />
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th>Template</th>
              <th>Task</th>
              <th>To</th>
              <th>Repeats</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {items.map((t) => (
              <tr key={t.id}>
                <td>
                  {t.name}
                  <div className="small muted">
                    {KIND_LABEL[t.kind]} · {PRIORITY_LABEL[t.priority]}
                  </div>
                </td>
                <td>
                  {t.subject}
                  {t.learner_name && <div className="small muted">{t.learner_name}</div>}
                </td>
                <td>{[t.group ? t.group.replace("_", " ") : null, ...t.assignees].filter(Boolean).join(", ") || "Yourself"}</td>
                <td>{!t.active ? "Stopped" : t.repeat_days ? `Every ${t.repeat_days} days, next ${t.next_on}` : "By hand"}</td>
                <td className="row wrap">
                  {t.active && (
                    <>
                      <Button kind="quiet" busy={use.busy} onClick={() => void use.run(t.id)}>
                        Use now
                      </Button>
                      <Button kind="quiet" busy={stop.busy} onClick={() => void stop.run(t.id)}>
                        Stop
                      </Button>
                    </>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
