/**
 * Government Monitoring Dashboard (ADR-031): the institutions beneath the active office,
 * counted from the platform's records. Demonstration data is counted and shown separately.
 * Infrastructure and inspection figures (ADR-040) say "not recorded" where nothing has been
 * recorded, never an invented figure.
 */
import { useEffect, useState } from "react";
import { Link } from "react-router";
import { api } from "../api";
import { useLoad, useSession } from "../session";
import { FinanceTiles, useCategories, type FinanceSummary } from "./Finance";
import { ErrorNote, Loading, PageHead } from "../components/ui";
import { NEED } from "./Send";
import { gapCounts, of, Score, type NodeLine, type Status } from "./Compliance";

interface SchoolStat {
  id: string;
  name: string;
  code: string;
  lga: string;
  institution_type: string;
  levels: string[];
  latitude: number | null;
  longitude: number | null;
  learners: number;
  girls: number;
  boys: number;
  demo_learners: number;
  teachers: number;
  demo_teachers: number;
  classes: number;
  places: number;
  pupil_teacher_ratio: number | null;
  attendance_rate: number | null;
  results: number;
  average_score: string | null;
  pass_rate: number | null;
  compliance_score: number | null;
  compliance_status: Status | null;
  topic_coverage: number | null;
  ownership?: "public" | "private";
}

interface AreaStat {
  lga: string;
  institutions: number;
  learners: number;
  teachers: number;
}

export interface Overview {
  as_of: string;
  scope_name: string;
  ownership?: "all" | "government" | "private";
  institutions_by_ownership?: Record<string, number>;
  learners_by_ownership?: Record<string, number>;
  institutions: number;
  institutions_by_type: Record<string, number>;
  learners: number;
  girls: number;
  boys: number;
  demo_learners: number;
  teachers: number;
  demo_teachers: number;
  classes: number;
  places: number;
  pupil_teacher_ratio: number | null;
  learners_by_level: Record<string, number>;
  admissions_open: number;
  admissions_overdue: number;
  transfers_waiting: number;
  documents: number;
  messages_7_days: number;
  attendance_rate: number | null;
  staff_attendance_rate: number | null;
  registers_today: number;
  classes_today: number;
  results: number;
  average_score: string | null;
  pass_rate: number | null;
  by_lga: AreaStat[];
  schools: SchoolStat[];
  infrastructure: InfraSummary;
  inspection: InspectionSummary;
  safeguarding: SafeguardingSummary;
  behaviour: BehaviourSummary;
  send: SendSummary;
  compliance: NodeLine | null;
}

/** Counts only: no child, reporter or content (ADR-041). */
export interface SafeguardingSummary {
  open_cases: number;
  new_concerns: number;
  concerns_30_days: number;
  open_referrals: number;
  handovers_waiting: number;
  break_glass_to_review: number;
}

/** Counts only (ADR-042). */
export interface BehaviourSummary {
  positive_points_30_days: number;
  negative_points_30_days: number;
  detentions_30_days: number;
  suspensions_30_days: number;
  checks_30_days: number;
  checks_to_follow_up: number;
  open_interventions: number;
  reviews_overdue: number;
  closed_90_days: number;
  met_90_days: number;
}

/** Counts only; null means one to four, which is not shown (ADR-043). */
export interface SendSummary {
  learners_enrolled: number;
  learners_with_profile: number | null;
  identification_rate: number | null;
  by_stage: Record<string, number | null>;
  by_need: Record<string, number | null>;
  active_plans: number | null;
  reviews_overdue: number | null;
  adjustments_in_place: number | null;
  access_arrangements: number | null;
}

/** A suppressed count says so instead of showing a number that could identify a child. */
export function small(v: number | null): string {
  return v === null ? "Fewer than 5" : v.toLocaleString("en-NG");
}

export interface InfraSummary {
  institutions: number;
  surveyed: number;
  classrooms: number;
  usable_classrooms: number;
  learner_devices: number;
  staff_devices: number;
  with_link: number;
  connected: number;
  degraded: number;
  offline: number;
  with_power: number;
  on_solar: number;
  uptime_30d: number | null;
  open_incidents: number;
}

export interface InspectionSummary {
  inspected_12_months: number;
  institutions: number;
  latest_grades: Record<string, number>;
  open_actions: number;
  overdue_actions: number;
  planned: number;
}

/** "3 of 12", or "Not recorded" when there is nothing to count from. */
export function ofText(part: number, whole: number, recorded: boolean): string {
  return recorded ? `${part.toLocaleString("en-NG")} of ${whole.toLocaleString("en-NG")}` : "Not recorded";
}

const TYPE: Record<string, [string, string]> = {
  school: ["school", "schools"],
  polytechnic: ["polytechnic", "polytechnics"],
  technical_college: ["technical college", "technical colleges"],
  college_of_education: ["college of education", "colleges of education"],
  university: ["university", "universities"],
  adult_centre: ["adult learning centre", "adult learning centres"],
};

function kind(type: string, count: number): string {
  const [one, many] = TYPE[type] ?? [type.replace(/_/g, " "), type.replace(/_/g, " ")];
  return `${count} ${count === 1 ? one : many}`;
}

const n = (v: number) => v.toLocaleString("en-NG");
const pct = (r: number | null) => (r === null ? "—" : `${Math.round(r * 1000) / 10}%`);

function Tile({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="tile">
      <span className="tile-label">{label}</span>
      <span className="tile-value">{value}</span>
      {note && <span className="tile-note">{note}</span>}
    </div>
  );
}

/** One series of horizontal bars, largest first, each labelled with its value. */
function Bars({ data, label }: { data: [string, number][]; label: string }) {
  const max = Math.max(1, ...data.map(([, v]) => v));
  return (
    <ul className="hbars" aria-label={label}>
      {data.map(([k, v]) => (
        <li key={k} title={`${k}: ${n(v)}`}>
          <span className="hbar-label">{k}</span>
          <span className="hbar-track">
            <span className="hbar" style={{ width: `${(100 * v) / max}%` }} />
          </span>
          <span className="hbar-value">{n(v)}</span>
        </li>
      ))}
    </ul>
  );
}

// Abia State's extent, for placing institutions by their coordinates.
const BOX = { south: 4.75, north: 6.1, west: 7.15, east: 8.05 };

/** Where the institutions are: a dot per institution, sized by learners. No map tiles (the app
 * loads nothing from other sites), so positions are drawn on the State's extent. */
function Places({ schools }: { schools: SchoolStat[] }) {
  const placed = schools.filter((s) => s.latitude !== null && s.longitude !== null);
  const W = 420;
  const H = Math.round((W * (BOX.north - BOX.south)) / (BOX.east - BOX.west));
  const max = Math.max(1, ...placed.map((s) => s.learners));
  const x = (lng: number) => ((lng - BOX.west) / (BOX.east - BOX.west)) * W;
  const y = (lat: number) => ((BOX.north - lat) / (BOX.north - BOX.south)) * H;
  return (
    <figure className="places">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`Locations of ${placed.length} institutions in Abia State`}>
        <rect x="0" y="0" width={W} height={H} className="places-bg" rx="8" />
        {placed.map((s) => {
          const r = 5 + 9 * Math.sqrt(s.learners / max);
          return (
            <g key={s.id}>
              <circle cx={x(s.longitude!)} cy={y(s.latitude!)} r={r + 2} className="dot-ring" />
              <circle cx={x(s.longitude!)} cy={y(s.latitude!)} r={r} className="dot">
                <title>{`${s.name}, ${s.lga}: ${n(s.learners)} learners, ${n(s.teachers)} teachers`}</title>
              </circle>
            </g>
          );
        })}
      </svg>
      <figcaption className="small muted">
        {placed.length} of {schools.length} institutions placed by their recorded coordinates; dot size shows learners. Hover a dot for its figures.
      </figcaption>
    </figure>
  );
}

type Owners = "all" | "government" | "private";

function readOwners(): Owners {
  const v = new URLSearchParams(window.location.search).get("ownership");
  return v === "government" || v === "private" ? v : "all";
}

/** "3 government · 2 private" for the headline tile (ADR-054). */
export function ownershipNote(by: Record<string, number> | undefined): string | undefined {
  if (!by) return undefined;
  const parts = (["government", "private"] as const).filter((k) => by[k]).map((k) => `${by[k]!.toLocaleString()} ${k}`);
  return parts.length ? parts.join(" · ") : undefined;
}

export function MonitoringPage() {
  const [owners, setOwners] = useState<Owners>(readOwners());
  const o = useLoad(() => api<Overview>("/v1/monitoring/overview", { query: { ownership: owners } }), [owners]);
  useEffect(() => {
    const t = setInterval(() => document.visibilityState === "visible" && o.reload(), 60_000);
    return () => clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  if (o.loading && !o.data) return <Loading what="Counting" />;
  if (o.error && !o.data) return <ErrorNote error={o.error} />;
  const d = o.data!;
  const used = d.places ? Math.round((100 * d.schools.reduce((a, s) => a + (s.places ? s.learners : 0), 0)) / d.places) : null;
  return (
    <div className="page">
      <PageHead eyebrow={d.scope_name} title="Government Monitoring Dashboard">
        <label className="row small">
          Schools
          <select
            aria-label="Ownership"
            value={owners}
            onChange={(e) => {
              const v = e.target.value as Owners;
              setOwners(v);
              window.history.replaceState(null, "", v === "all" ? window.location.pathname : `?ownership=${v}`);
            }}
          >
            <option value="all">Government and private</option>
            <option value="government">Government only</option>
            <option value="private">Private only</option>
          </select>
        </label>
        <span className="small muted" role="status">
          As of {new Date(d.as_of + "Z").toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })} · updates every minute
        </span>
      </PageHead>
      {(d.demo_learners > 0 || d.demo_teachers > 0) && (
        <p className="demo-banner" role="note">
          <strong>Includes demonstration data.</strong> {n(d.demo_learners)} of {n(d.learners)} learners and {n(d.demo_teachers)} of{" "}
          {n(d.teachers)} teachers are made up for the demonstration; they are not real people.
        </p>
      )}
      <section className="tiles" aria-label="Headline figures">
        <Tile
          label="Institutions onboarded"
          value={n(d.institutions)}
          note={[
            ownershipNote(d.institutions_by_ownership),
            Object.entries(d.institutions_by_type)
              .map(([k, v]) => kind(k, v))
              .join(" · "),
          ]
            .filter(Boolean)
            .join(" — ")}
        />
        <Tile label="Learners enrolled" value={n(d.learners)} note={`${n(d.girls)} girls · ${n(d.boys)} boys`} />
        <Tile label="Teachers in post" value={n(d.teachers)} note="Teaching staff posted to these institutions" />
        <Tile label="Learners per teacher" value={d.pupil_teacher_ratio?.toString() ?? "—"} />
        <Tile label="Classes" value={n(d.classes)} note={used !== null ? `${used}% of ${n(d.places)} places filled` : undefined} />
        <Tile
          label="Admissions waiting"
          value={n(d.admissions_open)}
          note={d.admissions_overdue ? `${n(d.admissions_overdue)} past the 10-day decision date` : "None past the decision date"}
        />
        <Tile
          label="Learner attendance, 30 days"
          value={pct(d.attendance_rate)}
          note={d.classes_today ? `${n(d.registers_today)} of ${n(d.classes_today)} morning registers taken today` : "No school today"}
        />
        <Tile label="Staff attendance, 30 days" value={pct(d.staff_attendance_rate)} />
        <Tile
          label="Results approved"
          value={n(d.results)}
          note={d.results ? `Average ${d.average_score} · ${pct(d.pass_rate)} passed` : "None approved yet"}
        />
        <Tile label="Transfers waiting" value={n(d.transfers_waiting)} />
        <Tile label="Records digitised" value={n(d.documents)} note="Documents in the repository" />
        <Tile label="Messages, last 7 days" value={n(d.messages_7_days)} note="Counted only; no content" />
      </section>
      <SchoolTeaching />
      <SchoolFinance />
      <div className="two">
        <section className="panel stack">
          <h2>Learners by level</h2>
          <Bars label="Learners by level" data={Object.entries(d.learners_by_level)} />
        </section>
        <section className="panel stack">
          <h2>Where the institutions are</h2>
          <Places schools={d.schools} />
        </section>
      </div>
      <section className="panel stack">
        <h2>By local government area</h2>
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>LGA</th>
                <th className="num">Institutions</th>
                <th className="num">Learners</th>
                <th className="num">Teachers</th>
                <th className="num">Learners per teacher</th>
              </tr>
            </thead>
            <tbody>
              {d.by_lga.map((a) => (
                <tr key={a.lga}>
                  <td>{a.lga}</td>
                  <td className="num">{n(a.institutions)}</td>
                  <td className="num">{n(a.learners)}</td>
                  <td className="num">{n(a.teachers)}</td>
                  <td className="num">{a.teachers ? (a.learners / a.teachers).toFixed(1) : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
      <section className="panel stack">
        <h2>Institutions</h2>
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Institution</th>
                <th>LGA</th>
                <th className="num">Learners</th>
                <th className="num">Girls</th>
                <th className="num">Boys</th>
                <th className="num">Teachers</th>
                <th className="num">Per teacher</th>
                <th className="num">Classes</th>
                <th className="num">Attendance</th>
                <th className="num">Average</th>
                <th className="num">Passed</th>
                <th className="num">Curriculum</th>
              </tr>
            </thead>
            <tbody>
              {d.schools.map((s) => (
                <tr key={s.id}>
                  <td>
                    {s.name}
                    {s.demo_learners > 0 && <span className="badge demo-badge">Demonstration data</span>}
                    {s.ownership === "private" && <span className="badge">Private</span>}
                    <div className="small muted mono">{s.code}</div>
                  </td>
                  <td>{s.lga}</td>
                  <td className="num">{n(s.learners)}</td>
                  <td className="num">{n(s.girls)}</td>
                  <td className="num">{n(s.boys)}</td>
                  <td className="num">{n(s.teachers)}</td>
                  <td className="num">{s.pupil_teacher_ratio ?? "—"}</td>
                  <td className="num">{s.classes ? n(s.classes) : "—"}</td>
                  <td className="num">{pct(s.attendance_rate)}</td>
                  <td className="num">{s.average_score ?? "—"}</td>
                  <td className="num">{pct(s.pass_rate)}</td>
                  <td className="num">{s.compliance_status ? <Score score={s.compliance_score} status={s.compliance_status} /> : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
      <InfraSection x={d.infrastructure} learners={d.learners} />
      <ComplianceSection x={d.compliance} />
      <InspectionSection x={d.inspection} />
      <SafeguardingSection x={d.safeguarding} />
      <BehaviourSection x={d.behaviour} />
      <SendSection x={d.send} />
    </div>
  );
}

function InfraSection({ x, learners }: { x: InfraSummary; learners: number }) {
  const surveyed = x.surveyed > 0;
  return (
    <section className="panel stack" aria-label="Infrastructure">
      <h2>
        Infrastructure <Link to="/infrastructure" className="small">Sites</Link>
      </h2>
      <div className="tiles">
        <Tile label="Sites surveyed" value={`${n(x.surveyed)} of ${n(x.institutions)}`} />
        <Tile
          label="Usable classrooms"
          value={surveyed ? n(x.usable_classrooms) : "Not recorded"}
          note={surveyed ? `of ${n(x.classrooms)} at surveyed sites` : "No site surveys yet"}
        />
        <Tile
          label="Learner devices"
          value={surveyed ? n(x.learner_devices) : "Not recorded"}
          note={surveyed && x.learner_devices ? `${Math.round((10 * learners) / x.learner_devices) / 10} learners per device` : undefined}
        />
        <Tile
          label="Broadband connected"
          value={ofText(x.connected, x.with_link, x.with_link > 0)}
          note={x.with_link ? `${n(x.degraded)} degraded · ${n(x.offline)} offline` : "No links installed yet"}
        />
        <Tile label="Broadband uptime, 30 days" value={pct(x.uptime_30d)} note={x.uptime_30d === null ? "No telemetry yet" : undefined} />
        <Tile
          label="On solar now"
          value={ofText(x.on_solar, x.with_power, x.with_power > 0)}
          note={x.with_power ? "Sites with a solar system, last hour" : "No solar systems installed yet"}
        />
        <Tile label="Open outages" value={n(x.open_incidents)} />
      </div>
    </section>
  );
}

function ComplianceSection({ x }: { x: NodeLine | null }) {
  const f = x?.figures;
  return (
    <section className="panel stack" aria-label="Curriculum compliance">
      <h2>
        Curriculum compliance <Link to="/compliance" className="small">By office and school</Link>
      </h2>
      {!f ? (
        <p className="small muted">No snapshot yet. One is kept every night.</p>
      ) : (
        <div className="tiles">
          <Tile label="Compliance score" value={f.score === null ? "—" : String(f.score)} note={`${n(f.off_track)} of ${n(f.classes)} classes off track`} />
          <Tile label="Topics covered" value={pct(f.coverage)} note={`${of(f.taught_due, f.due)} due topics taught`} />
          <Tile label="Required subjects offered" value={of(f.offered_required, f.required)} />
          <Tile label="Gaps" value={n(f.high + f.medium + f.low)} note={gapCounts(f)} />
        </div>
      )}
    </section>
  );
}

function InspectionSection({ x }: { x: InspectionSummary }) {
  const grades = Object.entries(x.latest_grades);
  return (
    <section className="panel stack" aria-label="Inspections">
      <h2>
        Inspections <Link to="/inspections" className="small">Reports</Link>
      </h2>
      <div className="tiles">
        <Tile label="Inspected, 12 months" value={`${n(x.inspected_12_months)} of ${n(x.institutions)}`} note={x.planned ? `${n(x.planned)} planned or under way` : undefined} />
        <Tile
          label="Improvement actions open"
          value={n(x.open_actions)}
          note={x.overdue_actions ? `${n(x.overdue_actions)} past their due date` : "None overdue"}
        />
      </div>
      {grades.length ? <Bars data={grades} label="Institutions by latest overall grade" /> : <p className="small muted">No published reports yet.</p>}
    </section>
  );
}

function SafeguardingSection({ x }: { x: SafeguardingSummary }) {
  return (
    <section className="panel stack" aria-label="Safeguarding">
      <h2>Safeguarding</h2>
      <p className="small muted">Counts only. No child, reporter or detail is shown here.</p>
      <div className="tiles">
        <Tile label="Open cases" value={n(x.open_cases)} note={x.open_referrals ? `${n(x.open_referrals)} referrals waiting for an outcome` : undefined} />
        <Tile label="Concerns, 30 days" value={n(x.concerns_30_days)} note={x.new_concerns ? `${n(x.new_concerns)} not yet triaged` : "All triaged"} />
        <Tile label="Handovers waiting" value={n(x.handovers_waiting)} />
        <Tile label="Break-glass to review" value={n(x.break_glass_to_review)} />
      </div>
    </section>
  );
}

function BehaviourSection({ x }: { x: BehaviourSummary }) {
  return (
    <section className="panel stack" aria-label="Behaviour and wellbeing">
      <h2>Behaviour and wellbeing</h2>
      <p className="small muted">Counts only, last 30 days unless said.</p>
      <div className="tiles">
        <Tile label="Reward points" value={n(x.positive_points_30_days)} note={`${n(x.negative_points_30_days)} points against`} />
        <Tile label="Detentions" value={n(x.detentions_30_days)} note={x.suspensions_30_days ? `${n(x.suspensions_30_days)} suspension${x.suspensions_30_days === 1 ? "" : "s"}` : "No suspensions"} />
        <Tile label="Wellbeing checks" value={n(x.checks_30_days)} note={x.checks_to_follow_up ? `${n(x.checks_to_follow_up)} to follow up` : "All followed up"} />
        <Tile label="Open interventions" value={n(x.open_interventions)} note={x.reviews_overdue ? `${n(x.reviews_overdue)} reviews overdue` : "Reviews up to date"} />
        <Tile
          label="Closed, 90 days"
          value={n(x.closed_90_days)}
          note={x.closed_90_days ? `${Math.round((100 * x.met_90_days) / x.closed_90_days)}% met their aim` : undefined}
        />
      </div>
    </section>
  );
}

/** A stage's count: suppressed (null) stays suppressed; a stage nobody is at is 0. */
export function stageCount(x: Pick<SendSummary, "by_stage">, stage: string): string {
  return stage in x.by_stage ? small(x.by_stage[stage] ?? null) : "0";
}

function SendSection({ x }: { x: SendSummary }) {
  const needs = Object.entries(x.by_need).sort((a, b) => (b[1] ?? 0) - (a[1] ?? 0));
  return (
    <section className="panel stack" aria-label="Special educational needs">
      <h2>Special educational needs</h2>
      <p className="small muted">Counts only. A number from one to four is shown as &ldquo;fewer than 5&rdquo; so no child can be picked out.</p>
      <div className="tiles">
        <Tile
          label="On the SEND register"
          value={small(x.learners_with_profile)}
          note={x.identification_rate !== null ? `${x.identification_rate}% of ${n(x.learners_enrolled)} learners` : `of ${n(x.learners_enrolled)} learners`}
        />
        <Tile label="Statutory plans" value={stageCount(x, "statutory_plan")} note={`${stageCount(x, "school_support")} on school support`} />
        <Tile label="Active support plans" value={small(x.active_plans)} note={x.reviews_overdue === 0 ? "Reviews up to date" : `${small(x.reviews_overdue)} reviews overdue`} />
        <Tile label="Classroom adjustments" value={small(x.adjustments_in_place)} note={`${small(x.access_arrangements)} exam arrangements`} />
      </div>
      {needs.length > 0 && (
        <ul className="list small">
          {needs.map(([need, count]) => (
            <li key={need}>
              {NEED[need] ?? need}: {small(count)}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** At a school: its fees, spending and bank reconciliation (ADR-061), for the head and those
 * who oversee the school. */
function SchoolFinance() {
  const s = useSession();
  const inst = s.institution;
  const names = useCategories();
  const may = s.can("invoice:view_pay", "expense:approve", "expense:record", "finance:reconcile");
  const f = useLoad(() => (inst && may ? api<FinanceSummary>(`/v1/institutions/${inst.id}/finance-summary`) : Promise.resolve(null)), [inst?.id, may]);
  if (!inst || !may || !f.data) return f.error ? <ErrorNote error={f.error} /> : null;
  return (
    <section className="panel stack" aria-label="School finances">
      <h2>
        School finances · {inst.name}
        {s.can("expense:record", "expense:approve", "finance:reconcile") && (
          <>
            {" "}
            <Link to="/finance" className="small">
              Open
            </Link>
          </>
        )}
      </h2>
      <FinanceTiles s={f.data} names={names} />
    </section>
  );
}

interface TeachingSummary {
  courses: number;
  teachers: number;
  assignments_set: number;
  open_now: number;
  submissions: number;
  marked: number;
  waiting_to_mark: number;
  released: number;
  posted_to_results: number;
  average_percent: number | null;
}

/** At a school: its teachers' assignments, from setting to the result sheet (ADR-061). */
function SchoolTeaching() {
  const s = useSession();
  const inst = s.institution;
  const may = s.can("monitoring:view", "results:approve");
  const t = useLoad(() => (inst && may ? api<TeachingSummary>(`/v1/lms/institutions/${inst.id}/teaching-summary`) : Promise.resolve(null)), [inst?.id, may]);
  if (!inst || !may || !t.data) return t.error ? <ErrorNote error={t.error} /> : null;
  const d = t.data;
  return (
    <section className="panel stack" aria-label="Teaching and assignments">
      <h2>Teaching and assignments · {inst.name}</h2>
      <section className="tiles" aria-label="Assignments">
        <Tile label="Courses online" value={n(d.courses)} note={d.teachers === 1 ? "1 teacher leading them" : `${n(d.teachers)} teachers leading them`} />
        <Tile label="Assignments set" value={n(d.assignments_set)} note={d.open_now ? `${n(d.open_now)} open now` : "None open now"} />
        <Tile label="Work handed in" value={n(d.submissions)} note={d.waiting_to_mark ? `${n(d.waiting_to_mark)} waiting to be marked` : "All marked"} />
        <Tile label="Marked" value={n(d.marked)} note={`${n(d.released)} released to learners and families`} />
        <Tile label="Posted to results" value={n(d.posted_to_results)} note="Marks written to the term's result sheets" />
        <Tile label="Average mark" value={d.average_percent === null ? "—" : `${d.average_percent}%`} note="Released marks" />
      </section>
    </section>
  );
}

