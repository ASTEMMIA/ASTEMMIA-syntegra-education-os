import { useState } from "react";
import { api, download, saveBlob } from "../api";
import { useAcademicSession, useYears } from "../academic";
import { useLoad, useSession } from "../session";
import { Button, DemoBadge, Dl, Empty, ErrorNote, Field, Loading, Status, useAction } from "../components/ui";
import type { Application, Items } from "../types";
import { date, dateTime, words } from "../format";

/* The admissions pipeline around the application (ADR-062): the dashboard, enquiries, events
 * and visits, the waiting list, settings (sources, places, criteria, templates), and an
 * application's interviews, criteria and letters. */

export interface Enquiry {
  id: string;
  reference: string;
  year_code: string;
  year_name: string;
  channel: string;
  source_id: string | null;
  source_name: string | null;
  status: string;
  child_name: string;
  child_date_of_birth: string | null;
  child_sex: string | null;
  guardian_name: string;
  guardian_phone: string;
  guardian_email: string | null;
  notes: string | null;
  follow_up_on: string | null;
  follow_up_due: boolean;
  prospectus_requested: boolean;
  prospectus_sent_on: string | null;
  prospectus_method: string | null;
  application_id: string | null;
  closed_reason: string | null;
  created_at: string;
  demo: boolean;
  history: { at: string; status: string; note: string | null }[];
  visits?: Visit[];
  letters?: Letter[];
}
interface Source {
  id: string;
  name: string;
  kind: string;
  cost_minor: number;
  active: boolean;
  demo: boolean;
}
interface EventRow {
  id: string;
  kind: string;
  title: string;
  starts_at: string;
  ends_at: string;
  location: string;
  capacity: number;
  booked: number;
  attended: number;
  status: string;
  notes: string | null;
  demo: boolean;
}
interface Visit {
  id: string;
  enquiry_id: string;
  enquiry_reference: string;
  family: string;
  child_name: string;
  event_title: string | null;
  kind: string;
  scheduled_at: string;
  party_size: number;
  status: string;
  outcome: string | null;
  demo: boolean;
}
interface Interview {
  id: string;
  application_reference: string;
  applicant_name: string;
  kind: string;
  scheduled_at: string;
  location: string;
  status: string;
  score: string | null;
  outcome: string | null;
}
interface Criterion {
  id: string;
  code: string;
  label: string;
  points: number;
  active: boolean;
}
interface Template {
  id: string;
  kind: string;
  name: string;
  subject: string;
  body: string;
  active: boolean;
}
interface Letter {
  id: string;
  template_name: string;
  channel: string;
  to_address: string | null;
  subject: string;
  body: string;
  sent_at: string;
  queued: boolean;
}
interface WaitingLine {
  rank: number;
  application_id: string;
  reference: string;
  applicant_name: string;
  year_code: string;
  points: string;
  criteria: string[];
  assessment_score: string | null;
  applied_on: string;
}
interface PlanningLine {
  year_code: string;
  year_name: string;
  places: number | null;
  applications: number;
  waitlisted: number;
  offered: number;
  accepted: number;
  enrolled: number;
  free: number | null;
}
interface SourceLine {
  source_id: string | null;
  name: string;
  enquiries: number;
  visited: number;
  applied: number;
  enrolled: number;
  conversion: number | null;
  cost_minor: number;
  cost_per_enrolment_minor: number | null;
}
interface Funnel {
  counts: Record<string, number>;
  ratios: Record<string, number | null>;
  conversion: number | null;
}
interface Dashboard {
  period_start: string;
  period_end: string;
  funnel: Funnel;
  open_enquiries: number;
  follow_ups_due: number;
  prospectus_to_send: number;
  undecided_applications: number;
  overdue_decisions: number;
  waitlisted: number;
  offers_awaiting_reply: number;
  offers_expiring_soon: number;
  trend: { month: string; enquiries: number; applications: number; enrolments: number }[];
  sources: SourceLine[];
  upcoming_events: EventRow[];
  interviews_next_7_days: number;
  planning: PlanningLine[];
  places_free_with_waiting_list: string[];
  demo: boolean;
}

const CHANNELS = ["phone", "walk_in", "email", "website", "event", "referral", "other"];
const SOURCE_KINDS = ["advert", "referral", "website", "social", "event", "agent", "press", "other"];
const EVENT_KINDS = ["open_day", "tour", "taster_day", "information_evening", "meeting"];
const TEMPLATE_KINDS = ["acknowledgement", "prospectus", "invitation", "interview", "offer", "waitlist", "regret", "custom"];
const RELATIONSHIPS = ["mother", "father", "guardian", "grandparent", "sibling", "aunt_uncle", "foster_carer", "sponsor", "other"];
const STAGES: [string, string][] = [
  ["enquiries", "Enquiries"],
  ["visited", "Visited"],
  ["applied", "Applied"],
  ["offered", "Offered"],
  ["accepted", "Accepted"],
  ["enrolled", "Enrolled"],
];

export function naira(minor: number | null | undefined): string {
  if (minor === null || minor === undefined) return "—";
  return `₦${(minor / 100).toLocaleString("en-NG", { maximumFractionDigits: 0 })}`;
}
export function pct(r: number | null | undefined): string {
  return r === null || r === undefined ? "—" : `${Math.round(r * 1000) / 10}%`;
}
/** A datetime-local value (the browser's time) as an ISO instant. */
export function instant(local: string): string {
  return new Date(local).toISOString();
}

function Stat({ n, label, warn }: { n: number | string; label: string; warn?: boolean }) {
  return (
    <div className={warn ? "stat stat-warn" : "stat"}>
      <b>{n}</b>
      <span>{label}</span>
    </div>
  );
}

/** The conversion funnel: one bar per stage, sized against enquiries, with the step ratio. */
export function FunnelBars({ f }: { f: Funnel }) {
  const top = Math.max(1, f.counts.enquiries ?? 0);
  return (
    <ul className="hbars funnel" aria-label="Conversion funnel">
      {STAGES.map(([k, label]) => (
        <li key={k} title={`${label}: ${f.counts[k] ?? 0}`}>
          <span className="hbar-label">{label}</span>
          <span className="hbar-track">
            <span className="hbar" style={{ width: `${(100 * (f.counts[k] ?? 0)) / top}%` }} />
          </span>
          <span className="hbar-value">
            {f.counts[k] ?? 0}
            {k !== "enquiries" && <span className="muted small"> · {pct(f.ratios[k])}</span>}
          </span>
        </li>
      ))}
    </ul>
  );
}

/** Twelve months of enquiries, applications and enrolments as grouped columns. */
function Trend({ rows }: { rows: Dashboard["trend"] }) {
  const max = Math.max(1, ...rows.flatMap((r) => [r.enquiries, r.applications, r.enrolments]));
  const W = 600;
  const H = 160;
  const bw = W / rows.length;
  const series: [keyof Dashboard["trend"][number], string][] = [
    ["enquiries", "trend-a"],
    ["applications", "trend-b"],
    ["enrolments", "trend-c"],
  ];
  return (
    <figure className="trend">
      <svg viewBox={`0 0 ${W} ${H + 22}`} role="img" aria-label="Enquiries, applications and enrolments by month">
        {rows.map((r, i) =>
          series.map(([k, cls], j) => {
            const v = r[k] as number;
            const h = (H * v) / max;
            return <rect key={`${r.month}-${k}`} className={cls} x={i * bw + 4 + j * ((bw - 8) / 3)} y={H - h} width={(bw - 8) / 3 - 1} height={h} />;
          }),
        )}
        {rows.map((r, i) => (
          <text key={r.month} x={i * bw + bw / 2} y={H + 16} textAnchor="middle" className="trend-label">
            {r.month.slice(5)}
          </text>
        ))}
      </svg>
      <figcaption className="small">
        <span className="key trend-a" /> Enquiries <span className="key trend-b" /> Applications <span className="key trend-c" /> Enrolments
      </figcaption>
    </figure>
  );
}

export function AdmissionsDashboard({ institutionId }: { institutionId: string }) {
  const sess = useAcademicSession();
  const d = useLoad(() => api<Dashboard>(`/v1/institutions/${institutionId}/admission-dashboard`, { query: { session_id: sess.session?.id } }), [institutionId, sess.session?.id]);
  if (d.loading) return <Loading />;
  if (!d.data) return <ErrorNote error={d.error} />;
  const x = d.data;
  return (
    <div className="stack" aria-label="Admissions dashboard">
      <DemoBadge demo={x.demo} />
      <div className="stats">
        <Stat n={x.open_enquiries} label="Open enquiries" />
        <Stat n={x.follow_ups_due} label="Follow-ups due" warn={x.follow_ups_due > 0} />
        <Stat n={x.prospectus_to_send} label="Prospectuses to send" warn={x.prospectus_to_send > 0} />
        <Stat n={x.undecided_applications} label="Applications to decide" />
        <Stat n={x.overdue_decisions} label="Decisions overdue" warn={x.overdue_decisions > 0} />
        <Stat n={x.offers_awaiting_reply} label="Offers awaiting a reply" />
        <Stat n={x.offers_expiring_soon} label="Offers expiring in 3 days" warn={x.offers_expiring_soon > 0} />
        <Stat n={x.waitlisted} label="On the waiting list" />
        <Stat n={x.interviews_next_7_days} label="Interviews in 7 days" />
        <Stat n={pct(x.funnel.conversion)} label="Enquiry to enrolment" />
      </div>
      {x.places_free_with_waiting_list.length > 0 && (
        <p className="note-info" role="status">
          Places are free with families waiting in {x.places_free_with_waiting_list.join(", ")}. Offer from the waiting list.
        </p>
      )}
      <div className="two">
        <section className="panel">
          <h2>
            Conversion, {date(x.period_start)} to {date(x.period_end)}
          </h2>
          <FunnelBars f={x.funnel} />
        </section>
        <section className="panel">
          <h2>Last twelve months</h2>
          <Trend rows={x.trend} />
        </section>
      </div>
      <div className="two">
        <section className="panel">
          <h2>Where families came from</h2>
          {x.sources.length === 0 ? (
            <p className="muted small">No enquiries in the period.</p>
          ) : (
            <SourceTable rows={x.sources} />
          )}
        </section>
        <section className="panel">
          <h2>Coming up</h2>
          {x.upcoming_events.length === 0 ? (
            <p className="muted small">No events in the next 30 days.</p>
          ) : (
            <ul className="plain">
              {x.upcoming_events.map((e) => (
                <li key={e.id}>
                  <strong>{e.title}</strong> · {dateTime(e.starts_at)} · {e.location}
                  <div className="small muted">
                    {e.booked} of {e.capacity} booked
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
      {x.planning.length > 0 && (
        <section className="panel">
          <h2>Pupil planning, {sess.session?.name}</h2>
          <PlanningTable rows={x.planning} />
        </section>
      )}
    </div>
  );
}

function SourceTable({ rows }: { rows: SourceLine[] }) {
  return (
    <div className="table-wrap">
      <table className="table">
        <thead>
          <tr>
            <th>Source</th>
            <th className="num">Enquiries</th>
            <th className="num">Enrolled</th>
            <th className="num">Conversion</th>
            <th className="num">Cost per place</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.source_id ?? "none"}>
              <td>{r.name}</td>
              <td className="num">{r.enquiries}</td>
              <td className="num">{r.enrolled}</td>
              <td className="num">{pct(r.conversion)}</td>
              <td className="num">{naira(r.cost_per_enrolment_minor)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function PlanningTable({ rows }: { rows: PlanningLine[] }) {
  return (
    <div className="table-wrap">
      <table className="table">
        <thead>
          <tr>
            <th>Year</th>
            <th className="num">Places</th>
            <th className="num">Deciding</th>
            <th className="num">Waiting</th>
            <th className="num">Offered</th>
            <th className="num">Accepted</th>
            <th className="num">Enrolled</th>
            <th className="num">Free</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((p) => (
            <tr key={p.year_code}>
              <td>{p.year_name}</td>
              <td className="num">{p.places ?? "no limit"}</td>
              <td className="num">{p.applications}</td>
              <td className="num">{p.waitlisted}</td>
              <td className="num">{p.offered}</td>
              <td className="num">{p.accepted}</td>
              <td className="num">{p.enrolled}</td>
              <td className={p.free === 0 ? "num overdue" : "num"}>{p.free ?? "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// --------------------------------------------------------------------------- enquiries

export function Enquiries({ institutionId }: { institutionId: string }) {
  const s = useSession();
  const [show, setShow] = useState("open");
  const [q, setQ] = useState("");
  const list = useLoad(() => api<Items<Enquiry>>(`/v1/institutions/${institutionId}/enquiries`, { query: { status: show === "all" ? "" : show, q } }), [institutionId, show, q]);
  const [open, setOpen] = useState<string | null>(null);
  return (
    <div className="stack">
      {s.can("learner:register") && <NewEnquiry institutionId={institutionId} done={list.reload} />}
      <div className="filters">
        <Field label="Show">
          {(id) => (
            <select id={id} value={show} onChange={(e) => setShow(e.target.value)}>
              <option value="open">Open</option>
              <option value="applied">Applied</option>
              <option value="closed">Closed</option>
              <option value="all">All</option>
            </select>
          )}
        </Field>
        <Field label="Find">{(id) => <input id={id} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Name or ENQ reference" />}</Field>
      </div>
      <ErrorNote error={list.error} />
      {list.loading && <Loading />}
      {list.data && list.data.items.length === 0 && <Empty title="No enquiries here" />}
      {list.data && list.data.items.length > 0 && (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Reference</th>
                <th>Child</th>
                <th>For</th>
                <th>Source</th>
                <th>Status</th>
                <th>Follow up</th>
              </tr>
            </thead>
            <tbody>
              {list.data.items.map((e) => (
                <tr key={e.id} aria-current={e.id === open}>
                  <td className="mono nowrap">
                    <button className="link" onClick={() => setOpen(e.id === open ? null : e.id)}>
                      {e.reference}
                    </button>
                  </td>
                  <td>
                    {e.child_name} <DemoBadge demo={e.demo} />
                    <div className="muted small">
                      {e.guardian_name} · {words(e.channel)}
                    </div>
                  </td>
                  <td>{e.year_name}</td>
                  <td>{e.source_name ?? "—"}</td>
                  <td>
                    <Status value={e.status} />
                  </td>
                  <td className={e.follow_up_due ? "overdue nowrap" : "nowrap"}>{date(e.follow_up_on)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {open && <EnquiryPanel key={open} id={open} institutionId={institutionId} done={list.reload} />}
    </div>
  );
}

function NewEnquiry({ institutionId, done }: { institutionId: string; done: () => void }) {
  const s = useSession();
  const years = useYears();
  const srcs = useLoad(() => api<Items<Source>>(`/v1/institutions/${institutionId}/admission-sources`), [institutionId]);
  const levels = new Set(s.institution?.level_codes ?? []);
  const blank = { year_code: "", child_given_name: "", child_family_name: "", guardian_name: "", guardian_phone: "", guardian_email: "", channel: "phone", source_id: "", notes: "", prospectus_requested: false };
  const [f, setF] = useState(blank);
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) => setF({ ...f, [k]: e.target.value });
  const submit = useAction(
    () =>
      api<Enquiry>(`/v1/institutions/${institutionId}/enquiries`, {
        json: { ...f, source_id: f.source_id || null, guardian_email: f.guardian_email || null, notes: f.notes || null },
      }),
    () => {
      setF(blank);
      done();
    },
  );
  return (
    <details className="panel">
      <summary>
        <h2 className="inline">Record an enquiry</h2>
      </summary>
      <form
        className="form-grid"
        onSubmit={(e) => {
          e.preventDefault();
          void submit.run();
        }}
      >
        <Field label="Year wanted">
          {(id) => (
            <select id={id} value={f.year_code} onChange={set("year_code")} required>
              <option value="">Choose…</option>
              {(years.data?.items ?? []).filter((y) => levels.has(y.level)).map((y) => (
                <option key={y.code} value={y.code}>
                  {y.name}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label="Child's first name">{(id) => <input id={id} value={f.child_given_name} onChange={set("child_given_name")} required />}</Field>
        <Field label="Child's surname">{(id) => <input id={id} value={f.child_family_name} onChange={set("child_family_name")} required />}</Field>
        <Field label="Parent or guardian">{(id) => <input id={id} value={f.guardian_name} onChange={set("guardian_name")} required placeholder="First name and surname" />}</Field>
        <Field label="Their phone">{(id) => <input id={id} value={f.guardian_phone} onChange={set("guardian_phone")} required inputMode="tel" />}</Field>
        <Field label="Their email">{(id) => <input id={id} type="email" value={f.guardian_email} onChange={set("guardian_email")} />}</Field>
        <Field label="How they got in touch">
          {(id) => (
            <select id={id} value={f.channel} onChange={set("channel")}>
              {CHANNELS.map((c) => (
                <option key={c} value={c}>
                  {words(c)}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label="How they heard of us">
          {(id) => (
            <select id={id} value={f.source_id} onChange={set("source_id")}>
              <option value="">Not asked</option>
              {(srcs.data?.items ?? []).filter((x) => x.active).map((x) => (
                <option key={x.id} value={x.id}>
                  {x.name}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label="Notes">{(id) => <textarea id={id} rows={2} value={f.notes} onChange={set("notes")} />}</Field>
        <label className="check">
          <input type="checkbox" checked={f.prospectus_requested} onChange={(e) => setF({ ...f, prospectus_requested: e.target.checked })} /> Wants a prospectus
        </label>
        <div className="form-actions">
          <ErrorNote error={submit.error} />
          <Button busy={submit.busy} type="submit">
            Record the enquiry
          </Button>
        </div>
      </form>
    </details>
  );
}

function EnquiryPanel({ id, institutionId, done }: { id: string; institutionId: string; done: () => void }) {
  const s = useSession();
  const e = useLoad(() => api<Enquiry>(`/v1/enquiries/${id}`), [id]);
  const [note, setNote] = useState("");
  const [follow, setFollow] = useState("");
  const refresh = () => {
    e.reload();
    done();
  };
  const act = useAction((action: string) => api<Enquiry>(`/v1/enquiries/${id}/${action}`, { json: { note: note || null, follow_up_on: follow || null } }), () => {
    setNote("");
    setFollow("");
    refresh();
  });
  const prospectus = useAction((method: string) => api(`/v1/enquiries/${id}/prospectus`, { json: { method } }), refresh);
  if (!e.data) return e.loading ? <Loading /> : <ErrorNote error={e.error} />;
  const x = e.data;
  const reg = s.can("learner:register");
  const live = !["applied", "closed"].includes(x.status);
  return (
    <section className="panel focus" aria-label={`Enquiry ${x.reference}`}>
      <h2>
        {x.child_name} <span className="mono muted small">{x.reference}</span> <DemoBadge demo={x.demo} />
      </h2>
      <div className="two">
        <Dl
          rows={[
            ["Year", x.year_name],
            ["Family", `${x.guardian_name} · ${x.guardian_phone}${x.guardian_email ? ` · ${x.guardian_email}` : ""}`],
            ["Came by", `${words(x.channel)}${x.source_name ? `, heard through ${x.source_name}` : ""}`],
            ["Prospectus", x.prospectus_sent_on ? `sent ${date(x.prospectus_sent_on)} (${words(x.prospectus_method ?? "")})` : x.prospectus_requested ? "asked for, not sent" : "not asked for"],
            ["Follow up", date(x.follow_up_on)],
            ["Notes", x.notes ?? "—"],
            ...(x.closed_reason ? ([["Closed", x.closed_reason]] as [string, string][]) : []),
          ]}
        />
        <ol className="timeline">
          {x.history.map((h, i) => (
            <li key={i}>
              <strong>{words(h.status)}</strong> · {dateTime(h.at)}
              {h.note && <div className="small">{h.note}</div>}
            </li>
          ))}
        </ol>
      </div>
      {(x.visits ?? []).length > 0 && (
        <>
          <h3>Visits</h3>
          <VisitList rows={x.visits ?? []} done={refresh} />
        </>
      )}
      {(x.letters ?? []).length > 0 && (
        <>
          <h3>Letters</h3>
          <LetterList rows={x.letters ?? []} />
        </>
      )}
      {reg && live && (
        <div className="stack sec">
          <div className="row wrap">
            <Field label="Note" hint="Needed to close: why the family went elsewhere.">
              {(fid) => <input id={fid} value={note} onChange={(ev) => setNote(ev.target.value)} />}
            </Field>
            <Field label="Next follow-up">{(fid) => <input id={fid} type="date" value={follow} onChange={(ev) => setFollow(ev.target.value)} />}</Field>
          </div>
          <ErrorNote error={act.error ?? prospectus.error} />
          <div className="row wrap">
            <Button busy={act.busy} kind="primary" onClick={() => void act.run("contacted")}>
              Contacted
            </Button>
            <Button busy={act.busy} onClick={() => void act.run("note")}>
              Add the note
            </Button>
            {!x.prospectus_sent_on && (
              <>
                <Button busy={prospectus.busy} disabled={!x.guardian_email} onClick={() => void prospectus.run("email")}>
                  Prospectus emailed
                </Button>
                <Button busy={prospectus.busy} onClick={() => void prospectus.run("post")}>
                  Prospectus posted
                </Button>
              </>
            )}
            <Button busy={act.busy} kind="danger" onClick={() => void act.run("close")}>
              Close
            </Button>
          </div>
          <BookVisit enquiryId={x.id} institutionId={institutionId} done={refresh} />
          <SendLetter institutionId={institutionId} target={{ enquiry_id: x.id }} hasEmail={!!x.guardian_email} done={refresh} />
          <Convert e={x} done={refresh} />
        </div>
      )}
      {reg && x.status === "closed" && (
        <Button busy={act.busy} onClick={() => void act.run("reopen")}>
          Reopen
        </Button>
      )}
    </section>
  );
}

function VisitList({ rows, done }: { rows: Visit[]; done: () => void }) {
  const s = useSession();
  const mark = useAction((v: string, status: string) => api(`/v1/admission-visits/${v}/mark`, { json: { status } }), done);
  return (
    <ul className="plain">
      {rows.map((v) => (
        <li key={v.id}>
          <strong>{v.event_title ?? words(v.kind)}</strong> · {dateTime(v.scheduled_at)} · {v.party_size} {v.party_size === 1 ? "person" : "people"} · <Status value={v.status} />
          {v.outcome && <span className="small muted"> · {v.outcome}</span>}
          {s.can("learner:register") && v.status === "booked" && (
            <span className="row wrap inline-actions">
              <Button busy={mark.busy} onClick={() => void mark.run(v.id, "attended")}>
                Attended
              </Button>
              <Button busy={mark.busy} onClick={() => void mark.run(v.id, "no_show")}>
                Did not come
              </Button>
            </span>
          )}
        </li>
      ))}
      <ErrorNote error={mark.error} />
    </ul>
  );
}

function BookVisit({ enquiryId, institutionId, done }: { enquiryId: string; institutionId: string; done: () => void }) {
  const evs = useLoad(() => api<Items<EventRow>>(`/v1/institutions/${institutionId}/admission-events`), [institutionId]);
  const [kind, setKind] = useState("event");
  const [eventId, setEventId] = useState("");
  const [when, setWhen] = useState("");
  const [party, setParty] = useState("2");
  const go = useAction(
    () =>
      api("/v1/admission-visits", {
        json: { enquiry_id: enquiryId, kind, event_id: kind === "event" ? eventId : null, scheduled_at: kind === "event" || !when ? null : instant(when), party_size: Number(party) },
      }),
    done,
  );
  return (
    <details>
      <summary>Book a visit</summary>
      <div className="row wrap">
        <Field label="Visit">
          {(id) => (
            <select id={id} value={kind} onChange={(e) => setKind(e.target.value)}>
              <option value="event">An open day or event</option>
              <option value="tour">A private tour</option>
              <option value="meeting">A meeting</option>
            </select>
          )}
        </Field>
        {kind === "event" ? (
          <Field label="Event">
            {(id) => (
              <select id={id} value={eventId} onChange={(e) => setEventId(e.target.value)}>
                <option value="">Choose…</option>
                {(evs.data?.items ?? []).filter((e) => e.status === "scheduled").map((e) => (
                  <option key={e.id} value={e.id} disabled={e.booked >= e.capacity}>
                    {e.title}, {dateTime(e.starts_at)} ({e.capacity - e.booked} free)
                  </option>
                ))}
              </select>
            )}
          </Field>
        ) : (
          <Field label="When">{(id) => <input id={id} type="datetime-local" value={when} onChange={(e) => setWhen(e.target.value)} />}</Field>
        )}
        <Field label="People coming">{(id) => <input id={id} type="number" min={1} max={10} value={party} onChange={(e) => setParty(e.target.value)} />}</Field>
      </div>
      <ErrorNote error={go.error} />
      <Button busy={go.busy} onClick={() => void go.run()}>
        Book
      </Button>
    </details>
  );
}

function Convert({ e, done }: { e: Enquiry; done: () => void }) {
  const sess = useAcademicSession();
  const [f, setF] = useState({ date_of_birth: e.child_date_of_birth ?? "", sex: e.child_sex ?? "F", guardian_relationship: "mother", previous_school: "" });
  const go = useAction(
    () => api<Application>(`/v1/enquiries/${e.id}/application`, { json: { ...f, session_id: sess.session?.id, previous_school: f.previous_school || null } }),
    done,
  );
  return (
    <details>
      <summary>The family applies</summary>
      <div className="row wrap">
        <Field label="Date of birth">{(id) => <input id={id} type="date" value={f.date_of_birth} onChange={(ev) => setF({ ...f, date_of_birth: ev.target.value })} />}</Field>
        <Field label="Sex">
          {(id) => (
            <select id={id} value={f.sex} onChange={(ev) => setF({ ...f, sex: ev.target.value })}>
              <option value="F">Female</option>
              <option value="M">Male</option>
            </select>
          )}
        </Field>
        <Field label="Relationship">
          {(id) => (
            <select id={id} value={f.guardian_relationship} onChange={(ev) => setF({ ...f, guardian_relationship: ev.target.value })}>
              {RELATIONSHIPS.map((r) => (
                <option key={r} value={r}>
                  {words(r)}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label="Previous school">{(id) => <input id={id} value={f.previous_school} onChange={(ev) => setF({ ...f, previous_school: ev.target.value })} />}</Field>
      </div>
      <ErrorNote error={go.error} />
      <Button busy={go.busy} kind="primary" disabled={!f.date_of_birth || !sess.session} onClick={() => void go.run()}>
        Record the application ({sess.session?.name})
      </Button>
    </details>
  );
}

// --------------------------------------------------------------------------- letters

function LetterList({ rows }: { rows: Letter[] }) {
  return (
    <ul className="plain">
      {rows.map((l) => (
        <li key={l.id}>
          <details>
            <summary>
              {l.template_name} · {l.channel === "email" ? `emailed to ${l.to_address}` : "printed"} · {dateTime(l.sent_at)}
            </summary>
            <pre className="letter">
              {l.subject}
              {"\n\n"}
              {l.body}
            </pre>
          </details>
        </li>
      ))}
    </ul>
  );
}

function SendLetter({ institutionId, target, hasEmail, done }: { institutionId: string; target: { enquiry_id?: string; application_id?: string }; hasEmail: boolean; done: () => void }) {
  const ts = useLoad(() => api<Items<Template>>(`/v1/institutions/${institutionId}/admission-templates`), [institutionId]);
  const [tid, setTid] = useState("");
  const [sent, setSent] = useState<Letter | null>(null);
  const go = useAction((channel: string) => api<Letter>("/v1/admission-letters", { json: { template_id: tid, channel, ...target } }), (l) => {
    setSent(l);
    done();
  });
  const active = (ts.data?.items ?? []).filter((t) => t.active);
  if (active.length === 0) return null;
  return (
    <details>
      <summary>Send a letter</summary>
      <div className="row wrap">
        <Field label="Letter">
          {(id) => (
            <select id={id} value={tid} onChange={(e) => setTid(e.target.value)}>
              <option value="">Choose…</option>
              {active.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </select>
          )}
        </Field>
      </div>
      <ErrorNote error={go.error} />
      <div className="row wrap">
        <Button busy={go.busy} disabled={!tid || !hasEmail} onClick={() => void go.run("email")}>
          Email it
        </Button>
        <Button busy={go.busy} disabled={!tid} onClick={() => void go.run("print")}>
          Print it
        </Button>
      </div>
      {sent && sent.channel === "print" && (
        <div className="print-letter">
          <pre className="letter">{sent.body}</pre>
          <Button onClick={() => window.print()}>Print</Button>
        </div>
      )}
      {sent && sent.channel === "email" && <p className="good small">Emailed to {sent.to_address}.</p>}
    </details>
  );
}

// --------------------------------------------------------------------------- events

export function Events({ institutionId }: { institutionId: string }) {
  const s = useSession();
  const [past, setPast] = useState(false);
  const list = useLoad(() => api<Items<EventRow>>(`/v1/institutions/${institutionId}/admission-events`, { query: { past } }), [institutionId, past]);
  const [open, setOpen] = useState<string | null>(null);
  return (
    <div className="stack">
      {s.can("learner:register") && <NewEvent institutionId={institutionId} done={list.reload} />}
      <div className="filters">
        <label className="check">
          <input type="checkbox" checked={past} onChange={(e) => setPast(e.target.checked)} /> Past events
        </label>
      </div>
      <ErrorNote error={list.error} />
      {list.data && list.data.items.length === 0 && <Empty title="No events planned">Plan an open day, tour or taster day.</Empty>}
      <div className="panels">
        {list.data?.items.map((e) => (
          <section key={e.id} className="panel" aria-current={e.id === open}>
            <h2>
              {e.title} <DemoBadge demo={e.demo} />
            </h2>
            <p>
              {words(e.kind)} · {dateTime(e.starts_at)} · {e.location}
            </p>
            <div className="hbar-track" aria-label={`${e.booked} of ${e.capacity} booked`}>
              <span className="hbar" style={{ width: `${Math.min(100, (100 * e.booked) / e.capacity)}%` }} />
            </div>
            <p className="small">
              {e.booked} of {e.capacity} booked{e.attended ? ` · ${e.attended} came` : ""} · <Status value={e.status} />
            </p>
            <button className="link" onClick={() => setOpen(e.id === open ? null : e.id)}>
              {e.id === open ? "Hide the bookings" : "Bookings"}
            </button>
            {e.id === open && <EventBookings e={e} done={list.reload} />}
          </section>
        ))}
      </div>
    </div>
  );
}

function EventBookings({ e, done }: { e: EventRow; done: () => void }) {
  const s = useSession();
  const v = useLoad(() => api<Items<Visit>>(`/v1/admission-events/${e.id}/visits`), [e.id]);
  const [note, setNote] = useState("");
  const move = useAction((action: string) => api(`/v1/admission-events/${e.id}/${action}`, { json: { note: note || null } }), done);
  return (
    <div className="stack sec">
      {v.data && v.data.items.length === 0 && <p className="muted small">Nobody booked yet.</p>}
      {v.data && <VisitList rows={v.data.items} done={v.reload} />}
      {s.can("learner:register") && e.status === "scheduled" && (
        <div className="row wrap">
          <Field label="Note" hint="Needed to cancel.">
            {(id) => <input id={id} value={note} onChange={(ev) => setNote(ev.target.value)} />}
          </Field>
          <Button busy={move.busy} onClick={() => void move.run("held")}>
            Mark held
          </Button>
          <Button busy={move.busy} kind="danger" onClick={() => void move.run("cancel")}>
            Cancel the event
          </Button>
        </div>
      )}
      <ErrorNote error={move.error} />
    </div>
  );
}

function NewEvent({ institutionId, done }: { institutionId: string; done: () => void }) {
  const blank = { kind: "open_day", title: "", starts_at: "", ends_at: "", location: "", capacity: "50" };
  const [f, setF] = useState(blank);
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value });
  const go = useAction(
    () =>
      api(`/v1/institutions/${institutionId}/admission-events`, {
        json: { ...f, starts_at: instant(f.starts_at), ends_at: instant(f.ends_at), capacity: Number(f.capacity) },
      }),
    () => {
      setF(blank);
      done();
    },
  );
  return (
    <details className="panel">
      <summary>
        <h2 className="inline">Plan an event</h2>
      </summary>
      <form
        className="form-grid"
        onSubmit={(e) => {
          e.preventDefault();
          void go.run();
        }}
      >
        <Field label="Kind">
          {(id) => (
            <select id={id} value={f.kind} onChange={set("kind")}>
              {EVENT_KINDS.map((k) => (
                <option key={k} value={k}>
                  {words(k)}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label="Title">{(id) => <input id={id} value={f.title} onChange={set("title")} required />}</Field>
        <Field label="Starts">{(id) => <input id={id} type="datetime-local" value={f.starts_at} onChange={set("starts_at")} required />}</Field>
        <Field label="Ends">{(id) => <input id={id} type="datetime-local" value={f.ends_at} onChange={set("ends_at")} required />}</Field>
        <Field label="Where">{(id) => <input id={id} value={f.location} onChange={set("location")} required />}</Field>
        <Field label="Places">{(id) => <input id={id} type="number" min={1} max={5000} value={f.capacity} onChange={set("capacity")} required />}</Field>
        <div className="form-actions">
          <ErrorNote error={go.error} />
          <Button busy={go.busy} type="submit">
            Plan the event
          </Button>
        </div>
      </form>
    </details>
  );
}

// --------------------------------------------------------------------------- waiting list

export function WaitingList({ institutionId }: { institutionId: string }) {
  const s = useSession();
  const sess = useAcademicSession();
  const years = useYears();
  const levels = new Set(s.institution?.level_codes ?? []);
  const [year, setYear] = useState("");
  const list = useLoad(
    () => (sess.session ? api<Items<WaitingLine> & { free_places: number | null }>(`/v1/institutions/${institutionId}/waiting-list`, { query: { session_id: sess.session.id, year_code: year } }) : Promise.resolve(null)),
    [institutionId, sess.session?.id, year],
  );
  const next = useAction(() => api<Application>(`/v1/institutions/${institutionId}/waiting-list/offer-next`, { json: { session_id: sess.session?.id, year_code: year } }), list.reload);
  return (
    <div className="stack">
      <p className="small muted">Ranked by points: each criterion met, plus a tenth of the assessment score; ties go to whoever applied first.</p>
      <div className="filters">
        <Field label="Year">
          {(id) => (
            <select id={id} value={year} onChange={(e) => setYear(e.target.value)}>
              <option value="">All years</option>
              {(years.data?.items ?? []).filter((y) => levels.has(y.level)).map((y) => (
                <option key={y.code} value={y.code}>
                  {y.name}
                </option>
              ))}
            </select>
          )}
        </Field>
      </div>
      <ErrorNote error={list.error ?? next.error} />
      {list.data && list.data.items.length === 0 && <Empty title="Nobody is waiting" />}
      {list.data && list.data.items.length > 0 && (
        <>
          {year && list.data.free_places !== null && (
            <p className={list.data.free_places > 0 ? "note-info" : "small muted"}>
              {list.data.free_places} {list.data.free_places === 1 ? "place is" : "places are"} free in this year.
            </p>
          )}
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th className="num">Rank</th>
                  <th>Applicant</th>
                  <th>Year</th>
                  <th className="num">Points</th>
                  <th>Criteria met</th>
                  <th>Applied</th>
                </tr>
              </thead>
              <tbody>
                {list.data.items.map((w) => (
                  <tr key={w.application_id}>
                    <td className="num">{w.rank}</td>
                    <td>
                      {w.applicant_name} <span className="mono muted small">{w.reference}</span>
                    </td>
                    <td>{w.year_code}</td>
                    <td className="num">{w.points}</td>
                    <td className="small">{w.criteria.join("; ") || "—"}</td>
                    <td>{date(w.applied_on)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {s.can("admission:decide") && year && (
            <Button kind="primary" busy={next.busy} disabled={!list.data.free_places} onClick={() => void next.run()}>
              Offer the free place to number 1
            </Button>
          )}
        </>
      )}
    </div>
  );
}

// --------------------------------------------------------------------------- settings

export function AdmissionSettings({ institutionId }: { institutionId: string }) {
  const s = useSession();
  const head = s.can("admission:decide");
  return (
    <div className="stack">
      {!head && <p className="note-info">Heads set places, criteria, sources and letters. You can see them here.</p>}
      <FormLink institutionId={institutionId} />
      <Places institutionId={institutionId} head={head} />
      <Sources institutionId={institutionId} head={head} />
      <Criteria institutionId={institutionId} head={head} />
      <Templates institutionId={institutionId} head={head} />
    </div>
  );
}

/** The link a school puts on its own website for the enquiry form (SMIS-ADM-003). */
function FormLink({ institutionId }: { institutionId: string }) {
  const s = useSession();
  const [accent, setAccent] = useState("#0d6a4e");
  const code = s.me?.tenant_code;
  if (!code) return null;
  const link = `${window.location.origin}/app/enquire?school=${institutionId}&state=${encodeURIComponent(code)}&accent=${encodeURIComponent(accent)}`;
  return (
    <section className="panel" aria-label="Website enquiry form">
      <h2>Your website enquiry form</h2>
      <p className="small">Link to this form from the school's website. Families' enquiries arrive in Enquiries, with an acknowledgement emailed at once when you have one in use.</p>
      <div className="row wrap">
        <Field label="Your colour">{(id) => <input id={id} type="color" value={accent} onChange={(e) => setAccent(e.target.value)} />}</Field>
      </div>
      <p className="mono small break" aria-label="Form link">
        {link}
      </p>
      <a href={link} target="_blank" rel="noopener noreferrer">
        Open the form
      </a>
    </section>
  );
}

function Places({ institutionId, head }: { institutionId: string; head: boolean }) {
  const s = useSession();
  const sess = useAcademicSession();
  const years = useYears();
  const levels = new Set(s.institution?.level_codes ?? []);
  const plan = useLoad(() => (sess.session ? api<Items<PlanningLine>>(`/v1/institutions/${institutionId}/admission-planning`, { query: { session_id: sess.session.id } }) : Promise.resolve(null)), [institutionId, sess.session?.id]);
  const [year, setYear] = useState("");
  const [n, setN] = useState("");
  const save = useAction(() => api(`/v1/institutions/${institutionId}/admission-places`, { method: "PUT", json: { session_id: sess.session?.id, year_code: year, places: Number(n) } }), plan.reload);
  const csv = useAction(async () => {
    const f = await download(`/v1/institutions/${institutionId}/admission-planning`, { session_id: sess.session?.id, format: "csv" });
    saveBlob(f.blob, f.name);
  });
  return (
    <section className="panel">
      <h2>Places and planning, {sess.session?.name}</h2>
      {plan.data && plan.data.items.length > 0 ? <PlanningTable rows={plan.data.items} /> : <p className="muted small">No places set and no applications yet.</p>}
      <div className="row wrap">
        {head && (
          <>
            <Field label="Year">
              {(id) => (
                <select id={id} value={year} onChange={(e) => setYear(e.target.value)}>
                  <option value="">Choose…</option>
                  {(years.data?.items ?? []).filter((y) => levels.has(y.level)).map((y) => (
                    <option key={y.code} value={y.code}>
                      {y.name}
                    </option>
                  ))}
                </select>
              )}
            </Field>
            <Field label="Places">{(id) => <input id={id} type="number" min={0} max={5000} value={n} onChange={(e) => setN(e.target.value)} />}</Field>
            <Button busy={save.busy} disabled={!year || n === ""} onClick={() => void save.run()}>
              Set the places
            </Button>
          </>
        )}
        <Button busy={csv.busy} onClick={() => void csv.run()}>
          Download (CSV)
        </Button>
      </div>
      <ErrorNote error={save.error ?? csv.error} />
    </section>
  );
}

function Sources({ institutionId, head }: { institutionId: string; head: boolean }) {
  const list = useLoad(() => api<Items<Source>>(`/v1/institutions/${institutionId}/admission-sources`), [institutionId]);
  const [f, setF] = useState({ name: "", kind: "advert", cost: "" });
  const add = useAction(() => api(`/v1/institutions/${institutionId}/admission-sources`, { json: { name: f.name, kind: f.kind, cost_minor: Math.round(Number(f.cost || 0) * 100) } }), () => {
    setF({ name: "", kind: "advert", cost: "" });
    list.reload();
  });
  const retire = useAction((id: string, active: boolean) => api(`/v1/admission-sources/${id}`, { method: "PATCH", json: { active } }), list.reload);
  return (
    <section className="panel">
      <h2>Marketing sources</h2>
      <ul className="plain">
        {(list.data?.items ?? []).map((x) => (
          <li key={x.id} className={x.active ? "" : "muted"}>
            {x.name} · {words(x.kind)} · cost {naira(x.cost_minor)} <DemoBadge demo={x.demo} />
            {head && (
              <button className="link" onClick={() => void retire.run(x.id, !x.active)}>
                {x.active ? "Retire" : "Use again"}
              </button>
            )}
          </li>
        ))}
      </ul>
      {head && (
        <div className="row wrap">
          <Field label="Name">{(id) => <input id={id} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />}</Field>
          <Field label="Kind">
            {(id) => (
              <select id={id} value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>
                {SOURCE_KINDS.map((k) => (
                  <option key={k} value={k}>
                    {words(k)}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Field label="Cost (₦)">{(id) => <input id={id} type="number" min={0} value={f.cost} onChange={(e) => setF({ ...f, cost: e.target.value })} />}</Field>
          <Button busy={add.busy} disabled={f.name.trim().length < 2} onClick={() => void add.run()}>
            Add the source
          </Button>
        </div>
      )}
      <ErrorNote error={add.error ?? retire.error} />
    </section>
  );
}

function Criteria({ institutionId, head }: { institutionId: string; head: boolean }) {
  const list = useLoad(() => api<Items<Criterion>>(`/v1/institutions/${institutionId}/admission-criteria`), [institutionId]);
  const [f, setF] = useState({ code: "", label: "", points: "10" });
  const add = useAction(() => api(`/v1/institutions/${institutionId}/admission-criteria`, { json: { ...f, points: Number(f.points) } }), () => {
    setF({ code: "", label: "", points: "10" });
    list.reload();
  });
  const retire = useAction((id: string) => api(`/v1/admission-criteria/${id}/retire`, { json: {} }), list.reload);
  return (
    <section className="panel">
      <h2>Waiting-list criteria</h2>
      <ul className="plain">
        {(list.data?.items ?? []).map((c) => (
          <li key={c.id} className={c.active ? "" : "muted"}>
            <strong>{c.points} points</strong> · {c.label} <span className="mono small muted">{c.code}</span>
            {!c.active && " (retired)"}
            {head && c.active && (
              <button className="link" onClick={() => void retire.run(c.id)}>
                Retire
              </button>
            )}
          </li>
        ))}
      </ul>
      {head && (
        <div className="row wrap">
          <Field label="Code">{(id) => <input id={id} value={f.code} onChange={(e) => setF({ ...f, code: e.target.value })} placeholder="sibling" />}</Field>
          <Field label="Criterion">{(id) => <input id={id} value={f.label} onChange={(e) => setF({ ...f, label: e.target.value })} />}</Field>
          <Field label="Points">{(id) => <input id={id} type="number" min={0} max={100} value={f.points} onChange={(e) => setF({ ...f, points: e.target.value })} />}</Field>
          <Button busy={add.busy} onClick={() => void add.run()}>
            Publish the criterion
          </Button>
        </div>
      )}
      <ErrorNote error={add.error ?? retire.error} />
    </section>
  );
}

function Templates({ institutionId, head }: { institutionId: string; head: boolean }) {
  const list = useLoad(() => api<Items<Template>>(`/v1/institutions/${institutionId}/admission-templates`), [institutionId]);
  const fields = useLoad(() => api<Items<{ name: string; means: string }>>("/v1/admission-merge-fields"), []);
  const blank = { id: "", kind: "acknowledgement", name: "", subject: "", body: "", active: true };
  const [f, setF] = useState(blank);
  const save = useAction(
    () =>
      f.id
        ? api(`/v1/institutions/${institutionId}/admission-templates/${f.id}`, { method: "PUT", json: { kind: f.kind, name: f.name, subject: f.subject, body: f.body, active: f.active } })
        : api(`/v1/institutions/${institutionId}/admission-templates`, { json: { kind: f.kind, name: f.name, subject: f.subject, body: f.body, active: f.active } }),
    () => {
      setF(blank);
      list.reload();
    },
  );
  return (
    <section className="panel">
      <h2>Letters and emails</h2>
      <ul className="plain">
        {(list.data?.items ?? []).map((t) => (
          <li key={t.id} className={t.active ? "" : "muted"}>
            <strong>{t.name}</strong> · {words(t.kind)}
            {!t.active && " (retired)"}
            {head && (
              <button className="link" onClick={() => setF({ ...t })}>
                Edit
              </button>
            )}
          </li>
        ))}
      </ul>
      {head && (
        <div className="two">
          <form
            className="stack"
            onSubmit={(e) => {
              e.preventDefault();
              void save.run();
            }}
          >
            <div className="row wrap">
              <Field label="Kind">
                {(id) => (
                  <select id={id} value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>
                    {TEMPLATE_KINDS.map((k) => (
                      <option key={k} value={k}>
                        {words(k)}
                      </option>
                    ))}
                  </select>
                )}
              </Field>
              <Field label="Name">{(id) => <input id={id} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} required />}</Field>
              {f.id && (
                <label className="check">
                  <input type="checkbox" checked={f.active} onChange={(e) => setF({ ...f, active: e.target.checked })} /> In use
                </label>
              )}
            </div>
            <Field label="Subject">{(id) => <input id={id} value={f.subject} onChange={(e) => setF({ ...f, subject: e.target.value })} required />}</Field>
            <Field label="Body">{(id) => <textarea id={id} rows={8} value={f.body} onChange={(e) => setF({ ...f, body: e.target.value })} required />}</Field>
            <ErrorNote error={save.error} />
            <div className="row wrap">
              <Button busy={save.busy} type="submit">
                {f.id ? "Save the changes" : "Add the template"}
              </Button>
              {f.id && <Button onClick={() => setF(blank)}>New template</Button>}
            </div>
          </form>
          <div>
            <h3>Merge fields</h3>
            <ul className="plain small">
              {(fields.data?.items ?? []).map((m) => (
                <li key={m.name}>
                  <code>{`{{${m.name}}}`}</code> {m.means}
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}
    </section>
  );
}

// --------------------------------------------------------------------------- within an application

/** An application's interviews, the criteria it meets and the letters sent about it. */
export function ApplicationExtras({ a, done }: { a: Application; done: () => void }) {
  const s = useSession();
  const inst = s.institution?.id ?? "";
  const iv = useLoad(() => api<Items<Interview>>(`/v1/applications/${a.id}/interviews`), [a.id]);
  const lt = useLoad(() => api<Items<Letter>>(`/v1/applications/${a.id}/letters`), [a.id]);
  const crit = useLoad(() => api<Items<Criterion>>(`/v1/institutions/${inst}/admission-criteria`), [inst]);
  const refresh = () => {
    iv.reload();
    lt.reload();
    done();
  };
  const reg = s.can("learner:register");
  const live = ["submitted", "under_review", "assessment", "waitlisted"].includes(a.status);
  return (
    <div className="stack sec">
      <h3>Interviews and assessments</h3>
      {iv.data && iv.data.items.length === 0 && <p className="muted small">None scheduled.</p>}
      <ul className="plain">
        {(iv.data?.items ?? []).map((i) => (
          <InterviewItem key={i.id} i={i} done={refresh} />
        ))}
      </ul>
      {reg && live && <ScheduleInterview applicationId={a.id} done={refresh} />}
      {reg && live && (crit.data?.items ?? []).some((c) => c.active) && <MeetCriterion applicationId={a.id} criteria={(crit.data?.items ?? []).filter((c) => c.active)} done={refresh} />}
      {(lt.data?.items ?? []).length > 0 && (
        <>
          <h3>Letters</h3>
          <LetterList rows={lt.data?.items ?? []} />
        </>
      )}
      {reg && <SendLetter institutionId={inst} target={{ application_id: a.id }} hasEmail={!!a.guardian_email} done={refresh} />}
    </div>
  );
}

function InterviewItem({ i, done }: { i: Interview; done: () => void }) {
  const s = useSession();
  const [score, setScore] = useState("");
  const [outcome, setOutcome] = useState("");
  const go = useAction((status: string) => api(`/v1/interviews/${i.id}/outcome`, { json: { status, score: score ? Number(score) : null, outcome: outcome || null } }), done);
  return (
    <li>
      <strong>{words(i.kind)}</strong> · {dateTime(i.scheduled_at)} · {i.location} · <Status value={i.status} />
      {i.score && <span> · score {i.score}</span>}
      {i.outcome && <div className="small">{i.outcome}</div>}
      {s.can("learner:register") && i.status === "scheduled" && (
        <div className="row wrap">
          <Field label="Interview score (0-100)">{(id) => <input id={id} type="number" min={0} max={100} value={score} onChange={(e) => setScore(e.target.value)} />}</Field>
          <Field label="Outcome">{(id) => <input id={id} value={outcome} onChange={(e) => setOutcome(e.target.value)} />}</Field>
          <Button busy={go.busy} onClick={() => void go.run("completed")}>
            Completed
          </Button>
          <Button busy={go.busy} onClick={() => void go.run("no_show")}>
            Did not come
          </Button>
          <ErrorNote error={go.error} />
        </div>
      )}
    </li>
  );
}

function ScheduleInterview({ applicationId, done }: { applicationId: string; done: () => void }) {
  const [f, setF] = useState({ kind: "interview", when: "", location: "" });
  const go = useAction(() => api(`/v1/applications/${applicationId}/interviews`, { json: { kind: f.kind, scheduled_at: instant(f.when), location: f.location } }), () => {
    setF({ kind: "interview", when: "", location: "" });
    done();
  });
  return (
    <details>
      <summary>Schedule an interview or assessment</summary>
      <div className="row wrap">
        <Field label="Kind">
          {(id) => (
            <select id={id} value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>
              <option value="interview">Interview</option>
              <option value="assessment">Assessment</option>
            </select>
          )}
        </Field>
        <Field label="When">{(id) => <input id={id} type="datetime-local" value={f.when} onChange={(e) => setF({ ...f, when: e.target.value })} />}</Field>
        <Field label="Where">{(id) => <input id={id} value={f.location} onChange={(e) => setF({ ...f, location: e.target.value })} />}</Field>
        <Button busy={go.busy} disabled={!f.when || f.location.trim().length < 2} onClick={() => void go.run()}>
          Schedule
        </Button>
      </div>
      <ErrorNote error={go.error} />
    </details>
  );
}

function MeetCriterion({ applicationId, criteria, done }: { applicationId: string; criteria: Criterion[]; done: () => void }) {
  const [cid, setCid] = useState("");
  const [evidence, setEvidence] = useState("");
  const go = useAction(() => api(`/v1/applications/${applicationId}/criteria`, { json: { criterion_id: cid, met: true, evidence } }), () => {
    setCid("");
    setEvidence("");
    done();
  });
  return (
    <details>
      <summary>Waiting-list criteria met</summary>
      <div className="row wrap">
        <Field label="Criterion">
          {(id) => (
            <select id={id} value={cid} onChange={(e) => setCid(e.target.value)}>
              <option value="">Choose…</option>
              {criteria.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.label} ({c.points})
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label="Evidence seen">{(id) => <input id={id} value={evidence} onChange={(e) => setEvidence(e.target.value)} />}</Field>
        <Button busy={go.busy} disabled={!cid || !evidence.trim()} onClick={() => void go.run()}>
          Record it
        </Button>
      </div>
      <ErrorNote error={go.error} />
    </details>
  );
}
