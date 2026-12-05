/**
 * Lesson registers and absence requests (ADR-035).
 * - Subject teachers take a register at each lesson (subject, day, period). A learner present at
 *   registration and absent from the lesson is reported to the class teacher.
 * - Parents ask for a child to be absent; the class teacher (or the head) approves or declines it.
 *   Approved days are recorded as excused.
 */
import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { useLoad, useSession } from "../session";
import { Button, Empty, ErrorNote, Field, Loading, PageHead, Status, useAction } from "../components/ui";
import type { Items } from "../types";
import { initialMark, localToday, MarkRows, RequestNote, type Marks, type Status as Mark } from "./Attendance";

// --------------------------------------------------------------------------- lesson registers

interface LessonSlot {
  offering_id: string;
  subject: string;
  class_name: string;
  periods_taken: number[];
}

interface LessonMark {
  learner_id: string;
  name: string;
  status: Mark | null;
  reason: string | null;
  at_registration: Mark | null;
  request: string | null;
  demo: boolean;
}

interface Lesson {
  offering_id: string;
  subject: string;
  class_name: string;
  on_date: string;
  period_no: number;
  taken: boolean;
  taken_at: string | null;
  closed_reason: string | null;
  marks: LessonMark[];
  counts: Record<Mark, number>;
  topic_id: string | null;
  topic: string | null;
  cover_reason: string | null;
  assigned: boolean;
  week_now: number | null;
  scheme: SchemeTopic[];
}

export interface SchemeTopic {
  id: string;
  entry_id: string;
  term_no: number;
  week_no: number;
  position: number;
  title: string;
  outcomes: string | null;
}

export const PERIODS = Array.from({ length: 12 }, (_, i) => i + 1);

/** "Was present at registration": the hint shown beside a learner in a lesson register. */
export function registrationHint(status: Mark | null): string | null {
  if (status === null) return null;
  return status === "present" || status === "late" ? "at registration" : `${status} at registration`;
}

export function LessonsPage() {
  const s = useSession();
  const [on, setOn] = useState(localToday());
  const slots = useLoad(() => api<Items<LessonSlot>>("/v1/me/lessons", { query: { on } }), [on]);
  const [offering, setOffering] = useState("");
  const [period, setPeriod] = useState(1);
  const items = slots.data?.items ?? [];
  useEffect(() => {
    if (!offering && items.length) setOffering(items[0]!.offering_id);
  }, [items, offering]);
  const slot = items.find((x) => x.offering_id === offering);
  return (
    <div className="page">
      <PageHead eyebrow="Attendance" title="Lesson register" />
      <p className="small muted">
        Take a register at each lesson. Anyone who was at registration this morning but is absent from your lesson is reported to their class teacher.
      </p>
      {slots.loading && !slots.data && <Loading />}
      <ErrorNote error={slots.error} />
      {slots.data && !items.length && <Empty title="No subjects">You are not assigned to teach any subject this session.</Empty>}
      {items.length > 0 && (
        <div className="filters">
          <Field label="Subject">
            {(id) => (
              <select id={id} value={offering} onChange={(e) => setOffering(e.target.value)}>
                {items.map((x) => (
                  <option key={x.offering_id} value={x.offering_id}>
                    {x.subject} · {x.class_name}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Field label="Date">{(id) => <input id={id} type="date" value={on} max={localToday()} onChange={(e) => setOn(e.target.value)} />}</Field>
          <Field label="Period">
            {(id) => (
              <select id={id} value={period} onChange={(e) => setPeriod(Number(e.target.value))}>
                {PERIODS.map((n) => (
                  <option key={n} value={n}>
                    Period {n}
                    {slot?.periods_taken.includes(n) ? " (taken)" : ""}
                  </option>
                ))}
              </select>
            )}
          </Field>
        </div>
      )}
      {slot && (
        <LessonSheet
          key={`${slot.offering_id}${on}${period}`}
          offeringId={slot.offering_id}
          on={on}
          period={period}
          amend={s.can("attendance:amend")}
          onSaved={slots.reload}
        />
      )}
    </div>
  );
}

function LessonSheet({ offeringId, on, period, amend, onSaved }: { offeringId: string; on: string; period: number; amend: boolean; onSaved: () => void }) {
  const r = useLoad(() => api<Lesson>(`/v1/offerings/${offeringId}/lesson-register`, { query: { on, period } }), [offeringId, on, period]);
  const [marks, setMarks] = useState<Marks>({});
  const [why, setWhy] = useState("");
  const [topic, setTopic] = useState("");
  const [cover, setCover] = useState("");
  const [saved, setSaved] = useState(false);
  useEffect(() => {
    if (r.data) {
      setMarks(Object.fromEntries(r.data.marks.map((m) => [m.learner_id, initialMark(m)])));
      setTopic(r.data.topic_id ?? "");
      setCover(r.data.cover_reason ?? "");
    }
  }, [r.data]);
  const save = useAction(
    () =>
      api<Lesson>(`/v1/offerings/${offeringId}/lesson-register`, {
        method: "PUT",
        json: {
          on,
          period,
          marks: Object.entries(marks).map(([learner_id, m]) => ({ learner_id, status: m.status, reason: m.reason || null })),
          amend_reason: why || null,
          topic_id: topic || null,
          cover_reason: cover.trim() || null,
        },
      }),
    () => {
      setSaved(true);
      r.reload();
      onSaved();
    },
  );
  const counts = useMemo(() => {
    const c: Record<Mark, number> = { present: 0, late: 0, absent: 0, excused: 0 };
    Object.values(marks).forEach((m) => (c[m.status] += 1));
    return c;
  }, [marks]);
  if (r.loading && !r.data) return <Loading />;
  if (r.error) return <ErrorNote error={r.error} />;
  const x = r.data!;
  if (x.closed_reason) return <p className="note-info">No lesson on this day: {x.closed_reason}.</p>;
  if (!x.marks.length) return <Empty title="Nobody takes this subject on this day" />;
  const past = on < localToday();
  return (
    <section className="panel stack" aria-label={`${x.subject} register`}>
      <div className="row wrap between">
        <h2>
          {x.subject} · {x.class_name} · Period {x.period_no}
        </h2>
        <span className={x.taken ? "status tone-good" : "status tone-warn"}>{x.taken ? "Taken" : "Not taken yet"}</span>
      </div>
      <p className="small muted" role="status">
        {counts.present} present · {counts.late} late · {counts.absent} absent · {counts.excused} excused, of {x.marks.length}
      </p>
      {x.scheme.length > 0 && (
        <Field label="Topic taught" hint={x.week_now ? `Week ${x.week_now} of the term. From the scheme of work.` : "From the scheme of work."}>
          {(id) => (
            <select id={id} value={topic} onChange={(e) => setTopic(e.target.value)}>
              <option value="">Choose the topic</option>
              {x.scheme.map((t) => (
                <option key={t.id} value={t.id}>
                  Week {t.week_no}: {t.title}
                </option>
              ))}
            </select>
          )}
        </Field>
      )}
      {!x.assigned && (
        <Field label="Why are you taking this lesson?" hint="You are not this subject's teacher. The head sees the reason.">
          {(id) => <input id={id} value={cover} onChange={(e) => setCover(e.target.value)} maxLength={200} />}
        </Field>
      )}
      <MarkRows
        rows={x.marks.map((m) => ({
          ...m,
          note: (
            <>
              {m.at_registration && <span className="small muted">{registrationHint(m.at_registration)}</span>} {m.request && <RequestNote text={m.request} />}
            </>
          ),
        }))}
        marks={marks}
        onChange={(next) => {
          setSaved(false);
          setMarks(next);
        }}
      />
      {past && x.taken && amend && (
        <Field label="Why are you correcting this register?" hint="Kept with the correction.">
          {(id) => <input id={id} value={why} onChange={(e) => setWhy(e.target.value)} maxLength={200} />}
        </Field>
      )}
      <ErrorNote error={save.error} />
      {saved && !save.error && (
        <p className="note-info" role="status">
          Lesson register saved.
        </p>
      )}
      <div className="row wrap">
        <Button busy={save.busy} onClick={() => void save.run()}>
          {x.taken ? "Save changes" : "Save register"}
        </Button>
        <Button kind="quiet" onClick={() => setMarks(Object.fromEntries(Object.keys(marks).map((k) => [k, { status: "present" as Mark, reason: "" }])))}>
          Mark everyone present
        </Button>
      </div>
    </section>
  );
}

// --------------------------------------------------------------------------- absence requests

export interface AbsenceRequest {
  id: string;
  learner_id: string;
  learner_name: string;
  class_id: string;
  class_name: string;
  from_date: string;
  to_date: string;
  days: number;
  category: string;
  category_label: string;
  note: string | null;
  status: "requested" | "approved" | "declined" | "withdrawn";
  requested_by: string;
  requested_at: string;
  decided_by: string | null;
  decided_at: string | null;
  decision_note: string | null;
  mine: boolean;
}

export const CATEGORIES: [string, string][] = [
  ["illness", "Illness"],
  ["medical_appointment", "Medical appointment"],
  ["bereavement", "Bereavement"],
  ["religious_observance", "Religious observance"],
  ["family", "Family reasons"],
  ["other", "Other"],
];

const day = (d: string) => new Date(`${d}T12:00`).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });

/** "Mon 23 Nov" or "Mon 23 Nov to Tue 24 Nov". */
export function dates(r: Pick<AbsenceRequest, "from_date" | "to_date">): string {
  return r.from_date === r.to_date ? day(r.from_date) : `${day(r.from_date)} to ${day(r.to_date)}`;
}

/** The parent may withdraw a request until it starts (or any time while it is only requested). */
export function mayWithdraw(r: Pick<AbsenceRequest, "status" | "from_date">, today: string): boolean {
  return r.status === "requested" || (r.status === "approved" && r.from_date > today);
}

export function AbsenceRequestsPage() {
  const [status, setStatus] = useState("requested");
  const d = useLoad(() => api<Items<AbsenceRequest>>("/v1/absence-requests", { query: status ? { status } : {} }), [status]);
  return (
    <div className="page">
      <PageHead eyebrow="Attendance" title="Absence requests" />
      <p className="small muted">Parents ask for a child to be absent. Approved days are recorded as excused, including registers already taken.</p>
      <div className="filters">
        <Field label="Show">
          {(id) => (
            <select id={id} value={status} onChange={(e) => setStatus(e.target.value)}>
              <option value="requested">Waiting for a decision</option>
              <option value="approved">Approved</option>
              <option value="declined">Declined</option>
              <option value="withdrawn">Withdrawn</option>
              <option value="">All</option>
            </select>
          )}
        </Field>
      </div>
      {d.loading && !d.data && <Loading />}
      <ErrorNote error={d.error} />
      {d.data && !d.data.items.length && <Empty title="No absence requests" />}
      <ul className="stack" aria-label="Absence requests">
        {d.data?.items.map((r) => (
          <StaffRequest key={r.id} r={r} onChange={d.reload} />
        ))}
      </ul>
    </div>
  );
}

function StaffRequest({ r, onChange }: { r: AbsenceRequest; onChange: () => void }) {
  const [declining, setDeclining] = useState(false);
  const [note, setNote] = useState("");
  const decide = useAction(async (approve: boolean) => api(`/v1/absence-requests/${r.id}/decide`, { json: { approve, note: note || null } }), onChange);
  return (
    <li className="panel stack">
      <div className="row wrap">
        <strong>{r.learner_name}</strong>
        <span className="small muted">{r.class_name}</span>
        <Status value={r.status} />
      </div>
      <div>
        {r.category_label}, {dates(r)}
        {r.note && <> · “{r.note}”</>}
      </div>
      <div className="small muted">
        Asked by {r.requested_by}
        {r.decided_by && <> · {r.status} by {r.decided_by}</>}
        {r.decision_note && <> · {r.decision_note}</>}
      </div>
      <ErrorNote error={decide.error} />
      {r.status === "requested" && !declining && (
        <div className="row wrap">
          <Button busy={decide.busy} onClick={() => void decide.run(true)}>
            Approve
          </Button>
          <Button kind="secondary" onClick={() => setDeclining(true)}>
            Decline
          </Button>
        </div>
      )}
      {declining && (
        <form
          className="row wrap"
          onSubmit={(e) => {
            e.preventDefault();
            void decide.run(false);
          }}
        >
          <label>
            Why is it declined?{" "}
            <input value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} required minLength={3} />
          </label>
          <Button busy={decide.busy} type="submit" kind="secondary">
            Decline it
          </Button>
        </form>
      )}
    </li>
  );
}

/** For "My children": ask for an absence, and see the requests made. */
export function ParentAbsence({ learnerId, name, requests, onChange }: { learnerId: string; name: string; requests: AbsenceRequest[]; onChange: () => void }) {
  const today = localToday();
  const [open, setOpen] = useState(false);
  const [from, setFrom] = useState(today);
  const [to, setTo] = useState(today);
  const [category, setCategory] = useState("illness");
  const [note, setNote] = useState("");
  const [sent, setSent] = useState(false);
  const send = useAction(
    async () =>
      api(`/v1/learners/${learnerId}/absence-requests`, {
        json: { from_date: from, to_date: to < from ? from : to, category, note: note || null },
      }),
    () => {
      setOpen(false);
      setNote("");
      setSent(true);
      onChange();
    },
  );
  const withdraw = useAction(async (id: string) => api(`/v1/absence-requests/${id}/withdraw`, { method: "POST" }), onChange);
  return (
    <div className="stack">
      <h3 className="small">Absence</h3>
      {sent && (
        <p className="note-info" role="status">
          Sent to the class teacher.
        </p>
      )}
      {!open && (
        <div>
          <Button kind="secondary" onClick={() => setOpen(true)}>
            Ask for {name} to be absent
          </Button>
        </div>
      )}
      {open && (
        <form
          className="stack"
          aria-label={`Absence request for ${name}`}
          onSubmit={(e) => {
            e.preventDefault();
            setSent(false);
            void send.run();
          }}
        >
          <div className="filters">
            <Field label="First day">{(id) => <input id={id} type="date" value={from} onChange={(e) => setFrom(e.target.value)} required />}</Field>
            <Field label="Last day">{(id) => <input id={id} type="date" value={to} min={from} onChange={(e) => setTo(e.target.value)} required />}</Field>
            <Field label="Reason">
              {(id) => (
                <select id={id} value={category} onChange={(e) => setCategory(e.target.value)}>
                  {CATEGORIES.map(([v, l]) => (
                    <option key={v} value={v}>
                      {l}
                    </option>
                  ))}
                </select>
              )}
            </Field>
          </div>
          <Field label="Anything the school should know" hint={category === "other" ? "Required for “Other”." : "Optional."}>
            {(id) => <input id={id} value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} required={category === "other"} />}
          </Field>
          <ErrorNote error={send.error} />
          <div className="row wrap">
            <Button busy={send.busy} type="submit">
              Send request
            </Button>
            <Button kind="quiet" type="button" onClick={() => setOpen(false)}>
              Cancel
            </Button>
          </div>
        </form>
      )}
      <ErrorNote error={withdraw.error} />
      {requests.length > 0 && (
        <ul className="plain" aria-label={`Absence requests for ${name}`}>
          {requests.map((r) => (
            <li key={r.id} className="row wrap">
              <span>
                {r.category_label}, {dates(r)}
              </span>
              <Status value={r.status} />
              {r.decision_note && <span className="small muted">{r.decision_note}</span>}
              {mayWithdraw(r, today) && (
                <Button kind="quiet" busy={withdraw.busy} onClick={() => void withdraw.run(r.id)}>
                  Withdraw
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
