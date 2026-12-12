/**
 * Curriculum compliance (ADR-052, CEDA §24.3): each class measured against the curriculum it
 * follows (subjects offered, topics due and taught, assessments, lessons), gaps with a severity
 * and a reason, rolled up from the school to the LGEA, the board, the State or the Army.
 *
 * A school sees its classes measured now; an office sees its latest snapshot and the offices or
 * schools beneath it, with the trend. A snapshot is kept on demand here, or by the nightly job.
 * The learner learning profile is shown in Learner 360 and on its own page.
 */
import { Link, useParams, useSearchParams } from "react-router";
import { api } from "../api";
import { useLoad, useSession } from "../session";
import { Button, DemoBadge, Empty, ErrorNote, Loading, PageHead, useAction } from "../components/ui";
import { date, dateTime } from "../format";

export interface Gap {
  kind: string;
  label: string;
  severity: "high" | "medium" | "low";
  subject: string | null;
  reason: string;
}

interface SubjectLine {
  offering_id: string;
  subject: string;
  kind: string;
  in_curriculum: boolean;
  required: boolean;
  teachers: string[];
  topics: number;
  due: number;
  taught_due: number;
  untaught_due: string[];
  registers: number;
  lessons_due: number;
  periods_required: number | null;
  periods_offered: number | null;
  assessed: boolean;
}

export interface ClassCompliance {
  class_id: string;
  class_name: string;
  year_code: string;
  institution_id: string;
  term_name: string;
  week_now: number | null;
  weeks: number;
  curriculum: string | null;
  score: number | null;
  status: Status;
  coverage: number | null;
  required: number;
  offered_required: number;
  due: number;
  taught_due: number;
  assessed: number;
  to_assess: number;
  lessons: number;
  lessons_due: number;
  high: number;
  medium: number;
  low: number;
  demo: boolean;
  subjects: SubjectLine[];
  gaps: Gap[];
  missing_subjects: string[];
}

export interface Figures {
  institutions: number;
  classes: number;
  demo_classes: number;
  score: number | null;
  status: Status;
  coverage: number | null;
  due: number;
  taught_due: number;
  required: number;
  offered_required: number;
  to_assess: number;
  assessed: number;
  high: number;
  medium: number;
  low: number;
  off_track: number;
}

interface TrendPoint {
  run_id: string;
  on_date: string;
  at: string;
  score: number | null;
  coverage: number | null;
  high: number;
  classes: number;
}

interface SchoolCompliance {
  institution_id: string;
  name: string;
  on: string;
  total: Figures;
  classes: ClassCompliance[];
  trend: TrendPoint[];
}

interface RunView {
  id: string;
  on_date: string;
  kind: "on_demand" | "scheduled";
  at: string;
  by: string | null;
  institutions: number;
  classes: number;
  score: number | null;
}

export interface NodeLine {
  node_id: string;
  name: string;
  level: number;
  institution_id: string | null;
  figures: Figures;
}

interface Rollup {
  node_id: string;
  name: string;
  run: RunView | null;
  node: NodeLine | null;
  children: NodeLine[];
  trend: TrendPoint[];
}

export type Status = "on_track" | "at_risk" | "off_track";
export const STATUS: Record<Status, string> = { on_track: "On track", at_risk: "At risk", off_track: "Off track" };
const TONE: Record<Status, string> = { on_track: "tone-good", at_risk: "tone-warn", off_track: "tone-bad" };

export const pct = (v: number | null | undefined) => (v === null || v === undefined ? "—" : `${Math.round(v * 100)}%`);
export const of = (part: number, whole: number) => (whole ? `${part} of ${whole}` : "—");

/** A score with its status, coloured by the status. */
export function Score({ score, status }: { score: number | null; status: Status }) {
  return (
    <span className={TONE[status]}>
      <strong>{score ?? "—"}</strong> <span className="small">{STATUS[status]}</span>
    </span>
  );
}

/** Gaps counted by severity, high first: "2 high · 3 medium". */
export function gapCounts(f: { high: number; medium: number; low: number }): string {
  const parts = [
    [f.high, "high"],
    [f.medium, "medium"],
    [f.low, "low"],
  ].filter(([n]) => (n as number) > 0);
  return parts.length ? parts.map(([n, w]) => `${n} ${w}`).join(" · ") : "No gaps";
}

function Gaps({ gaps }: { gaps: Gap[] }) {
  if (!gaps.length) return <p className="small muted">No gaps: the class is keeping up with its curriculum.</p>;
  return (
    <table className="table">
      <thead>
        <tr>
          <th>Severity</th>
          <th>Gap</th>
          <th>Subject</th>
          <th>Why</th>
        </tr>
      </thead>
      <tbody>
        {gaps.map((g, i) => (
          <tr key={`${g.kind}-${g.subject}-${i}`}>
            <td className={g.severity === "high" ? "tone-bad" : g.severity === "medium" ? "tone-warn" : "tone-muted"}>{g.severity}</td>
            <td>{g.label}</td>
            <td>{g.subject ?? "—"}</td>
            <td className="small">{g.reason}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Trend({ points }: { points: TrendPoint[] }) {
  if (!points.length) return <p className="small muted">No snapshots yet. Keep one to start the trend.</p>;
  return (
    <table className="table" aria-label="Trend">
      <thead>
        <tr>
          <th>Snapshot</th>
          <th className="num">Score</th>
          <th className="num">Topics covered</th>
          <th className="num">High gaps</th>
          <th className="num">Classes</th>
        </tr>
      </thead>
      <tbody>
        {points.map((p) => (
          <tr key={p.run_id}>
            <td>{date(p.on_date)}</td>
            <td className="num">{p.score ?? "—"}</td>
            <td className="num">{pct(p.coverage)}</td>
            <td className="num">{p.high}</td>
            <td className="num">{p.classes}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Tiles({ f }: { f: Figures }) {
  return (
    <section className="tiles" aria-label="Headline figures">
      <div className="tile">
        <span className="tile-label">Compliance score</span>
        <span className="tile-value">
          <Score score={f.score} status={f.status} />
        </span>
        <span className="tile-note">{f.off_track} of {f.classes} classes off track</span>
      </div>
      <div className="tile">
        <span className="tile-label">Topics covered</span>
        <span className="tile-value">{pct(f.coverage)}</span>
        <span className="tile-note">{of(f.taught_due, f.due)} due topics taught</span>
      </div>
      <div className="tile">
        <span className="tile-label">Required subjects offered</span>
        <span className="tile-value">{of(f.offered_required, f.required)}</span>
      </div>
      <div className="tile">
        <span className="tile-label">Subjects assessed</span>
        <span className="tile-value">{of(f.assessed, f.to_assess)}</span>
      </div>
      <div className="tile">
        <span className="tile-label">Gaps</span>
        <span className="tile-value">{f.high + f.medium + f.low}</span>
        <span className="tile-note">{gapCounts(f)}</span>
      </div>
    </section>
  );
}

function SnapshotButton({ done }: { done: () => void }) {
  const s = useSession();
  const act = useAction(() => api<RunView>("/v1/compliance/runs", { method: "POST", json: {} }), done);
  if (!s.can("compliance:run")) return null;
  return (
    <>
      <Button busy={act.busy} onClick={() => void act.run()}>
        Keep a snapshot now
      </Button>
      {act.error ? <ErrorNote error={act.error} /> : null}
    </>
  );
}

function SchoolView({ institutionId }: { institutionId: string }) {
  const v = useLoad(() => api<SchoolCompliance>(`/v1/compliance/institutions/${institutionId}`), [institutionId]);
  if (v.loading && !v.data) return <Loading what="Measuring every class against its curriculum" />;
  if (v.error) return <ErrorNote error={v.error} />;
  const d = v.data!;
  return (
    <div className="page">
      <PageHead eyebrow="Curriculum compliance" title={d.name}>
        <SnapshotButton done={v.reload} />
      </PageHead>
      <p className="small muted">Every class measured now against the curriculum it follows. Gaps come from the schemes of work, lesson registers, result sheets and coursework.</p>
      {d.total.demo_classes > 0 && (
        <p className="note-warn">
          <strong>Includes demonstration data.</strong> {d.total.demo_classes} of {d.total.classes} classes are demonstration classes.
        </p>
      )}
      <Tiles f={d.total} />
      <section className="panel stack" aria-label="Classes">
        <h2>Classes</h2>
        {d.classes.length === 0 ? (
          <Empty title="No classes in a session running today" />
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Class</th>
                  <th>Term</th>
                  <th className="num">Score</th>
                  <th className="num">Topics covered</th>
                  <th className="num">Subjects assessed</th>
                  <th className="num">Lessons</th>
                  <th>Gaps</th>
                </tr>
              </thead>
              <tbody>
                {d.classes.map((c) => (
                  <tr key={c.class_id}>
                    <td>
                      <Link to={`/compliance/classes/${c.class_id}`}>{c.class_name}</Link>
                      <DemoBadge demo={c.demo} />
                    </td>
                    <td className="small">
                      {c.term_name}
                      {c.week_now ? `, week ${c.week_now} of ${c.weeks}` : ""}
                    </td>
                    <td className="num">
                      <Score score={c.score} status={c.status} />
                    </td>
                    <td className="num">{pct(c.coverage)}</td>
                    <td className="num">{of(c.assessed, c.to_assess)}</td>
                    <td className="num">{of(c.lessons, c.lessons_due)}</td>
                    <td className="small">{gapCounts(c)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      <section className="panel stack" aria-label="Snapshots">
        <h2>Trend</h2>
        <Trend points={d.trend} />
      </section>
    </div>
  );
}

function RollupView() {
  const [params, setParams] = useSearchParams();
  const node = params.get("node") ?? "";
  const v = useLoad(() => api<Rollup>("/v1/compliance/rollup", { query: node ? { node_id: node } : undefined }), [node]);
  if (v.loading && !v.data) return <Loading what="Loading the latest snapshot" />;
  if (v.error) return <ErrorNote error={v.error} />;
  const d = v.data!;
  return (
    <div className="page">
      <PageHead eyebrow="Curriculum compliance" title={d.name}>
        {node && (
          <Button kind="quiet" onClick={() => setParams({})}>
            Back to my office
          </Button>
        )}
        {!node && <SnapshotButton done={v.reload} />}
      </PageHead>
      {d.run ? (
        <p className="small muted">
          Latest snapshot {date(d.run.on_date)} ({d.run.kind === "scheduled" ? "nightly" : `kept by ${d.run.by ?? "someone"}`}, {dateTime(d.run.at)}): {d.run.institutions} institutions, {d.run.classes} classes.
        </p>
      ) : (
        <Empty title="No snapshot yet">A snapshot is kept every night, or now with “Keep a snapshot now”.</Empty>
      )}
      {d.node && d.node.figures.demo_classes > 0 && (
        <p className="note-warn">
          <strong>Includes demonstration data.</strong> {d.node.figures.demo_classes} of {d.node.figures.classes} classes are demonstration classes.
        </p>
      )}
      {d.node && <Tiles f={d.node.figures} />}
      {d.children.length > 0 && (
        <section className="panel stack" aria-label="Beneath this office">
          <h2>Beneath {d.name}</h2>
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Office or school</th>
                  <th className="num">Score</th>
                  <th className="num">Topics covered</th>
                  <th className="num">Subjects offered</th>
                  <th className="num">Classes off track</th>
                  <th>Gaps</th>
                </tr>
              </thead>
              <tbody>
                {d.children.map((c) => (
                  <tr key={c.node_id}>
                    <td>
                      <button className="link" onClick={() => setParams({ node: c.node_id })}>
                        {c.name}
                      </button>
                      <div className="small muted">
                        {c.figures.institutions} institutions · {c.figures.classes} classes
                      </div>
                    </td>
                    <td className="num">
                      <Score score={c.figures.score} status={c.figures.status} />
                    </td>
                    <td className="num">{pct(c.figures.coverage)}</td>
                    <td className="num">{of(c.figures.offered_required, c.figures.required)}</td>
                    <td className="num">{c.figures.off_track}</td>
                    <td className="small">{gapCounts(c.figures)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
      {d.node && (
        <section className="panel stack" aria-label="Snapshots">
          <h2>Trend</h2>
          <Trend points={d.trend} />
        </section>
      )}
    </div>
  );
}

export function CompliancePage() {
  const s = useSession();
  return s.institution ? <SchoolView institutionId={s.institution.id} /> : <RollupView />;
}

export function ComplianceClassPage() {
  const { id = "" } = useParams();
  const v = useLoad(() => api<ClassCompliance>(`/v1/compliance/classes/${id}`), [id]);
  if (v.loading && !v.data) return <Loading what="Measuring the class" />;
  if (v.error) return <ErrorNote error={v.error} />;
  const c = v.data!;
  return (
    <div className="page">
      <PageHead eyebrow="Curriculum compliance" title={c.class_name}>
        <Link className="btn btn-quiet" to="/compliance">
          All classes
        </Link>
      </PageHead>
      <p className="small muted">
        {c.term_name}
        {c.week_now ? `, week ${c.week_now} of ${c.weeks}` : ", not started"} · {c.curriculum ?? "No curriculum adopted for this year"}
        <DemoBadge demo={c.demo} />
      </p>
      <section className="tiles" aria-label="Headline figures">
        <div className="tile">
          <span className="tile-label">Compliance score</span>
          <span className="tile-value">
            <Score score={c.score} status={c.status} />
          </span>
          <span className="tile-note">{gapCounts(c)}</span>
        </div>
        <div className="tile">
          <span className="tile-label">Topics covered</span>
          <span className="tile-value">{pct(c.coverage)}</span>
          <span className="tile-note">{of(c.taught_due, c.due)} due topics taught</span>
        </div>
        <div className="tile">
          <span className="tile-label">Required subjects offered</span>
          <span className="tile-value">{of(c.offered_required, c.required)}</span>
          {c.missing_subjects.length > 0 && <span className="tile-note">Missing: {c.missing_subjects.join(", ")}</span>}
        </div>
        <div className="tile">
          <span className="tile-label">Lessons registered</span>
          <span className="tile-value">{of(c.lessons, c.lessons_due)}</span>
          <span className="tile-note">Against the periods a week due so far</span>
        </div>
      </section>
      <section className="panel stack" aria-label="Gaps">
        <h2>Gaps</h2>
        <Gaps gaps={c.gaps} />
      </section>
      <section className="panel stack" aria-label="Subjects">
        <h2>Subjects</h2>
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Subject</th>
                <th>Teachers</th>
                <th className="num">Topics due</th>
                <th className="num">Taught</th>
                <th>Not yet taught</th>
                <th className="num">Lessons</th>
                <th className="num">Periods a week</th>
                <th>Assessed</th>
              </tr>
            </thead>
            <tbody>
              {c.subjects.map((x) => (
                <tr key={x.offering_id}>
                  <td>
                    {x.subject}
                    <div className="small muted">
                      {x.required ? "core" : x.kind}
                      {!x.in_curriculum && " · not in the curriculum"}
                    </div>
                  </td>
                  <td className="small">{x.teachers.join(", ") || <span className="tone-bad">None</span>}</td>
                  <td className="num">{x.due}</td>
                  <td className="num">{x.taught_due}</td>
                  <td className="small">{x.untaught_due.join("; ") || "—"}</td>
                  <td className="num">{of(x.registers, x.lessons_due)}</td>
                  <td className="num">
                    {x.periods_offered ?? "—"}
                    {x.periods_required !== null && ` of ${x.periods_required}`}
                  </td>
                  <td className={x.assessed ? "tone-good" : "tone-muted"}>{x.assessed ? "Yes" : "Not yet"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}

// --------------------------------------------------------------------------- learner profile

interface ProfileSubject {
  subject: string;
  topics_due: number;
  topics_taught: number;
  untaught: string[];
  missed: string[];
  results: { term: string; total: string; grade: string | null; parts: Record<string, string>; passed: boolean | null }[];
  coursework_set: number;
  coursework_missing: number;
  coursework_average: number | null;
}

export interface LearningProfile {
  learner_id: string;
  viewer: "staff" | "parent" | "learner";
  class_id: string | null;
  class_name: string | null;
  term_name: string | null;
  week_now: number | null;
  weeks: number | null;
  coverage: number | null;
  attendance: { opened: number; present: number; late: number; absent: number; excused: number; rate: number | null } | null;
  subjects: ProfileSubject[];
  flags: { kind: string; label: string; subject: string | null; reason: string }[];
  note: string;
}

/** The profile in a few plain lines, for the Learner 360 section. */
export function profileLines(p: LearningProfile | null | undefined): string[] {
  if (!p) return [];
  const lines: string[] = [];
  if (p.term_name) lines.push(`${p.term_name}${p.class_name ? ` · ${p.class_name}` : ""}: ${pct(p.coverage)} of the topics due taught`);
  const missed = p.subjects.reduce((n, s) => n + s.missed.length, 0);
  if (missed) lines.push(`${missed} topic${missed === 1 ? "" : "s"} taught while away`);
  if (p.attendance?.rate !== null && p.attendance?.rate !== undefined) lines.push(`Attendance ${pct(p.attendance.rate)}`);
  lines.push(p.flags.length ? `To look at: ${p.flags.map((f) => (f.subject ? `${f.label} (${f.subject})` : f.label)).join("; ")}` : "Nothing flagged");
  return lines;
}

export function LearningProfileView({ p }: { p: LearningProfile }) {
  return (
    <div className="stack">
      <p className="small muted">{p.note}</p>
      <section className="panel stack" aria-label="To look at">
        <h2>To look at</h2>
        {p.flags.length === 0 ? (
          <p className="small muted">Nothing flagged.</p>
        ) : (
          <ul className="list">
            {p.flags.map((f, i) => (
              <li key={`${f.kind}-${f.subject}-${i}`}>
                <strong>{f.label}</strong>
                {f.subject && ` · ${f.subject}`}: {f.reason}
              </li>
            ))}
          </ul>
        )}
      </section>
      <section className="panel stack" aria-label="This term">
        <h2>{p.term_name ? `${p.term_name}${p.class_name ? ` · ${p.class_name}` : ""}` : "This term"}</h2>
        <p className="small">
          {p.week_now ? `Week ${p.week_now} of ${p.weeks}. ` : ""}
          Topics due taught to the class: {pct(p.coverage)}.
          {p.attendance && ` Attendance: present ${p.attendance.present} of ${p.attendance.opened}${p.attendance.rate !== null ? ` (${pct(p.attendance.rate)})` : ""}, absent ${p.attendance.absent}.`}
        </p>
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Subject</th>
                <th className="num">Topics taught</th>
                <th>Missed while away</th>
                <th>Results</th>
                <th>Coursework</th>
              </tr>
            </thead>
            <tbody>
              {p.subjects.map((x) => (
                <tr key={x.subject}>
                  <td>{x.subject}</td>
                  <td className="num">{of(x.topics_taught, x.topics_due)}</td>
                  <td className="small">{x.missed.join("; ") || "—"}</td>
                  <td className="small">
                    {x.results.length
                      ? x.results.map((r) => `${r.term}: ${r.total}${r.grade ? ` (${r.grade})` : ""}`).join(" · ")
                      : "—"}
                  </td>
                  <td className="small">
                    {x.coursework_set ? `${x.coursework_set} set` : "—"}
                    {x.coursework_missing > 0 && <span className="tone-bad"> · {x.coursework_missing} missing</span>}
                    {x.coursework_average !== null && ` · average ${pct(x.coursework_average)}`}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}

export function LearningProfilePage() {
  const { id = "" } = useParams();
  const v = useLoad(() => api<LearningProfile>(`/v1/learners/${id}/learning-profile`), [id]);
  if (v.loading && !v.data) return <Loading what="Reading the learning profile" />;
  if (v.error) return <ErrorNote error={v.error} />;
  const p = v.data!;
  return (
    <div className="page">
      <PageHead eyebrow="Learner 360" title="Learning profile">
        <Link className="btn btn-quiet" to={p.viewer === "learner" ? "/my-record" : `/learners/${id}/record`}>
          Whole record
        </Link>
      </PageHead>
      {p.subjects.length === 0 && !p.flags.length ? <Empty title="Nothing to show yet: the learner is not in a class this term" /> : <LearningProfileView p={p} />}
    </div>
  );
}
