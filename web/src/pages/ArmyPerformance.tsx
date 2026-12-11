/**
 * The Army performance dashboard (ADR-049): every Army school, college and training institution
 * from attendance to examinations. Learner and staff attendance over the last 30 days, lectures
 * delivered in the classroom and online with their attendance (ADR-050), approved
 * results (average and pass rate), learners and teachers, by body and by school type, and the
 * schools that need attention. A school with no learners on the platform yet is "not yet
 * reporting", never a zero.
 */
import { useState } from "react";
import { Link } from "react-router";
import { api } from "../api";
import { useLoad, useSession } from "../session";
import { ErrorNote, Field, Loading, PageHead } from "../components/ui";
import { Emblem } from "../components/Emblem";
import { Score, type Status } from "./Compliance";

interface Group {
  code: string;
  name: string;
  schools: number;
  reporting: number;
  learners: number;
  teachers: number;
  attendance_rate: number | null;
  staff_attendance_rate: number | null;
  lectures: number;
  online_lectures: number;
  recorded_lectures: number;
  lecture_attendance_rate: number | null;
  results: number;
  average_score: string | null;
  pass_rate: number | null;
  attention: number;
  compliance_score: number | null;
  topic_coverage: number | null;
}

interface School {
  institution_id: string;
  name: string;
  school_type: string;
  school_type_name: string;
  body: string;
  formation: string;
  state: string;
  verification: string;
  reporting: boolean;
  demo: boolean;
  learners: number;
  teachers: number;
  learners_per_teacher: number | null;
  attendance_rate: number | null;
  staff_attendance_rate: number | null;
  lectures: number;
  online_lectures: number;
  recorded_lectures: number;
  lecture_attendance_rate: number | null;
  results: number;
  average_score: string | null;
  pass_rate: number | null;
  attention: string[];
  compliance_score: number | null;
  compliance_status: Status | null;
  topic_coverage: number | null;
}

export interface ArmyPerformance {
  as_of: string;
  service: string;
  days: number;
  total: Group;
  by_body: Group[];
  by_type: Group[];
  schools: School[];
  attention: School[];
}

const n = (v: number) => v.toLocaleString();
const pct = (v: number | null) => (v === null ? "—" : `${(v * 100).toFixed(1)}%`);

function Rate({ v, floor }: { v: number | null; floor: number }) {
  if (v === null) return <span className="muted">—</span>;
  return <span className={v < floor ? "tone-bad" : undefined}>{pct(v)}</span>;
}

function Bar({ v }: { v: number | null }) {
  return (
    <span className="perf-bar" aria-hidden="true">
      <span style={{ width: `${Math.round((v ?? 0) * 100)}%` }} />
    </span>
  );
}

function Tile({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="tile">
      <span className="tile-label">{label}</span>
      <span className="tile-value">{value}</span>
      {note && <span className="tile-note">{note}</span>}
    </div>
  );
}

function GroupTable({ title, rows, label }: { title: string; rows: Group[]; label: string }) {
  return (
    <section className="card" aria-label={title}>
      <h2>{title}</h2>
      <table className="table">
        <thead>
          <tr>
            <th>{label}</th>
            <th className="num">Schools</th>
            <th className="num">Reporting</th>
            <th className="num">Learners</th>
            <th className="num">Teachers</th>
            <th className="num">Learner attendance</th>
            <th className="num">Staff attendance</th>
            <th className="num">Lectures</th>
            <th className="num">Online</th>
            <th className="num">Lecture attendance</th>
            <th className="num">Average score</th>
            <th className="num">Pass rate</th>
            <th className="num">Curriculum</th>
            <th className="num">Need attention</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((g) => (
            <tr key={g.code}>
              <td>{g.name}</td>
              <td className="num">{n(g.schools)}</td>
              <td className="num">{n(g.reporting)}</td>
              <td className="num">{n(g.learners)}</td>
              <td className="num">{n(g.teachers)}</td>
              <td className="num">
                <Rate v={g.attendance_rate} floor={0.9} />
              </td>
              <td className="num">
                <Rate v={g.staff_attendance_rate} floor={0.9} />
              </td>
              <td className="num">{n(g.lectures)}</td>
              <td className="num">{n(g.online_lectures)}</td>
              <td className="num">
                <Rate v={g.lecture_attendance_rate} floor={0.85} />
              </td>
              <td className="num">{g.average_score ?? "—"}</td>
              <td className="num">
                <Rate v={g.pass_rate} floor={0.5} />
              </td>
              <td className="num">{g.compliance_score ?? "—"}</td>
              <td className="num">{g.attention ? <span className="tone-bad">{n(g.attention)}</span> : "0"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

export function ArmyPerformancePage() {
  const s = useSession();
  const p = useLoad(() => api<ArmyPerformance>("/v1/defence/performance"), []);
  const [body, setBody] = useState("");
  const [only, setOnly] = useState("reporting");
  if (p.loading && !p.data) return <Loading what="Loading the Army's school performance" />;
  if (p.error && !p.data) return <ErrorNote error={p.error} />;
  const d = p.data!;
  const t = d.total;
  const demo = d.schools.some((x) => x.demo);
  const shown = d.schools.filter(
    (x) =>
      (!body || x.body === body) &&
      (only === "" || (only === "reporting" ? x.reporting : only === "attention" ? x.attention.length > 0 : !x.reporting)),
  );
  return (
    <div className="page">
      <div className="army-head">
        <Emblem code={s.me?.tenant_code} size={72} className="army-emblem" />
        <PageHead eyebrow={d.service} title="Army performance dashboard">
          <span className="small muted">
            Every school from attendance to examinations · as of {new Date(d.as_of).toLocaleString()} ·{" "}
            <Link to="/army">The estate</Link>
          </span>
        </PageHead>
      </div>
      {demo && (
        <p className="note-warn">
          <strong>Includes demonstration data.</strong> The reporting schools' learners, staff, registers and results are
          made up for the demonstration; they are not real people.
        </p>
      )}
      <section className="tiles" aria-label="Headline figures">
        <Tile label="Schools reporting" value={`${n(t.reporting)} of ${n(t.schools)}`} note="Learners on the platform" />
        <Tile label="Learners" value={n(t.learners)} note={`${n(t.teachers)} teachers`} />
        <Tile label={`Learner attendance, ${d.days} days`} value={pct(t.attendance_rate)} />
        <Tile label={`Staff attendance, ${d.days} days`} value={pct(t.staff_attendance_rate)} />
        <Tile
          label={`Lectures, ${d.days} days`}
          value={n(t.lectures)}
          note={`${n(t.online_lectures)} online or hybrid · ${n(t.recorded_lectures)} recorded · ${pct(t.lecture_attendance_rate)} attended`}
        />
        <Tile label="Results approved" value={n(t.results)} note={`Average ${t.average_score ?? "—"}`} />
        <Tile label="Pass rate" value={pct(t.pass_rate)} note={`${n(t.attention)} schools need attention`} />
        <Tile
          label="Curriculum compliance"
          value={t.compliance_score === null ? "—" : String(t.compliance_score)}
          note={`${pct(t.topic_coverage)} of due topics taught · latest snapshot`}
        />
      </section>
      {d.attention.length > 0 && (
        <section className="card" aria-label="Needs attention">
          <h2>Needs attention</h2>
          <ul>
            {d.attention.map((x) => (
              <li key={x.institution_id}>
                <Link to={`/army/schools/${x.institution_id}`}>{x.name}</Link>{" "}
                <span className="muted small">({x.formation})</span>: {x.attention.join("; ")}
              </li>
            ))}
          </ul>
        </section>
      )}
      <GroupTable title="By body" label="Body" rows={d.by_body} />
      <section className="card" aria-label="Every school">
        <h2>
          Every school <span className="muted small">({n(shown.length)} shown)</span>
        </h2>
        <div className="filters">
          <Field label="Body">
            {(id) => (
              <select id={id} value={body} onChange={(e) => setBody(e.target.value)}>
                <option value="">All bodies</option>
                {d.by_body.map((b) => (
                  <option key={b.code} value={b.code}>
                    {b.name}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Field label="Show">
            {(id) => (
              <select id={id} value={only} onChange={(e) => setOnly(e.target.value)}>
                <option value="reporting">Reporting schools</option>
                <option value="attention">Needing attention</option>
                <option value="quiet">Not yet reporting</option>
                <option value="">All schools</option>
              </select>
            )}
          </Field>
        </div>
        <table className="table">
          <thead>
            <tr>
              <th>School</th>
              <th>Formation</th>
              <th className="num">Learners</th>
              <th className="num">Per teacher</th>
              <th>Learner attendance</th>
              <th className="num">Staff attendance</th>
              <th className="num">Lectures</th>
              <th className="num">Lecture attendance</th>
              <th className="num">Results</th>
              <th className="num">Average</th>
              <th className="num">Pass rate</th>
              <th className="num">Curriculum</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((x) => (
              <tr key={x.institution_id}>
                <td>
                  <Link to={`/army/schools/${x.institution_id}`}>{x.name}</Link>
                  <div className="small muted">{x.school_type_name}</div>
                </td>
                <td className="small">{x.formation}</td>
                {x.reporting ? (
                  <>
                    <td className="num">{n(x.learners)}</td>
                    <td className="num">{x.learners_per_teacher ?? "—"}</td>
                    <td style={{ whiteSpace: "nowrap" }}>
                      <Bar v={x.attendance_rate} /> <Rate v={x.attendance_rate} floor={0.9} />
                    </td>
                    <td className="num">
                      <Rate v={x.staff_attendance_rate} floor={0.9} />
                    </td>
                    <td className="num">
                      {n(x.lectures)}
                      {x.online_lectures > 0 && <div className="small muted">{n(x.online_lectures)} online</div>}
                    </td>
                    <td className="num">
                      <Rate v={x.lecture_attendance_rate} floor={0.85} />
                    </td>
                    <td className="num">{n(x.results)}</td>
                    <td className="num">{x.average_score ?? "—"}</td>
                    <td className="num">
                      <Rate v={x.pass_rate} floor={0.5} />
                    </td>
                    <td className="num">
                      {x.compliance_status ? <Score score={x.compliance_score} status={x.compliance_status} /> : "—"}
                    </td>
                  </>
                ) : (
                  <td colSpan={10} className="muted small">
                    Not yet reporting: no learners on the platform yet
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </section>
      <GroupTable title="By school type" label="School type" rows={d.by_type} />
    </div>
  );
}
