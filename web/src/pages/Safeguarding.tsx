/**
 * Safeguarding (CEDA §8.5, ADR-041). Any member of staff reports a concern about a child in two
 * taps and keeps only a receipt. The school's designated safeguarding leads triage concerns into
 * cases, keep the chronology, refer, decide what is disclosed, close with a retention date, and
 * hand a case over when the child changes school. Anyone else who may know of a case (the head,
 * the State) sees only that it exists, and opens it by break-glass: a reason, four hours, the
 * DSLs told and a review within a day.
 */
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { ApiError, api } from "../api";
import { useLoad, useSession } from "../session";
import { Button, Dl, Empty, ErrorNote, Field, Loading, PageHead, Status, UserPicker, useAction } from "../components/ui";
import { date, dateTime } from "../format";
import { localToday } from "./Attendance";
import type { ClassRef, EnrolmentRef, Items } from "../types";

// --------------------------------------------------------------------------- types

export type Category = "physical" | "emotional" | "sexual" | "neglect" | "online" | "bullying" | "self_harm" | "exploitation" | "other";
type Risk = "low" | "medium" | "high" | "critical";

interface Receipt {
  id: string;
  raised_at: string;
  institution_name: string;
}

interface Concern {
  id: string;
  institution_id: string;
  learner_id: string;
  learner_name: string;
  reporter_name: string;
  raised_at: string;
  category: Category;
  immediate_danger: boolean;
  text: string;
  status: "new" | "linked" | "no_further_action";
  case_reference: string | null;
  triage_reason: string | null;
}

export interface CaseRow {
  id: string;
  reference: string;
  institution_id: string;
  institution_name: string;
  status: "open" | "referred" | "monitoring" | "closed";
  opened_at: string;
  closed_at: string | null;
  learner_id: string | null;
  learner_name: string | null;
  risk: Risk | null;
  access: "team" | "break_glass" | "exists";
}

interface Entry {
  id: string;
  kind: string;
  occurred_at: string;
  text: string;
  recorded_by_name: string | null;
  recorded_at: string;
  corrects_id: string | null;
  intact: boolean;
}

interface Handover {
  id: string;
  case_id: string;
  case_reference: string;
  learner_name: string;
  from_institution_name: string;
  to_institution_name: string;
  sent_at: string;
  status: "sent" | "accepted" | "withdrawn";
  accepted_at: string | null;
}

interface CaseView {
  case: CaseRow;
  date_of_birth: string | null;
  closure_reason: string | null;
  legal_hold: boolean;
  legal_hold_reason: string | null;
  retain_until: string | null;
  can_manage: boolean;
  team: { user_id: string; name: string; role: "lead" | "deputy"; added_at: string }[];
  entries: Entry[];
  referrals: { id: string; agency: string; agency_name: string; sent_on: string; their_reference: string | null; outcome: string | null; outcome_on: string | null }[];
  disclosures: { id: string; recipient_kind: string; recipient: string; decision: "release" | "withhold"; what: string; reason: string; decided_by_name: string | null; decided_at: string }[];
  handovers: Handover[];
  access_log: { user_name: string | null; action: "view" | "break_glass"; at: string }[] | null;
  break_glass: { id: string; user_name: string | null; reason: string; opened_at: string; expires_at: string; reviewed_at: string | null; review_note: string | null; overdue: boolean }[] | null;
  transferred_to: string | null;
}

interface ClassMember {
  learner_id: string;
  surname: string;
  first_name: string;
}

// --------------------------------------------------------------------------- words

export const CATEGORY: Record<Category, string> = {
  physical: "Physical harm",
  emotional: "Emotional harm",
  sexual: "Sexual harm",
  neglect: "Neglect",
  online: "Online harm",
  bullying: "Bullying",
  self_harm: "Self-harm",
  exploitation: "Exploitation or trafficking",
  other: "Something else",
};
export const RISK: Record<Risk, string> = { low: "Low", medium: "Medium", high: "High", critical: "Critical" };
const AGENCY: Record<string, string> = {
  police: "Police",
  social_welfare: "Social welfare",
  health: "Health",
  naptip: "NAPTIP",
  court: "Court",
  ngo: "NGO",
  other: "Other",
};
const ENTRY_KIND: Record<string, string> = {
  note: "Note",
  action: "Action",
  meeting: "Meeting",
  contact: "Contact",
  decision: "Decision",
  concern: "Concern",
  referral: "Referral",
  disclosure: "Disclosure",
  handover: "Handover",
  status: "Status",
};

/** What the person looking at a case row may do with it, in words. */
export function accessNote(row: Pick<CaseRow, "access">): string {
  if (row.access === "team") return "On the team";
  if (row.access === "break_glass") return "Break-glass access (4 hours)";
  return "A case exists; open it only by break-glass";
}

/** A risk shown as a tone the status chips understand. */
export function riskTone(risk: Risk | null): string {
  return risk === "critical" || risk === "high" ? "bad" : risk === "medium" ? "warn" : "muted";
}

// --------------------------------------------------------------------------- report a concern

export function ReportConcernPage() {
  const s = useSession();
  const teacher = s.cell("learner:view") === "C";
  const canSearch = s.can("learner:view") && !teacher;
  const [pupil, setPupil] = useState<{ id: string; name: string; class_id: string | null } | null>(null);
  const [f, setF] = useState({ category: "" as Category | "", what: "", immediate_danger: false });
  const [done, setDone] = useState<Receipt | null>(null);
  const act = useAction(
    () =>
      api<Receipt>("/v1/safeguarding/concerns", {
        json: { learner_id: pupil?.id, category: f.category, what: f.what, immediate_danger: f.immediate_danger, class_id: pupil?.class_id ?? null },
      }),
    (r) => setDone(r),
  );
  if (done)
    return (
      <div className="page">
        <PageHead eyebrow="Safeguarding" title="Concern passed on" />
        <section className="panel stack" role="status">
          <p>
            Your concern was passed to the safeguarding leads at <strong>{done.institution_name}</strong> at {dateTime(done.raised_at)}. They have been told and will
            decide what happens next. You will not see it again; that is how it should be.
          </p>
          <p className="small muted">Receipt {done.id.slice(-8).toUpperCase()}</p>
          {f.immediate_danger && <p className="note-error">If the child is in danger now, also find a safeguarding lead in person, or call the police.</p>}
          <div className="row">
            <Button
              kind="secondary"
              onClick={() => {
                setDone(null);
                setPupil(null);
                setF({ category: "", what: "", immediate_danger: false });
              }}
            >
              Report another concern
            </Button>
          </div>
        </section>
      </div>
    );
  return (
    <div className="page">
      <PageHead eyebrow="Safeguarding" title="Report a concern" />
      <p className="muted">
        Say what you saw or were told, in the child's words where you can. Do not investigate or promise to keep a secret. Only the school's safeguarding leads read
        this.
      </p>
      <form
        className="panel stack"
        onSubmit={(e) => {
          e.preventDefault();
          void act.run();
        }}
      >
        {pupil ? (
          <div className="picked">
            <span>
              About <strong>{pupil.name}</strong>
            </span>
            <button type="button" className="link" onClick={() => setPupil(null)}>
              Change
            </button>
          </div>
        ) : teacher ? (
          <ClassPupilPicker onPick={setPupil} />
        ) : canSearch ? (
          <SearchPupilPicker onPick={setPupil} />
        ) : (
          <p className="note-error">You cannot look learners up here. Tell a safeguarding lead in person today.</p>
        )}
        <Field label="What kind of concern">
          {(id) => (
            <select id={id} value={f.category} onChange={(e) => setF({ ...f, category: e.target.value as Category })} required>
              <option value="">Choose…</option>
              {Object.entries(CATEGORY).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label="What you saw or were told" hint="At least 10 characters. Facts, not opinions.">
          {(id) => <textarea id={id} rows={5} value={f.what} onChange={(e) => setF({ ...f, what: e.target.value })} minLength={10} maxLength={4000} required />}
        </Field>
        <label className="check">
          <input type="checkbox" checked={f.immediate_danger} onChange={(e) => setF({ ...f, immediate_danger: e.target.checked })} /> The child may be in immediate
          danger
        </label>
        <ErrorNote error={act.error} />
        <div className="row">
          <Button busy={act.busy} disabled={!pupil || !f.category}>
            Pass this on
          </Button>
        </div>
      </form>
    </div>
  );
}

export function ClassPupilPicker({ onPick }: { onPick: (p: { id: string; name: string; class_id: string | null }) => void }) {
  const mine = useLoad(() => api<Items<ClassRef>>("/v1/my/classes"), []);
  const [classId, setClassId] = useState("");
  const list = useLoad(() => (classId ? api<Items<ClassMember>>(`/v1/classes/${classId}/learners`) : Promise.resolve(null)), [classId]);
  return (
    <div className="grid-2">
      <Field label="Class">
        {(id) => (
          <select id={id} value={classId} onChange={(e) => setClassId(e.target.value)}>
            <option value="">Choose…</option>
            {mine.data?.items.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
        )}
      </Field>
      <Field label="Child">
        {(id) => (
          <select
            id={id}
            value=""
            disabled={!list.data}
            onChange={(e) => {
              const x = list.data?.items.find((l) => l.learner_id === e.target.value);
              if (x) onPick({ id: x.learner_id, name: `${x.first_name} ${x.surname}`, class_id: classId });
            }}
          >
            <option value="">Choose…</option>
            {list.data?.items.map((l) => (
              <option key={l.learner_id} value={l.learner_id}>
                {l.surname}, {l.first_name}
              </option>
            ))}
          </select>
        )}
      </Field>
    </div>
  );
}

export function SearchPupilPicker({ onPick }: { onPick: (p: { id: string; name: string; class_id: string | null }) => void }) {
  const s = useSession();
  const [q, setQ] = useState("");
  const asked = q.trim();
  const hits = useLoad(
    () => (asked.length >= 2 ? api<Items<EnrolmentRef>>("/v1/learners", { query: { q: asked, institution_id: s.institution?.id } }) : Promise.resolve(null)),
    [asked, s.institution?.id],
  );
  return (
    <Field label="Child" hint="Type at least two letters of the name or the learner number.">
      {(id) => (
        <div className="picker">
          <input id={id} value={q} onChange={(e) => setQ(e.target.value)} autoComplete="off" />
          {hits.data && hits.data.items.length > 0 && (
            <ul className="picker-list" role="listbox">
              {hits.data.items.map((h) => (
                <li key={h.id}>
                  <button type="button" role="option" aria-selected="false" onClick={() => onPick({ id: h.learner_id, name: h.learner_name, class_id: h.class_id })}>
                    {h.learner_name} <span className="muted">{h.class_name ?? h.year_name}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </Field>
  );
}

// --------------------------------------------------------------------------- the DSL's page

export function SafeguardingPage() {
  const s = useSession();
  const scope = s.me?.active_scope_id;
  const manage = s.can("safeguarding_case:manage");
  const [all, setAll] = useState(false);
  const concerns = useLoad(() => (manage ? api<Items<Concern>>("/v1/safeguarding/concerns") : Promise.resolve(null)), [scope, manage]);
  const handovers = useLoad(() => (manage ? api<Items<Handover>>("/v1/safeguarding/handovers") : Promise.resolve(null)), [scope, manage]);
  const cases = useLoad(() => api<Items<CaseRow>>("/v1/safeguarding/cases", { query: { status: all ? "all" : "open" } }), [scope, all]);
  const reload = () => {
    concerns.reload();
    handovers.reload();
    cases.reload();
  };
  return (
    <div className="page">
      <PageHead eyebrow="Safeguarding" title={manage ? "Safeguarding" : "Safeguarding cases"}>
        {s.can("safeguarding_concern:record") && (
          <Link className="btn btn-secondary" to="/report-concern">
            Report a concern
          </Link>
        )}
      </PageHead>
      {manage && (
        <section className="panel stack">
          <h2>Concerns to triage</h2>
          {concerns.loading && !concerns.data && <Loading />}
          <ErrorNote error={concerns.error} />
          {concerns.data && concerns.data.items.length === 0 && <Empty title="No concerns waiting" />}
          {concerns.data?.items.map((c) => (
            <Triage key={c.id} concern={c} openCases={(cases.data?.items ?? []).filter((x) => x.learner_id === c.learner_id && x.status !== "closed")} done={reload} />
          ))}
        </section>
      )}
      {manage && handovers.data && handovers.data.items.length > 0 && (
        <section className="panel stack">
          <h2>Handovers from other schools</h2>
          <ul className="list">
            {handovers.data.items.map((h) => (
              <Incoming key={h.id} h={h} />
            ))}
          </ul>
        </section>
      )}
      <section className="panel stack">
        <div className="row">
          <h2>Cases</h2>
          <label className="check small">
            <input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} /> Include closed cases
          </label>
        </div>
        {cases.loading && !cases.data && <Loading />}
        <ErrorNote error={cases.error} />
        {cases.data && cases.data.items.length === 0 && <Empty title="No cases" />}
        {cases.data && cases.data.items.length > 0 && (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Case</th>
                  <th>Child</th>
                  <th>School</th>
                  <th>Opened</th>
                  <th>Status</th>
                  <th>Risk</th>
                  <th>Your access</th>
                </tr>
              </thead>
              <tbody>
                {cases.data.items.map((r) => (
                  <tr key={r.id}>
                    <td>
                      <Link to={`/safeguarding/cases/${r.id}`}>{r.reference}</Link>
                    </td>
                    <td>{r.learner_name ?? <span className="muted">Not shown</span>}</td>
                    <td>{r.institution_name}</td>
                    <td>{date(r.opened_at)}</td>
                    <td>
                      <Status value={r.status} />
                    </td>
                    <td>{r.risk ? <span className={`status tone-${riskTone(r.risk)}`}>{RISK[r.risk]}</span> : "—"}</td>
                    <td className="small">{accessNote(r)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}

function Triage({ concern: c, openCases, done }: { concern: Concern; openCases: CaseRow[]; done: () => void }) {
  const [decision, setDecision] = useState<"" | "open" | "add" | "no_further_action">("");
  const [risk, setRisk] = useState<Risk>("medium");
  const [caseId, setCaseId] = useState("");
  const [reason, setReason] = useState("");
  const act = useAction(
    () =>
      api(`/v1/safeguarding/concerns/${c.id}/triage`, {
        json: { decision, risk: decision === "open" ? risk : null, case_id: decision === "add" ? caseId || openCases[0]?.id : null, reason: reason || null },
      }),
    done,
  );
  return (
    <article className={`card stack ${c.immediate_danger ? "card-alert" : ""}`} aria-label={`Concern about ${c.learner_name}`}>
      <div className="row">
        <strong>{c.learner_name}</strong>
        <span className="muted small">
          {CATEGORY[c.category]} · raised by {c.reporter_name} · {dateTime(c.raised_at)}
        </span>
        {c.immediate_danger && <span className="status tone-bad">Immediate danger</span>}
      </div>
      <p className="pre">{c.text}</p>
      <form
        className="row wrap"
        onSubmit={(e) => {
          e.preventDefault();
          void act.run();
        }}
      >
        <Field label="Decision">
          {(id) => (
            <select id={id} value={decision} onChange={(e) => setDecision(e.target.value as typeof decision)} required>
              <option value="">Choose…</option>
              <option value="open">Open a case</option>
              {openCases.length > 0 && <option value="add">Add to the child's open case</option>}
              <option value="no_further_action">No further action</option>
            </select>
          )}
        </Field>
        {decision === "open" && (
          <Field label="Risk">
            {(id) => (
              <select id={id} value={risk} onChange={(e) => setRisk(e.target.value as Risk)}>
                {Object.entries(RISK).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
            )}
          </Field>
        )}
        {decision === "add" && openCases.length > 1 && (
          <Field label="Case">
            {(id) => (
              <select id={id} value={caseId} onChange={(e) => setCaseId(e.target.value)}>
                {openCases.map((x) => (
                  <option key={x.id} value={x.id}>
                    {x.reference}
                  </option>
                ))}
              </select>
            )}
          </Field>
        )}
        {decision && (
          <Field label={decision === "no_further_action" ? "Reason" : "Note (optional)"}>
            {(id) => <input id={id} value={reason} onChange={(e) => setReason(e.target.value)} required={decision === "no_further_action"} minLength={decision === "no_further_action" ? 5 : 0} maxLength={500} />}
          </Field>
        )}
        <Button busy={act.busy} disabled={!decision}>
          Record decision
        </Button>
      </form>
      <ErrorNote error={act.error} />
    </article>
  );
}

function Incoming({ h }: { h: Handover }) {
  const nav = useNavigate();
  const act = useAction(
    () => api<CaseView>(`/v1/safeguarding/handovers/${h.id}/accept`, { json: {} }),
    (v) => nav(`/safeguarding/cases/${v.case.id}`),
  );
  return (
    <li>
      Case {h.case_reference} for <strong>{h.learner_name}</strong>, from {h.from_institution_name}, sent {dateTime(h.sent_at)}{" "}
      <Button kind="secondary" busy={act.busy} onClick={() => void act.run()}>
        Accept the handover
      </Button>
      <ErrorNote error={act.error} />
    </li>
  );
}

// --------------------------------------------------------------------------- a case

export function SafeguardingCasePage() {
  const { id = "" } = useParams();
  const v = useLoad(() => api<CaseView>(`/v1/safeguarding/cases/${id}`), [id]);
  const [glassed, setGlassed] = useState<CaseView | null>(null);
  const view = glassed ?? v.data;
  const refused = v.error instanceof ApiError && v.error.status === 403;
  if (v.loading && !view) return <Loading />;
  if (!view && refused) return <BreakGlass caseId={id} error={v.error} opened={setGlassed} />;
  if (!view)
    return (
      <div className="page">
        <ErrorNote error={v.error} />
      </div>
    );
  const done = (x: CaseView) => {
    setGlassed(null);
    v.reload();
    return x;
  };
  return <Case v={view} done={done} />;
}

function BreakGlass({ caseId, error, opened }: { caseId: string; error: unknown; opened: (v: CaseView) => void }) {
  const [reason, setReason] = useState("");
  const act = useAction(() => api<CaseView>(`/v1/safeguarding/cases/${caseId}/break-glass`, { json: { reason } }), opened);
  return (
    <div className="page">
      <PageHead eyebrow="Safeguarding" title="This case is closed to you" />
      <ErrorNote error={error} />
      <form
        className="panel stack"
        onSubmit={(e) => {
          e.preventDefault();
          void act.run();
        }}
      >
        <h2>Break-glass</h2>
        <p className="small muted">
          Open the case only if you must act on it now. You get four hours. The school's safeguarding leads are told at once and will review your reason within a day.
        </p>
        <Field label="Why you must open it now" hint="At least 20 characters.">
          {(id) => <textarea id={id} rows={3} value={reason} onChange={(e) => setReason(e.target.value)} minLength={20} maxLength={500} required />}
        </Field>
        <ErrorNote error={act.error} />
        <div className="row">
          <Button kind="danger" busy={act.busy}>
            Open the case
          </Button>
          <Link to="/safeguarding">Back</Link>
        </div>
      </form>
    </div>
  );
}

function Case({ v, done }: { v: CaseView; done: (x: CaseView) => CaseView }) {
  const c = v.case;
  const open = c.status !== "closed";
  const team = c.access === "team";
  return (
    <div className="page">
      <PageHead eyebrow={`Safeguarding · ${c.institution_name}`} title={`Case ${c.reference}`}>
        <Link to="/safeguarding">All cases</Link>
      </PageHead>
      {c.access === "break_glass" && <p className="note-error">You opened this case by break-glass. Your access is logged and ends four hours after you opened it.</p>}
      <section className="panel">
        <Dl
          rows={[
            ["Child", c.learner_name ?? "—"],
            ["Date of birth", date(v.date_of_birth)],
            ["Status", <Status key="s" value={c.status} />],
            ["Risk", c.risk ? RISK[c.risk] : "—"],
            ["Opened", dateTime(c.opened_at)],
            ...(c.closed_at ? ([["Closed", `${dateTime(c.closed_at)}: ${v.closure_reason ?? ""}`]] as [string, string][]) : []),
            ...(v.retain_until ? ([["Keep until", v.legal_hold ? `${date(v.retain_until)} (legal hold: ${v.legal_hold_reason})` : date(v.retain_until)]] as [string, string][]) : []),
            ["Team", v.team.map((m) => `${m.name} (${m.role})`).join(", ") || "—"],
          ]}
        />
      </section>
      {v.transferred_to && v.can_manage && <SendHandover v={v} done={done} />}
      <Chronology v={v} canWrite={team && open} done={done} />
      {v.can_manage && open && <Decide v={v} done={done} />}
      <Referrals v={v} done={done} />
      <Disclosures v={v} done={done} />
      {v.handovers.length > 0 && (
        <section className="panel stack">
          <h2>Handovers</h2>
          <ul className="list">
            {v.handovers.map((h) => (
              <li key={h.id}>
                To {h.to_institution_name}, sent {dateTime(h.sent_at)} · <Status value={h.status} />
                {h.status === "sent" && v.can_manage && <Withdraw id={h.id} done={done} />}
              </li>
            ))}
          </ul>
        </section>
      )}
      {v.can_manage && <Team v={v} done={done} />}
      {v.can_manage && <Close v={v} done={done} />}
      {v.break_glass && v.break_glass.length > 0 && <Reviews v={v} done={done} />}
      {v.access_log && (
        <section className="panel stack">
          <h2>Who opened this case</h2>
          <ul className="list small">
            {v.access_log.map((a, i) => (
              <li key={i}>
                {dateTime(a.at)} · {a.user_name ?? "Someone"} · {a.action === "break_glass" ? "break-glass" : "viewed"}
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

function Chronology({ v, canWrite, done }: { v: CaseView; canWrite: boolean; done: (x: CaseView) => CaseView }) {
  const [f, setF] = useState({ kind: "note", text: "", occurred_at: "", corrects_id: "" });
  const act = useAction(
    () =>
      api<CaseView>(`/v1/safeguarding/cases/${v.case.id}/entries`, {
        json: { kind: f.kind, text: f.text, occurred_at: f.occurred_at ? new Date(f.occurred_at).toISOString() : null, corrects_id: f.corrects_id || null },
      }),
    (x) => {
      setF({ kind: "note", text: "", occurred_at: "", corrects_id: "" });
      done(x);
    },
  );
  return (
    <section className="panel stack">
      <h2>Chronology</h2>
      {v.entries.length === 0 && <Empty title="Nothing recorded yet" />}
      <ol className="timeline">
        {v.entries.map((e) => (
          <li key={e.id} id={`entry-${e.id}`}>
            <div className="small muted">
              {dateTime(e.occurred_at)} · {ENTRY_KIND[e.kind] ?? e.kind} · {e.recorded_by_name ?? "System"}
              {e.corrects_id && " · corrects an earlier entry"}
            </div>
            <p className="pre">{e.text}</p>
            {!e.intact && (
              <p className="note-error" role="alert">
                This entry does not match what was written. Tell the data protection officer.
              </p>
            )}
          </li>
        ))}
      </ol>
      {canWrite && (
        <form
          className="stack"
          onSubmit={(e) => {
            e.preventDefault();
            void act.run();
          }}
        >
          <h3>Add to the chronology</h3>
          <div className="grid-2">
            <Field label="Kind">
              {(id) => (
                <select id={id} value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>
                  {["note", "action", "meeting", "contact", "decision"].map((k) => (
                    <option key={k} value={k}>
                      {ENTRY_KIND[k]}
                    </option>
                  ))}
                </select>
              )}
            </Field>
            <Field label="When it happened" hint="Leave empty for now.">
              {(id) => <input id={id} type="datetime-local" value={f.occurred_at} onChange={(e) => setF({ ...f, occurred_at: e.target.value })} />}
            </Field>
          </div>
          <Field label="What happened">
            {(id) => <textarea id={id} rows={3} value={f.text} onChange={(e) => setF({ ...f, text: e.target.value })} maxLength={4000} required />}
          </Field>
          <Field label="Corrects an earlier entry" hint="Entries are never changed; a correction stands beside the one it corrects.">
            {(id) => (
              <select id={id} value={f.corrects_id} onChange={(e) => setF({ ...f, corrects_id: e.target.value })}>
                <option value="">No</option>
                {v.entries.map((e) => (
                  <option key={e.id} value={e.id}>
                    {dateTime(e.occurred_at)} · {e.text.slice(0, 60)}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <ErrorNote error={act.error} />
          <div className="row">
            <Button busy={act.busy}>Add entry</Button>
          </div>
        </form>
      )}
    </section>
  );
}

function Decide({ v, done }: { v: CaseView; done: (x: CaseView) => CaseView }) {
  const c = v.case;
  const [f, setF] = useState({ status: c.status, risk: c.risk ?? "medium", note: "" });
  const act = useAction(
    () =>
      api<CaseView>(`/v1/safeguarding/cases/${c.id}/update`, {
        json: { status: f.status !== c.status ? f.status : null, risk: f.risk !== c.risk ? f.risk : null, note: f.note },
      }),
    (x) => {
      setF({ ...f, note: "" });
      done(x);
    },
  );
  return (
    <form
      className="panel stack"
      onSubmit={(e) => {
        e.preventDefault();
        void act.run();
      }}
    >
      <h2>Status and risk</h2>
      <div className="grid-3">
        <Field label="Status">
          {(id) => (
            <select id={id} value={f.status} onChange={(e) => setF({ ...f, status: e.target.value as CaseRow["status"] })}>
              <option value="open">Open</option>
              <option value="referred">Referred</option>
              <option value="monitoring">Monitoring</option>
            </select>
          )}
        </Field>
        <Field label="Risk">
          {(id) => (
            <select id={id} value={f.risk} onChange={(e) => setF({ ...f, risk: e.target.value as Risk })}>
              {Object.entries(RISK).map(([k, x]) => (
                <option key={k} value={k}>
                  {x}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label="Why">
          {(id) => <input id={id} value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} minLength={5} maxLength={500} required />}
        </Field>
      </div>
      <ErrorNote error={act.error} />
      <div className="row">
        <Button kind="secondary" busy={act.busy} disabled={f.status === c.status && f.risk === c.risk}>
          Save the change
        </Button>
      </div>
    </form>
  );
}

function Referrals({ v, done }: { v: CaseView; done: (x: CaseView) => CaseView }) {
  const [f, setF] = useState({ agency: "social_welfare", agency_name: "", sent_on: localToday(), their_reference: "" });
  const [outcome, setOutcome] = useState<{ id: string; outcome: string; outcome_on: string } | null>(null);
  const add = useAction(
    () => api<CaseView>(`/v1/safeguarding/cases/${v.case.id}/referrals`, { json: { ...f, their_reference: f.their_reference || null } }),
    (x) => {
      setF({ ...f, agency_name: "", their_reference: "" });
      done(x);
    },
  );
  const answer = useAction(
    () => api<CaseView>(`/v1/safeguarding/referrals/${outcome?.id}/outcome`, { json: { outcome: outcome?.outcome, outcome_on: outcome?.outcome_on } }),
    (x) => {
      setOutcome(null);
      done(x);
    },
  );
  const manage = v.can_manage && v.case.status !== "closed";
  if (!v.referrals.length && !manage) return null;
  return (
    <section className="panel stack">
      <h2>Referrals</h2>
      {v.referrals.length > 0 && (
        <ul className="list">
          {v.referrals.map((r) => (
            <li key={r.id}>
              {date(r.sent_on)} · {r.agency_name} ({AGENCY[r.agency] ?? r.agency}){r.their_reference ? ` · their reference ${r.their_reference}` : ""}
              {r.outcome ? (
                <div className="small">
                  Outcome {date(r.outcome_on)}: {r.outcome}
                </div>
              ) : v.can_manage ? (
                <button type="button" className="link" onClick={() => setOutcome({ id: r.id, outcome: "", outcome_on: localToday() })}>
                  Record the outcome
                </button>
              ) : (
                <div className="small muted">Waiting for an outcome</div>
              )}
            </li>
          ))}
        </ul>
      )}
      {outcome && (
        <form
          className="row wrap"
          onSubmit={(e) => {
            e.preventDefault();
            void answer.run();
          }}
        >
          <Field label="Outcome">{(id) => <input id={id} value={outcome.outcome} onChange={(e) => setOutcome({ ...outcome, outcome: e.target.value })} minLength={2} required />}</Field>
          <Field label="On">{(id) => <input id={id} type="date" value={outcome.outcome_on} onChange={(e) => setOutcome({ ...outcome, outcome_on: e.target.value })} required />}</Field>
          <Button busy={answer.busy}>Save outcome</Button>
          <ErrorNote error={answer.error} />
        </form>
      )}
      {manage && (
        <form
          className="stack"
          onSubmit={(e) => {
            e.preventDefault();
            void add.run();
          }}
        >
          <h3>Record a referral</h3>
          <div className="grid-2">
            <Field label="Agency">
              {(id) => (
                <select id={id} value={f.agency} onChange={(e) => setF({ ...f, agency: e.target.value })}>
                  {Object.entries(AGENCY).map(([k, x]) => (
                    <option key={k} value={k}>
                      {x}
                    </option>
                  ))}
                </select>
              )}
            </Field>
            <Field label="Office or person">{(id) => <input id={id} value={f.agency_name} onChange={(e) => setF({ ...f, agency_name: e.target.value })} minLength={2} required />}</Field>
            <Field label="Sent on">{(id) => <input id={id} type="date" value={f.sent_on} max={localToday()} onChange={(e) => setF({ ...f, sent_on: e.target.value })} required />}</Field>
            <Field label="Their reference (optional)">{(id) => <input id={id} value={f.their_reference} onChange={(e) => setF({ ...f, their_reference: e.target.value })} maxLength={64} />}</Field>
          </div>
          <ErrorNote error={add.error} />
          <div className="row">
            <Button kind="secondary" busy={add.busy}>
              Record referral
            </Button>
          </div>
        </form>
      )}
    </section>
  );
}

function Disclosures({ v, done }: { v: CaseView; done: (x: CaseView) => CaseView }) {
  const [f, setF] = useState({ recipient_kind: "parent", recipient: "", decision: "withhold", what: "", reason: "" });
  const act = useAction(
    () => api<CaseView>(`/v1/safeguarding/cases/${v.case.id}/disclosures`, { json: f }),
    (x) => {
      setF({ ...f, recipient: "", what: "", reason: "" });
      done(x);
    },
  );
  if (!v.disclosures.length && !v.can_manage) return null;
  return (
    <section className="panel stack">
      <h2>Disclosure decisions</h2>
      <p className="small muted">Parents and others see nothing of a case unless a safeguarding lead records a decision to release it here.</p>
      {v.disclosures.length > 0 && (
        <ul className="list">
          {v.disclosures.map((d) => (
            <li key={d.id}>
              <Status value={d.decision === "release" ? "released" : "withheld"} /> {d.what} to {d.recipient} · {d.reason}{" "}
              <span className="small muted">
                {d.decided_by_name}, {dateTime(d.decided_at)}
              </span>
            </li>
          ))}
        </ul>
      )}
      {v.can_manage && (
        <form
          className="stack"
          onSubmit={(e) => {
            e.preventDefault();
            void act.run();
          }}
        >
          <div className="grid-3">
            <Field label="Asked by">
              {(id) => (
                <select id={id} value={f.recipient_kind} onChange={(e) => setF({ ...f, recipient_kind: e.target.value })}>
                  <option value="parent">A parent</option>
                  <option value="agency">An agency</option>
                  <option value="court">A court</option>
                  <option value="other">Someone else</option>
                </select>
              )}
            </Field>
            <Field label="Who">{(id) => <input id={id} value={f.recipient} onChange={(e) => setF({ ...f, recipient: e.target.value })} minLength={2} required />}</Field>
            <Field label="Decision">
              {(id) => (
                <select id={id} value={f.decision} onChange={(e) => setF({ ...f, decision: e.target.value })}>
                  <option value="withhold">Withhold</option>
                  <option value="release">Release</option>
                </select>
              )}
            </Field>
          </div>
          <Field label="What was asked for or released">{(id) => <input id={id} value={f.what} onChange={(e) => setF({ ...f, what: e.target.value })} minLength={2} required />}</Field>
          <Field label="Reason">{(id) => <input id={id} value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} minLength={5} required />}</Field>
          <ErrorNote error={act.error} />
          <div className="row">
            <Button kind="secondary" busy={act.busy}>
              Record decision
            </Button>
          </div>
        </form>
      )}
    </section>
  );
}

function Team({ v, done }: { v: CaseView; done: (x: CaseView) => CaseView }) {
  const [who, setWho] = useState<{ id: string; display_name: string; login: string } | null>(null);
  const add = useAction(
    () => api<CaseView>(`/v1/safeguarding/cases/${v.case.id}/members`, { json: { user_id: who?.id } }),
    (x) => {
      setWho(null);
      done(x);
    },
  );
  const remove = useAction((user: string) => api<CaseView>(`/v1/safeguarding/cases/${v.case.id}/members/${user}`, { method: "DELETE" }), done);
  return (
    <section className="panel stack">
      <h2>Team</h2>
      <ul className="list">
        {v.team.map((m) => (
          <li key={m.user_id}>
            {m.name} · {m.role === "lead" ? "Lead" : "Deputy"}
            {m.role === "deputy" && (
              <button type="button" className="link" onClick={() => void remove.run(m.user_id)}>
                Take off the team
              </button>
            )}
          </li>
        ))}
      </ul>
      {v.case.status !== "closed" && (
        <form
          className="row wrap"
          onSubmit={(e) => {
            e.preventDefault();
            void add.run();
          }}
        >
          <Field label="Add a deputy" hint="Someone who may view safeguarding cases at this school.">
            {(id) => <UserPicker id={id} value={who} onChange={setWho} />}
          </Field>
          <Button kind="secondary" busy={add.busy} disabled={!who}>
            Add
          </Button>
        </form>
      )}
      <ErrorNote error={add.error ?? remove.error} />
    </section>
  );
}

function SendHandover({ v, done }: { v: CaseView; done: (x: CaseView) => CaseView }) {
  const act = useAction(() => api<CaseView>(`/v1/safeguarding/cases/${v.case.id}/handover`, { json: {} }), done);
  return (
    <section className="panel stack" role="status">
      <p>
        <strong>{v.case.learner_name}</strong> has transferred to <strong>{v.transferred_to}</strong>. Send the case to their safeguarding leads; once they accept it,
        this school's team no longer sees it.
      </p>
      <ErrorNote error={act.error} />
      <div className="row">
        <Button busy={act.busy} onClick={() => void act.run()}>
          Send the handover
        </Button>
      </div>
    </section>
  );
}

function Withdraw({ id, done }: { id: string; done: (x: CaseView) => CaseView }) {
  const act = useAction(() => api<CaseView>(`/v1/safeguarding/handovers/${id}/withdraw`, { json: {} }), done);
  return (
    <>
      {" "}
      <button type="button" className="link" onClick={() => void act.run()} disabled={act.busy}>
        Withdraw
      </button>
      <ErrorNote error={act.error} />
    </>
  );
}

function Close({ v, done }: { v: CaseView; done: (x: CaseView) => CaseView }) {
  const [reason, setReason] = useState("");
  const [hold, setHold] = useState("");
  const close = useAction(() => api<CaseView>(`/v1/safeguarding/cases/${v.case.id}/close`, { json: { reason } }), done);
  const legal = useAction(
    () => api<CaseView>(`/v1/safeguarding/cases/${v.case.id}/legal-hold`, { json: { hold: !v.legal_hold, reason: hold } }),
    (x) => {
      setHold("");
      done(x);
    },
  );
  return (
    <section className="panel stack">
      <h2>{v.case.status === "closed" ? "Retention" : "Close the case"}</h2>
      {v.case.status !== "closed" && (
        <form
          className="row wrap"
          onSubmit={(e) => {
            e.preventDefault();
            void close.run();
          }}
        >
          <Field label="Why the case can close" hint="The record is then kept until the child's 25th birthday.">
            {(id) => <input id={id} value={reason} onChange={(e) => setReason(e.target.value)} minLength={10} maxLength={500} required />}
          </Field>
          <Button kind="danger" busy={close.busy}>
            Close the case
          </Button>
          <ErrorNote error={close.error} />
        </form>
      )}
      <form
        className="row wrap"
        onSubmit={(e) => {
          e.preventDefault();
          void legal.run();
        }}
      >
        <Field label={v.legal_hold ? "Why the legal hold can be lifted" : "Place a legal hold (stops disposal)"}>
          {(id) => <input id={id} value={hold} onChange={(e) => setHold(e.target.value)} minLength={5} maxLength={500} required />}
        </Field>
        <Button kind="secondary" busy={legal.busy}>
          {v.legal_hold ? "Lift the legal hold" : "Place a legal hold"}
        </Button>
        <ErrorNote error={legal.error} />
      </form>
    </section>
  );
}

function Reviews({ v, done }: { v: CaseView; done: (x: CaseView) => CaseView }) {
  const [notes, setNotes] = useState<Record<string, string>>({});
  const act = useAction((id: string) => api<CaseView>(`/v1/safeguarding/break-glass/${id}/review`, { json: { note: notes[id] ?? "" } }), done);
  return (
    <section className="panel stack">
      <h2>Break-glass openings</h2>
      <ul className="list">
        {(v.break_glass ?? []).map((g) => (
          <li key={g.id} className="stack">
            <div>
              {g.user_name ?? "Someone"} · {dateTime(g.opened_at)} · “{g.reason}”{" "}
              {g.reviewed_at ? (
                <span className="small muted">
                  Reviewed {dateTime(g.reviewed_at)}: {g.review_note}
                </span>
              ) : (
                <span className={`small ${g.overdue ? "tone-bad" : "muted"}`}>{g.overdue ? "Review overdue" : "To review within 24 hours"}</span>
              )}
            </div>
            {!g.reviewed_at && (
              <form
                className="row wrap"
                onSubmit={(e) => {
                  e.preventDefault();
                  void act.run(g.id);
                }}
              >
                <Field label="Your review">
                  {(id) => <input id={id} value={notes[g.id] ?? ""} onChange={(e) => setNotes({ ...notes, [g.id]: e.target.value })} minLength={5} maxLength={500} required />}
                </Field>
                <Button kind="secondary" busy={act.busy}>
                  Record review
                </Button>
              </form>
            )}
          </li>
        ))}
      </ul>
      <ErrorNote error={act.error} />
    </section>
  );
}
