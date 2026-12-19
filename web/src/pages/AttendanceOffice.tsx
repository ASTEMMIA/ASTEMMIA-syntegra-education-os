import { useState } from "react";
import { api, download, saveBlob } from "../api";
import { useAcademicSession, useClasses } from "../academic";
import { useLoad, useSession } from "../session";
import { Button, DemoBadge, Empty, ErrorNote, Field, Loading, PageHead, Status, useAction } from "../components/ui";
import { NeedInstitution } from "../App";
import type { Items } from "../types";
import { date, words } from "../format";
import type { Code } from "./Attendance";
import { localToday } from "./Attendance";

/* Attendance, complete (ADR-064): the office's day (missing registers, early leavers, the fire
 * roll), follow-up of unexplained absences, persistent absence and interventions, analytics,
 * off-site registers, the school day and codes, and the State's return. */

interface Missing {
  class_id: string;
  class_name: string;
  session: string;
  teacher: string | null;
}
interface Leave {
  id: string;
  learner_id: string;
  name: string;
  class_name: string | null;
  left_at: string;
  reason: string;
  collected_by: string | null;
  returned_at: string | null;
  demo: boolean;
}
interface RollLine {
  learner_id: string;
  name: string;
  status: string;
  note: string | null;
  demo: boolean;
}
interface Roll {
  school_name: string;
  at: string;
  session: string;
  on_site: number;
  classes: { class_id: string; class_name: string; register_taken: boolean; on_site: number; learners: RollLine[] }[];
  staff: { name: string; since: string | null }[];
}
interface FollowUp {
  id: string;
  learner_id: string;
  name: string;
  class_name: string;
  on_date: string;
  session: string;
  status: string;
  attempts: number;
  resolution_code: string | null;
  guardian: string | null;
  guardian_phone: string | null;
  demo: boolean;
  history: { at: string; status: string; note: string | null }[];
}
interface Intervention {
  id: string;
  learner_id: string;
  name: string;
  kind: string;
  status: string;
  opened_on: string;
  review_on: string;
  review_due: boolean;
  rate_at_start: string | null;
  rate_at_review: string | null;
  plan: string;
  outcome: string | null;
}
interface Absentee {
  learner_id: string;
  name: string;
  class_name: string;
  registers: number;
  rate: number;
  unauthorised: number;
  open_intervention: Intervention | null;
  demo: boolean;
}
interface Analytics {
  start: string;
  end: string;
  registers: number;
  rate: number | null;
  counts: Record<string, number>;
  by_class: { class_id: string; class_name: string; marks: number; rate: number | null }[];
  by_weekday: { day: string; rate: number | null }[];
  by_week: { week_of: string; rate: number | null }[];
  by_code: { code: string; label: string; marks: number }[];
  late_marks: number;
  average_minutes_late: number | null;
  persistent_absentees: number;
  unexplained_open: number;
  demo: boolean;
}
interface Period {
  kind: string;
  code: string;
  label: string;
  starts_at: string;
  ends_at: string;
  register_closes_at: string | null;
}
interface Offsite {
  id: string;
  kind: string;
  title: string;
  on_date: string;
  location: string;
  taken: boolean;
  learners: { learner_id: string; name: string; status: string; demo: boolean }[];
}
interface ReturnLine {
  institution_id: string;
  institution: string;
  lga: string | null;
  registers: number;
  possible: number;
  attended: number;
  authorised: number;
  unauthorised: number;
  rate: number | null;
  persistent_absentees: number;
}

export function pct(r: number | null | undefined): string {
  return r === null || r === undefined ? "—" : `${Math.round(r * 1000) / 10}%`;
}
const hm = (t: string | null) => (t ? t.slice(0, 5) : "—");

type Tab = "today" | "followup" | "persistent" | "analytics" | "offsite" | "settings" | "return";

export function AttendanceOfficePage() {
  const s = useSession();
  const inst = s.institution;
  const [tab, setTab] = useState<Tab>(inst ? "today" : "return");
  const officer = s.can("monitoring:view");
  const tabs: [Tab, string, boolean][] = [
    ["today", "Today", !!inst],
    ["followup", "Follow-up", !!inst],
    ["persistent", "Persistent absence", !!inst],
    ["analytics", "Analytics", !!inst],
    ["offsite", "Trips and fixtures", !!inst],
    ["settings", "School day and codes", !!inst],
    ["return", "Attendance return", officer || s.can("attendance:amend")],
  ];
  if (!inst && !officer) return <NeedInstitution />;
  return (
    <div className="page">
      <PageHead eyebrow={inst?.name ?? "Schools in your area"} title="Attendance office" />
      <div className="tabs" role="tablist">
        {tabs
          .filter(([, , show]) => show)
          .map(([k, label]) => (
            <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)}>
              {label}
            </button>
          ))}
      </div>
      {inst && tab === "today" && <Today institutionId={inst.id} />}
      {inst && tab === "followup" && <FollowUps institutionId={inst.id} />}
      {inst && tab === "persistent" && <Persistent institutionId={inst.id} />}
      {inst && tab === "analytics" && <AnalyticsView institutionId={inst.id} />}
      {inst && tab === "offsite" && <OffsiteView institutionId={inst.id} />}
      {inst && tab === "settings" && <Settings institutionId={inst.id} />}
      {tab === "return" && <Return />}
    </div>
  );
}

// --------------------------------------------------------------------------- today

function Today({ institutionId }: { institutionId: string }) {
  const s = useSession();
  const missing = useLoad(() => api<Items<Missing>>(`/v1/institutions/${institutionId}/missing-registers`), [institutionId]);
  const leaves = useLoad(() => api<Items<Leave>>(`/v1/institutions/${institutionId}/early-leavers`), [institutionId]);
  const [roll, setRoll] = useState(false);
  const [reminded, setReminded] = useState<number | null>(null);
  const remind = useAction(
    () => api<{ reminded: number }>(`/v1/institutions/${institutionId}/missing-registers/remind`, { json: {} }),
    (r) => {
      setReminded(r.reminded);
      missing.reload();
    },
  );
  const back = useAction((id: string) => api(`/v1/early-leavers/${id}/back`, { json: { at: new Date().toTimeString().slice(0, 5) } }), leaves.reload);
  return (
    <div className="stack">
      <section className="panel" aria-label="Missing registers">
        <h2>Registers not taken</h2>
        {missing.data && missing.data.items.length === 0 && <p className="good small">Every register due so far today is taken.</p>}
        <ul className="plain">
          {(missing.data?.items ?? []).map((m) => (
            <li key={`${m.class_id}-${m.session}`}>
              <strong>{m.class_name}</strong> · {m.session === "am" ? "Morning" : "Afternoon"} · {m.teacher ?? "no class teacher"}
            </li>
          ))}
        </ul>
        {s.can("attendance:amend") && (missing.data?.items.length ?? 0) > 0 && (
          <Button busy={remind.busy} onClick={() => void remind.run()}>
            Remind the class teachers
          </Button>
        )}
        {reminded !== null && <p className="small good">Reminded {reminded} teacher(s).</p>}
        <ErrorNote error={remind.error} />
      </section>
      <section className="panel" aria-label="Early leavers">
        <h2>Signed out today</h2>
        {leaves.data && leaves.data.items.length === 0 && <p className="muted small">Nobody has left early today.</p>}
        <ul className="plain">
          {(leaves.data?.items ?? []).map((l) => (
            <li key={l.id}>
              <strong>{l.name}</strong> <DemoBadge demo={l.demo} /> · {l.class_name} · left {hm(l.left_at)} · {l.reason}
              {l.collected_by && <span className="small muted"> · collected by {l.collected_by}</span>}
              {l.returned_at ? (
                <span className="small good"> · back {hm(l.returned_at)}</span>
              ) : (
                <button className="link" onClick={() => void back.run(l.id)}>
                  Signed back in
                </button>
              )}
            </li>
          ))}
        </ul>
        <SignOut onDone={leaves.reload} />
      </section>
      <section className="panel" aria-label="Fire roll">
        <div className="row wrap between">
          <h2>Fire and evacuation roll</h2>
          <Button kind="primary" onClick={() => setRoll(!roll)}>
            {roll ? "Hide the roll" : "Show the roll now"}
          </Button>
        </div>
        {roll && <FireRoll institutionId={institutionId} />}
      </section>
    </div>
  );
}

function SignOut({ onDone }: { onDone: () => void }) {
  const s = useSession();
  const sess = useAcademicSession();
  const classes = useClasses(s.institution?.id, sess.session?.id);
  const [cls, setCls] = useState("");
  const list = useLoad(
    () => (cls ? api<Items<{ learner_id: string; first_name: string; family_name: string }>>(`/v1/classes/${cls}/learners`) : Promise.resolve(null)),
    [cls],
  );
  const [f, setF] = useState({ learner_id: "", left_at: new Date().toTimeString().slice(0, 5), reason: "", collected_by: "" });
  const go = useAction(() => api("/v1/early-leavers", { json: { ...f, collected_by: f.collected_by || null } }), () => {
    setF({ ...f, learner_id: "", reason: "", collected_by: "" });
    onDone();
  });
  return (
    <details>
      <summary>Sign a learner out</summary>
      <div className="row wrap">
        <Field label="Class">
          {(id) => (
            <select id={id} value={cls} onChange={(e) => setCls(e.target.value)}>
              <option value="">Choose…</option>
              {(classes.data?.items ?? []).map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label="Learner">
          {(id) => (
            <select id={id} value={f.learner_id} onChange={(e) => setF({ ...f, learner_id: e.target.value })}>
              <option value="">Choose…</option>
              {(list.data?.items ?? []).map((l) => (
                <option key={l.learner_id} value={l.learner_id}>
                  {l.family_name}, {l.first_name}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label="Left at">{(id) => <input id={id} type="time" value={f.left_at} onChange={(e) => setF({ ...f, left_at: e.target.value })} />}</Field>
        <Field label="Reason">{(id) => <input id={id} value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} />}</Field>
        <Field label="Collected by">{(id) => <input id={id} value={f.collected_by} onChange={(e) => setF({ ...f, collected_by: e.target.value })} />}</Field>
        <Button busy={go.busy} disabled={!f.learner_id || f.reason.trim().length < 3} onClick={() => void go.run()}>
          Sign out
        </Button>
      </div>
      <ErrorNote error={go.error} />
    </details>
  );
}

function FireRoll({ institutionId }: { institutionId: string }) {
  const r = useLoad(() => api<Roll>(`/v1/institutions/${institutionId}/fire-roll`), [institutionId]);
  if (!r.data) return r.loading ? <Loading /> : <ErrorNote error={r.error} />;
  const x = r.data;
  return (
    <div className="stack print-area" aria-label="Fire roll">
      <p className="cbt-big">
        {x.on_site} learners and {x.staff.length} staff should be on site ({x.session === "am" ? "morning" : "afternoon"} register)
      </p>
      <Button onClick={() => window.print()}>Print the roll</Button>
      <div className="panels">
        {x.classes.map((c) => (
          <section key={c.class_id} className="panel">
            <h3>
              {c.class_name} · {c.on_site}
            </h3>
            {!c.register_taken && <p className="warn small">Register not taken: everyone on the class list is shown.</p>}
            <ul className="plain small">
              {c.learners.map((l) => (
                <li key={l.learner_id} className={l.status === "on site" || l.status === "unknown" ? "" : "muted"}>
                  ☐ {l.name} <DemoBadge demo={l.demo} /> {l.status !== "on site" && <em>({l.status}{l.note ? `: ${l.note}` : ""})</em>}
                </li>
              ))}
            </ul>
          </section>
        ))}
        <section className="panel">
          <h3>Staff · {x.staff.length}</h3>
          <ul className="plain small">
            {x.staff.map((p) => (
              <li key={p.name}>
                ☐ {p.name} {p.since && <span className="muted">since {p.since}</span>}
              </li>
            ))}
          </ul>
        </section>
      </div>
    </div>
  );
}

// --------------------------------------------------------------------------- follow-up

function FollowUps({ institutionId }: { institutionId: string }) {
  const s = useSession();
  const office = s.can("attendance:amend");
  const list = useLoad(() => api<Items<FollowUp>>(`/v1/institutions/${institutionId}/absence-followups`), [institutionId]);
  const codes = useLoad(() => api<Items<Code>>(`/v1/institutions/${institutionId}/attendance-codes`), [institutionId]);
  const [opened, setOpened] = useState<number | null>(null);
  const chase = useAction(
    () => api<{ opened: number }>(`/v1/institutions/${institutionId}/absence-followups/chase`, { json: {} }),
    (r) => {
      setOpened(r.opened);
      list.reload();
    },
  );
  return (
    <div className="stack">
      <p className="small muted">Absences with no reason in the last five school days. Record each call; resolve with the reason's code, or close as unauthorised.</p>
      {office && (
        <Button busy={chase.busy} onClick={() => void chase.run()}>
          Find absences with no reason
        </Button>
      )}
      {opened !== null && <p className="small">{opened} new.</p>}
      <ErrorNote error={chase.error ?? list.error} />
      {list.data && list.data.items.length === 0 && <Empty title="Nothing to chase" />}
      <div className="panels">
        {(list.data?.items ?? []).map((f) => (
          <FollowUpCard key={f.id} f={f} codes={(codes.data?.items ?? []).filter((c) => c.active && c.code !== "N")} office={office} done={list.reload} />
        ))}
      </div>
    </div>
  );
}

function FollowUpCard({ f, codes, office, done }: { f: FollowUp; codes: Code[]; office: boolean; done: () => void }) {
  const [note, setNote] = useState("");
  const [code, setCode] = useState("I");
  const contact = useAction(() => api(`/v1/absence-followups/${f.id}/contact`, { json: { note } }), () => {
    setNote("");
    done();
  });
  const resolve = useAction((close: boolean) => api(`/v1/absence-followups/${f.id}/resolve`, { json: { code, note: note || null, close } }), done);
  return (
    <section className="panel" aria-label={`Follow-up ${f.name}, ${f.on_date} ${f.session}`}>
      <h3>
        {f.name} <DemoBadge demo={f.demo} />
      </h3>
      <p className="small">
        {f.class_name} · absent {date(f.on_date)} ({f.session.toUpperCase()}) · <Status value={f.status} /> · {f.attempts} contact{f.attempts === 1 ? "" : "s"}
      </p>
      {f.guardian && (
        <p className="small">
          {f.guardian} · <a href={`tel:${f.guardian_phone}`}>{f.guardian_phone}</a>
        </p>
      )}
      <ol className="timeline small">
        {f.history.map((h, i) => (
          <li key={i}>
            {words(h.status)}
            {h.note ? `: ${h.note}` : ""}
          </li>
        ))}
      </ol>
      {office && (
        <div className="stack">
          <Field label="What happened">{(id) => <input id={id} value={note} onChange={(e) => setNote(e.target.value)} />}</Field>
          <div className="row wrap">
            <Button busy={contact.busy} disabled={note.trim().length < 3} onClick={() => void contact.run()}>
              Record the call
            </Button>
            <select aria-label="Reason code" value={code} onChange={(e) => setCode(e.target.value)}>
              {codes.map((c) => (
                <option key={c.code} value={c.code}>
                  {c.code} · {c.label}
                </option>
              ))}
            </select>
            <Button kind="primary" busy={resolve.busy} onClick={() => void resolve.run(false)}>
              Reason received
            </Button>
            <Button kind="danger" busy={resolve.busy} onClick={() => void resolve.run(true)}>
              Close as unauthorised
            </Button>
          </div>
          <ErrorNote error={contact.error ?? resolve.error} />
        </div>
      )}
    </section>
  );
}

// --------------------------------------------------------------------------- persistent absence

function Persistent({ institutionId }: { institutionId: string }) {
  const s = useSession();
  const list = useLoad(() => api<Items<Absentee> & { policy: { threshold: number; min_sessions: number }; start: string; end: string }>(`/v1/institutions/${institutionId}/persistent-absence`), [institutionId]);
  const ivs = useLoad(() => api<Items<Intervention>>(`/v1/institutions/${institutionId}/attendance-interventions`), [institutionId]);
  const [open, setOpen] = useState<string | null>(null);
  const office = s.can("attendance:amend");
  const reload = () => {
    list.reload();
    ivs.reload();
  };
  return (
    <div className="stack">
      {list.data && (
        <p className="small muted">
          Below {list.data.policy.threshold}% over at least {list.data.policy.min_sessions} registers, {date(list.data.start)} to {date(list.data.end)}.
        </p>
      )}
      <ErrorNote error={list.error} />
      {list.data && list.data.items.length === 0 && <Empty title="No persistent absence" />}
      {list.data && list.data.items.length > 0 && (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Learner</th>
                <th>Class</th>
                <th className="num">Attendance</th>
                <th className="num">Unauthorised</th>
                <th>Intervention</th>
              </tr>
            </thead>
            <tbody>
              {list.data.items.map((p) => (
                <tr key={p.learner_id}>
                  <td>
                    {p.name} <DemoBadge demo={p.demo} />
                  </td>
                  <td>{p.class_name}</td>
                  <td className="num overdue">{pct(p.rate)}</td>
                  <td className="num">{p.unauthorised}</td>
                  <td>
                    {p.open_intervention ? (
                      `${words(p.open_intervention.kind)}, review ${date(p.open_intervention.review_on)}`
                    ) : office ? (
                      <button className="link" onClick={() => setOpen(p.learner_id)}>
                        Start an intervention
                      </button>
                    ) : (
                      "—"
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {open && <NewIntervention learnerId={open} done={() => { setOpen(null); reload(); }} />}
      <h2>Interventions under way</h2>
      {ivs.data && ivs.data.items.length === 0 && <p className="muted small">None open.</p>}
      <div className="panels">
        {(ivs.data?.items ?? []).map((i) => (
          <InterventionCard key={i.id} i={i} office={office} done={reload} />
        ))}
      </div>
    </div>
  );
}

function NewIntervention({ learnerId, done }: { learnerId: string; done: () => void }) {
  const two = new Date(Date.now() + 14 * 86400_000).toISOString().slice(0, 10);
  const [f, setF] = useState({ kind: "attendance_plan", plan: "", review_on: two });
  const go = useAction(() => api("/v1/attendance-interventions", { json: { learner_id: learnerId, ...f } }), done);
  return (
    <section className="panel focus" aria-label="New intervention">
      <h3>Start an intervention</h3>
      <div className="row wrap">
        <Field label="Kind">
          {(id) => (
            <select id={id} value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>
              {["letter", "meeting", "attendance_plan", "home_visit", "referral", "other"].map((k) => (
                <option key={k} value={k}>
                  {words(k)}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label="Review on">{(id) => <input id={id} type="date" value={f.review_on} onChange={(e) => setF({ ...f, review_on: e.target.value })} />}</Field>
      </div>
      <Field label="The plan" hint="What will happen, who does it, by when.">
        {(id) => <textarea id={id} rows={3} value={f.plan} onChange={(e) => setF({ ...f, plan: e.target.value })} />}
      </Field>
      <ErrorNote error={go.error} />
      <Button kind="primary" busy={go.busy} onClick={() => void go.run()}>
        Start it
      </Button>
    </section>
  );
}

function InterventionCard({ i, office, done }: { i: Intervention; office: boolean; done: () => void }) {
  const [outcome, setOutcome] = useState("");
  const [next, setNext] = useState("");
  const go = useAction((close: boolean) => api(`/v1/attendance-interventions/${i.id}/review`, { json: { outcome, close, next_review_on: next || null } }), done);
  return (
    <section className="panel">
      <h3>{i.name}</h3>
      <p className="small">
        {words(i.kind)} · from {date(i.opened_on)} at {i.rate_at_start ?? "—"}% ·{" "}
        <span className={i.review_due ? "overdue" : ""}>review {date(i.review_on)}</span>
      </p>
      <p className="small">{i.plan}</p>
      {i.outcome && <p className="small muted">Last review: {i.outcome} ({i.rate_at_review}%)</p>}
      {office && (
        <div className="stack">
          <Field label="Outcome">{(id) => <input id={id} value={outcome} onChange={(e) => setOutcome(e.target.value)} />}</Field>
          <div className="row wrap">
            <Field label="Next review">{(id) => <input id={id} type="date" value={next} onChange={(e) => setNext(e.target.value)} />}</Field>
            <Button busy={go.busy} disabled={outcome.trim().length < 5 || !next} onClick={() => void go.run(false)}>
              Review and continue
            </Button>
            <Button busy={go.busy} disabled={outcome.trim().length < 5} onClick={() => void go.run(true)}>
              Review and close
            </Button>
          </div>
          <ErrorNote error={go.error} />
        </div>
      )}
    </section>
  );
}

// --------------------------------------------------------------------------- analytics

/** One bar per item, as a percentage. */
export function RateBars({ rows, label }: { rows: { name: string; rate: number | null }[]; label: string }) {
  return (
    <ul className="hbars" aria-label={label}>
      {rows.map((r) => (
        <li key={r.name} title={`${r.name}: ${pct(r.rate)}`}>
          <span className="hbar-label">{r.name}</span>
          <span className="hbar-track">
            <span className={`hbar ${r.rate !== null && r.rate < 0.9 ? "hbar-warn" : ""}`} style={{ width: `${(r.rate ?? 0) * 100}%` }} />
          </span>
          <span className="hbar-value">{pct(r.rate)}</span>
        </li>
      ))}
    </ul>
  );
}

/** The share of each kind of mark as a pie. */
export function MarksPie({ counts }: { counts: Record<string, number> }) {
  const parts: [string, number, string][] = [
    ["Present", counts.present ?? 0, "pie-present"],
    ["Late", counts.late ?? 0, "pie-late"],
    ["Authorised absence", counts.excused ?? 0, "pie-excused"],
    ["Unauthorised absence", counts.absent ?? 0, "pie-absent"],
  ];
  const total = parts.reduce((a, [, n]) => a + n, 0);
  if (!total) return <p className="muted small">No marks yet.</p>;
  let angle = -Math.PI / 2;
  const R = 60;
  return (
    <figure className="pie">
      <svg viewBox="-70 -70 140 140" role="img" aria-label={parts.map(([k, n]) => `${k} ${n}`).join(", ")}>
        {parts.map(([k, n, cls]) => {
          if (!n) return null;
          const a0 = angle;
          const a1 = angle + (2 * Math.PI * n) / total;
          angle = a1;
          if (n === total) return <circle key={k} r={R} className={cls} />;
          const large = a1 - a0 > Math.PI ? 1 : 0;
          return <path key={k} className={cls} d={`M0 0 L${R * Math.cos(a0)} ${R * Math.sin(a0)} A${R} ${R} 0 ${large} 1 ${R * Math.cos(a1)} ${R * Math.sin(a1)} Z`} />;
        })}
      </svg>
      <figcaption className="small">
        {parts.map(([k, n, cls]) => (
          <span key={k}>
            <span className={`key ${cls}`} /> {k} {n}
          </span>
        ))}
      </figcaption>
    </figure>
  );
}

function AnalyticsView({ institutionId }: { institutionId: string }) {
  const today = localToday();
  const [start, setStart] = useState(new Date(Date.now() - 90 * 86400_000).toISOString().slice(0, 10));
  const [end, setEnd] = useState(today);
  const a = useLoad(() => api<Analytics>(`/v1/institutions/${institutionId}/attendance-analytics`, { query: { start, end } }), [institutionId, start, end]);
  const csv = useAction(async () => {
    const f = await download(`/v1/institutions/${institutionId}/attendance-analytics`, { start, end, format: "csv" });
    saveBlob(f.blob, f.name);
  });
  return (
    <div className="stack" aria-label="Attendance analytics">
      <div className="filters">
        <Field label="From">{(id) => <input id={id} type="date" value={start} onChange={(e) => setStart(e.target.value)} />}</Field>
        <Field label="To">{(id) => <input id={id} type="date" value={end} onChange={(e) => setEnd(e.target.value)} />}</Field>
        <Button busy={csv.busy} onClick={() => void csv.run()}>
          Download by class (CSV)
        </Button>
        <Button onClick={() => window.print()}>Print</Button>
      </div>
      <ErrorNote error={a.error ?? csv.error} />
      {a.loading && <Loading />}
      {a.data && (
        <>
          <DemoBadge demo={a.data.demo} />
          <div className="stats">
            <div className="stat">
              <b>{pct(a.data.rate)}</b>
              <span>Attendance</span>
            </div>
            <div className="stat">
              <b>{a.data.registers}</b>
              <span>Registers taken</span>
            </div>
            <div className={a.data.persistent_absentees ? "stat stat-warn" : "stat"}>
              <b>{a.data.persistent_absentees}</b>
              <span>Persistent absentees</span>
            </div>
            <div className={a.data.unexplained_open ? "stat stat-warn" : "stat"}>
              <b>{a.data.unexplained_open}</b>
              <span>Absences being chased</span>
            </div>
            <div className="stat">
              <b>{a.data.late_marks}</b>
              <span>Late arrivals{a.data.average_minutes_late !== null ? ` (avg ${a.data.average_minutes_late} min)` : ""}</span>
            </div>
          </div>
          <div className="two">
            <section className="panel">
              <h2>All marks</h2>
              <MarksPie counts={a.data.counts} />
            </section>
            <section className="panel">
              <h2>By day of the week</h2>
              <RateBars label="Attendance by weekday" rows={a.data.by_weekday.map((d) => ({ name: d.day, rate: d.rate }))} />
            </section>
          </div>
          <div className="two">
            <section className="panel">
              <h2>By class</h2>
              <RateBars label="Attendance by class" rows={a.data.by_class.map((c) => ({ name: c.class_name, rate: c.rate }))} />
            </section>
            <section className="panel">
              <h2>Week by week</h2>
              <RateBars label="Attendance by week" rows={a.data.by_week.map((w) => ({ name: date(w.week_of), rate: w.rate }))} />
            </section>
          </div>
          <section className="panel">
            <h2>By code</h2>
            <ul className="plain small">
              {a.data.by_code.map((c) => (
                <li key={c.code}>
                  <strong className="mono">{c.code}</strong> {c.label}: {c.marks}
                </li>
              ))}
            </ul>
          </section>
        </>
      )}
    </div>
  );
}

// --------------------------------------------------------------------------- off-site

function OffsiteView({ institutionId }: { institutionId: string }) {
  const s = useSession();
  const sess = useAcademicSession();
  const classes = useClasses(institutionId, sess.session?.id);
  const list = useLoad(() => api<Items<Offsite>>(`/v1/institutions/${institutionId}/offsite-registers`), [institutionId]);
  const [cls, setCls] = useState("");
  const members = useLoad(
    () => (cls ? api<Items<{ learner_id: string; first_name: string; family_name: string }>>(`/v1/classes/${cls}/learners`) : Promise.resolve(null)),
    [cls],
  );
  const [f, setF] = useState({ kind: "trip", title: "", on: localToday(), location: "" });
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const add = useAction(() => api(`/v1/institutions/${institutionId}/offsite-registers`, { json: { ...f, learner_ids: [...chosen] } }), () => {
    setChosen(new Set());
    list.reload();
  });
  return (
    <div className="stack">
      {s.can("attendance:mark") && (
        <details className="panel">
          <summary>
            <h2 className="inline">Plan a trip or fixture</h2>
          </summary>
          <div className="row wrap">
            <Field label="Kind">
              {(id) => (
                <select id={id} value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>
                  <option value="trip">Trip</option>
                  <option value="sport">Sports fixture</option>
                  <option value="event">Event</option>
                  <option value="other">Other</option>
                </select>
              )}
            </Field>
            <Field label="Title">{(id) => <input id={id} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} />}</Field>
            <Field label="Date">{(id) => <input id={id} type="date" value={f.on} onChange={(e) => setF({ ...f, on: e.target.value })} />}</Field>
            <Field label="Where">{(id) => <input id={id} value={f.location} onChange={(e) => setF({ ...f, location: e.target.value })} />}</Field>
            <Field label="From class">
              {(id) => (
                <select id={id} value={cls} onChange={(e) => setCls(e.target.value)}>
                  <option value="">Choose…</option>
                  {(classes.data?.items ?? []).map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </select>
              )}
            </Field>
          </div>
          <ul className="plain checks">
            {(members.data?.items ?? []).map((m) => (
              <li key={m.learner_id}>
                <label className="check">
                  <input
                    type="checkbox"
                    checked={chosen.has(m.learner_id)}
                    onChange={(e) => {
                      const n = new Set(chosen);
                      if (e.target.checked) n.add(m.learner_id);
                      else n.delete(m.learner_id);
                      setChosen(n);
                    }}
                  />{" "}
                  {m.family_name}, {m.first_name}
                </label>
              </li>
            ))}
          </ul>
          <ErrorNote error={add.error} />
          <Button busy={add.busy} disabled={!chosen.size || f.title.trim().length < 3} onClick={() => void add.run()}>
            Plan it ({chosen.size} going)
          </Button>
        </details>
      )}
      {list.data && list.data.items.length === 0 && <Empty title="No trips or fixtures" />}
      <div className="panels">
        {(list.data?.items ?? []).map((o) => (
          <OffsiteCard key={o.id} o={o} done={list.reload} />
        ))}
      </div>
    </div>
  );
}

function OffsiteCard({ o, done }: { o: Offsite; done: () => void }) {
  const [present, setPresent] = useState<Set<string>>(new Set(o.learners.filter((l) => l.status !== "absent").map((l) => l.learner_id)));
  const take = useAction(() => api(`/v1/offsite-registers/${o.id}/take`, { json: { present: [...present] } }), done);
  return (
    <section className="panel" aria-label={o.title}>
      <h3>{o.title}</h3>
      <p className="small">
        {words(o.kind)} · {date(o.on_date)} · {o.location} · {o.taken ? "register taken" : "register not taken"}
      </p>
      <ul className="plain small">
        {o.learners.map((l) => (
          <li key={l.learner_id}>
            <label className="check">
              <input
                type="checkbox"
                checked={present.has(l.learner_id)}
                onChange={(e) => {
                  const n = new Set(present);
                  if (e.target.checked) n.add(l.learner_id);
                  else n.delete(l.learner_id);
                  setPresent(n);
                }}
              />{" "}
              {l.name} <DemoBadge demo={l.demo} /> <span className="muted">({l.status})</span>
            </label>
          </li>
        ))}
      </ul>
      <ErrorNote error={take.error} />
      <Button busy={take.busy} onClick={() => void take.run()}>
        Save the register
      </Button>
    </section>
  );
}

// --------------------------------------------------------------------------- settings

function Settings({ institutionId }: { institutionId: string }) {
  const s = useSession();
  const office = s.can("attendance:amend");
  const plan = useLoad(() => api<{ default: boolean; periods: Period[] }>(`/v1/institutions/${institutionId}/school-day`), [institutionId]);
  const codes = useLoad(() => api<Items<Code>>(`/v1/institutions/${institutionId}/attendance-codes`), [institutionId]);
  const pol = useLoad(() => api<{ threshold: number; min_sessions: number }>(`/v1/institutions/${institutionId}/attendance-policy`), [institutionId]);
  const [rows, setRows] = useState<Period[] | null>(null);
  const cur = rows ?? plan.data?.periods ?? [];
  const savePlan = useAction(() => api(`/v1/institutions/${institutionId}/school-day`, { method: "PUT", json: { periods: cur.map((p) => ({ ...p, register_closes_at: p.kind === "session" ? p.register_closes_at : null })) } }), () => {
    setRows(null);
    plan.reload();
  });
  const [c, setC] = useState({ code: "", label: "", meaning: "authorised" });
  const addCode = useAction(() => api(`/v1/institutions/${institutionId}/attendance-codes`, { method: "PUT", json: c }), () => {
    setC({ code: "", label: "", meaning: "authorised" });
    codes.reload();
  });
  const [p, setP] = useState<{ threshold: string; min: string } | null>(null);
  const savePol = useAction(() => api(`/v1/institutions/${institutionId}/attendance-policy`, { method: "PUT", json: { threshold: Number(p?.threshold), min_sessions: Number(p?.min) } }), () => {
    setP(null);
    pol.reload();
  });
  const set = (i: number, k: keyof Period, v: string) => setRows(cur.map((r, j) => (j === i ? { ...r, [k]: v } : r)));
  return (
    <div className="stack">
      <section className="panel" aria-label="School day">
        <h2>The school day {plan.data?.default && <span className="badge">Default</span>}</h2>
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Kind</th>
                <th>Code</th>
                <th>Name</th>
                <th>Starts</th>
                <th>Ends</th>
                <th>Register closes</th>
              </tr>
            </thead>
            <tbody>
              {cur.map((r, i) => (
                <tr key={`${r.code}-${i}`}>
                  <td>{words(r.kind)}</td>
                  <td className="mono">{r.code}</td>
                  <td>{office ? <input aria-label={`${r.code} name`} value={r.label} onChange={(e) => set(i, "label", e.target.value)} /> : r.label}</td>
                  <td>{office ? <input aria-label={`${r.code} starts`} type="time" value={hm(r.starts_at)} onChange={(e) => set(i, "starts_at", e.target.value)} /> : hm(r.starts_at)}</td>
                  <td>{office ? <input aria-label={`${r.code} ends`} type="time" value={hm(r.ends_at)} onChange={(e) => set(i, "ends_at", e.target.value)} /> : hm(r.ends_at)}</td>
                  <td>
                    {r.kind === "session" ? (
                      office ? (
                        <input aria-label={`${r.code} register closes`} type="time" value={hm(r.register_closes_at)} onChange={(e) => set(i, "register_closes_at", e.target.value)} />
                      ) : (
                        hm(r.register_closes_at)
                      )
                    ) : (
                      ""
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <ErrorNote error={savePlan.error} />
        {office && (
          <Button busy={savePlan.busy} disabled={!rows} onClick={() => void savePlan.run()}>
            Save the school day
          </Button>
        )}
      </section>
      <section className="panel" aria-label="Attendance codes">
        <h2>Attendance codes</h2>
        <ul className="plain small">
          {(codes.data?.items ?? []).map((x) => (
            <li key={x.code} className={x.active ? "" : "muted"}>
              <strong className="mono">{x.code}</strong> {x.label} · {words(x.meaning)} (counted as {x.status})
            </li>
          ))}
        </ul>
        {office && (
          <div className="row wrap">
            <Field label="Code">{(id) => <input id={id} value={c.code} maxLength={2} onChange={(e) => setC({ ...c, code: e.target.value })} />}</Field>
            <Field label="Meaning">{(id) => <input id={id} value={c.label} onChange={(e) => setC({ ...c, label: e.target.value })} />}</Field>
            <Field label="Counts as">
              {(id) => (
                <select id={id} value={c.meaning} onChange={(e) => setC({ ...c, meaning: e.target.value })}>
                  {["present", "off_site", "late", "authorised", "unauthorised"].map((m) => (
                    <option key={m} value={m}>
                      {words(m)}
                    </option>
                  ))}
                </select>
              )}
            </Field>
            <Button busy={addCode.busy} disabled={!c.code || !c.label} onClick={() => void addCode.run()}>
              Save the code
            </Button>
          </div>
        )}
        <ErrorNote error={addCode.error} />
      </section>
      <section className="panel" aria-label="Persistent absence threshold">
        <h2>Persistent absence</h2>
        {pol.data && (
          <p className="small">
            Below {pol.data.threshold}% over at least {pol.data.min_sessions} registers.
          </p>
        )}
        {office && (
          <div className="row wrap">
            <Field label="Threshold (%)">{(id) => <input id={id} type="number" min={50} max={100} value={p?.threshold ?? String(pol.data?.threshold ?? 90)} onChange={(e) => setP({ threshold: e.target.value, min: p?.min ?? String(pol.data?.min_sessions ?? 10) })} />}</Field>
            <Field label="At least (registers)">{(id) => <input id={id} type="number" min={1} max={400} value={p?.min ?? String(pol.data?.min_sessions ?? 10)} onChange={(e) => setP({ threshold: p?.threshold ?? String(pol.data?.threshold ?? 90), min: e.target.value })} />}</Field>
            <Button busy={savePol.busy} disabled={!p} onClick={() => void savePol.run()}>
              Save
            </Button>
          </div>
        )}
        <ErrorNote error={savePol.error} />
      </section>
    </div>
  );
}

// --------------------------------------------------------------------------- the return

function Return() {
  const [start, setStart] = useState(new Date(Date.now() - 90 * 86400_000).toISOString().slice(0, 10));
  const [end, setEnd] = useState(localToday());
  const r = useLoad(() => api<Items<ReturnLine>>("/v1/attendance-return", { query: { start, end } }), [start, end]);
  const csv = useAction(async () => {
    const f = await download("/v1/attendance-return", { start, end, format: "csv" });
    saveBlob(f.blob, f.name);
  });
  const tot = (r.data?.items ?? []).reduce((a, x) => ({ possible: a.possible + x.possible, attended: a.attended + x.attended, pa: a.pa + x.persistent_absentees }), { possible: 0, attended: 0, pa: 0 });
  return (
    <div className="stack" aria-label="Attendance return">
      <div className="filters">
        <Field label="From">{(id) => <input id={id} type="date" value={start} onChange={(e) => setStart(e.target.value)} />}</Field>
        <Field label="To">{(id) => <input id={id} type="date" value={end} onChange={(e) => setEnd(e.target.value)} />}</Field>
        <Button busy={csv.busy} onClick={() => void csv.run()}>
          Download the return (CSV)
        </Button>
      </div>
      <ErrorNote error={r.error ?? csv.error} />
      {r.data && (
        <>
          <p className="small">
            {r.data.items.length} schools · attendance {pct(tot.possible ? tot.attended / tot.possible : null)} · {tot.pa} persistent absentees
          </p>
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>School</th>
                  <th>LGA</th>
                  <th className="num">Registers</th>
                  <th className="num">Possible</th>
                  <th className="num">Attended</th>
                  <th className="num">Authorised</th>
                  <th className="num">Unauthorised</th>
                  <th className="num">Rate</th>
                  <th className="num">Persistent</th>
                </tr>
              </thead>
              <tbody>
                {r.data.items.map((x) => (
                  <tr key={x.institution_id}>
                    <td>{x.institution}</td>
                    <td>{x.lga ?? "—"}</td>
                    <td className="num">{x.registers}</td>
                    <td className="num">{x.possible}</td>
                    <td className="num">{x.attended}</td>
                    <td className="num">{x.authorised}</td>
                    <td className="num">{x.unauthorised}</td>
                    <td className="num">{pct(x.rate)}</td>
                    <td className="num">{x.persistent_absentees}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}

// --------------------------------------------------------------------------- family view

interface Overview {
  registers: number;
  rate: number | null;
  counts: Record<string, number>;
  by_week: { week_of: string; rate: number | null }[];
  recent: { on_date: string; session: string; status: string; reason: string | null; minutes_late: number | null }[];
  late_minutes: number;
  early_leaves: number;
}

/** A learner's attendance for the family and the learner (ADR-064): rate, pie, weeks, latest. */
export function AttendanceOverview({ learnerId }: { learnerId: string }) {
  const o = useLoad(() => api<Overview>(`/v1/learners/${learnerId}/attendance-overview`), [learnerId]);
  if (!o.data) return o.loading ? <Loading /> : <ErrorNote error={o.error} />;
  const x = o.data;
  return (
    <section className="panel stack" aria-label="Attendance overview">
      <h2>Attendance, last 90 days</h2>
      <div className="stats">
        <div className={x.rate !== null && x.rate < 0.9 ? "stat stat-warn" : "stat"}>
          <b>{pct(x.rate)}</b>
          <span>of {x.registers} registers</span>
        </div>
        <div className="stat">
          <b>{x.counts.late ?? 0}</b>
          <span>late ({x.late_minutes} min)</span>
        </div>
        <div className="stat">
          <b>{x.early_leaves}</b>
          <span>left early</span>
        </div>
      </div>
      <div className="two">
        <MarksPie counts={x.counts} />
        <RateBars label="Attendance by week" rows={x.by_week.slice(-8).map((w) => ({ name: date(w.week_of), rate: w.rate }))} />
      </div>
      {x.recent.length > 0 && (
        <ul className="plain small">
          {x.recent.map((r, i) => (
            <li key={i}>
              {date(r.on_date)} ({r.session.toUpperCase()}): {words(r.status)}
              {r.minutes_late ? `, ${r.minutes_late} min` : ""}
              {r.reason ? ` · ${r.reason}` : ""}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
