/**
 * Learner 360 (ADR-046): one record of a learner, put together from every part of the platform
 * as the viewer may see it. Staff open it from the learner page; parents for each child; a
 * student sees their own on My record, with how the portal found it.
 */
import { Link, useParams } from "react-router";
import { api } from "../api";
import { useLoad } from "../session";
import { Dl, Empty, ErrorNote, Loading, PageHead } from "../components/ui";
import { date } from "../format";
import { profileLines, type LearningProfile } from "./Compliance";

interface Step {
  label: string;
  found: string | null;
}
interface RecordLink {
  learner_id: string | null;
  steps: Step[];
  reason: string | null;
}
interface Guardian {
  name: string;
  relationship: string;
  parental_responsibility: boolean;
  phone: string | null;
  has_account: boolean;
}
interface Section {
  key: string;
  title: string;
  source: string;
  status: "shown" | "empty" | "restricted";
  note: string | null;
  data: unknown;
}
export interface LearnerRecord {
  viewer: "staff" | "parent" | "learner";
  profile: {
    learner_id: string;
    name: string;
    learner_number: string;
    sex: string;
    date_of_birth: string | null;
    status: string;
    school: string | null;
    class_name: string | null;
    year: string | null;
    guardians: Guardian[];
    student_login: string | null;
    demo: boolean;
  };
  sections: Section[];
  completeness: { label: string; ok: boolean; action: string | null }[];
}

type Obj = Record<string, unknown>;
const arr = (x: unknown): Obj[] => (Array.isArray(x) ? (x as Obj[]) : []);
const str = (x: unknown): string => (x === null || x === undefined ? "" : String(x));
const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

/** A section's data in a few plain lines, whichever module it came from. */
export function summary(key: string, data: unknown): string[] {
  const d = (data ?? {}) as Obj;
  switch (key) {
    case "enrolments":
      return arr(data).map((e) => `${str(e.institution_name)} · ${str(e.year_name)}${e.class_name ? ` ${str(e.class_name)}` : ""} · ${str(e.status)} from ${date(str(e.valid_from))}${e.valid_to ? ` to ${date(str(e.valid_to))}` : ""}`);
    case "learning": {
      const a = (d.attendance ?? null) as Obj | null;
      const lines = [];
      if (d.term) lines.push(`${str(d.term)}${d.class_name ? ` · ${str(d.class_name)}` : ""}`);
      if (a) lines.push(`Attendance: present ${str(a.present)} of ${str(a.opened)}${typeof a.rate === "number" ? ` (${Math.round(a.rate * 100)}%)` : ""}, absent ${str(a.absent)}`);
      lines.push(plural(arr(d.subjects).length, "subject"));
      lines.push(plural(arr(d.report_cards).length, "report card"));
      for (const x of arr(d.external_exams)) lines.push(`${str(x.body_code)} ${str(x.exam_name)} ${str(x.year)}: ${str(x.result_status)}`);
      return lines;
    }
    case "learning_profile":
      return profileLines(data as LearningProfile);
    case "transcripts":
      return arr(data).map((t) => `${str(t.reference)} · ${str(t.purpose)} · issued ${date(str(t.issued_on))}`);
    case "certificates":
      return arr(data).map((c) => `${str(c.award)} · ${str(c.certificate_no)} · issued ${date(str(c.issued_on))}${c.status === "valid" ? "" : ` · ${str(c.status)}`}`);
    case "entrance":
      return arr(data).map((r) => `${str(r.exam)} · ${str(r.number)} · ${r.placed_at ? `placed at ${str(r.placed_at)}` : r.published ? str(r.outcome).replace(/_/g, " ") : "results not out"}`);
    case "transfers":
      return arr(data).map((r) => `Record sealed ${date(str(r.compiled_at).slice(0, 10))}${r.intact ? "" : " · does not match its seal"}`);
    case "lessons":
      return [`${plural(arr(d.items).length, "lesson")} published${d.term ? ` in ${str(d.term)}` : ""}`];
    case "behaviour": {
      const views = Array.isArray(data) ? arr(data) : [d];
      return views.flatMap((v) => {
        const t = (v.totals ?? {}) as Obj;
        return [`${str(t.positive)} positive and ${str(t.negative)} negative points (last 30 days: +${str(t.positive_30_days)}, −${str(t.negative_30_days)})`, plural(arr(v.sanctions).length, "sanction")];
      });
    }
    case "send":
      return arr(data).map((v) => `${str(v.stage).replace(/_/g, " ")} · ${v.plan ? "a support plan" : "no plan"} · ${plural(arr(v.adjustments).length, "adjustment")}`);
    case "fees": {
      const naira = (k: string) => `₦${(Number(d[k] ?? 0) / 100).toLocaleString("en-NG")}`;
      return [`Invoiced ${naira("invoiced_minor")} · paid ${naira("paid_minor")} · balance ${naira("balance_minor")}`];
    }
    case "activity":
      return arr(data).slice(0, 8).map((h) => `${date(str(h.on))}: ${str(h.text)}`);
    default:
      return [];
  }
}

function RecordView({ rec }: { rec: LearnerRecord }) {
  const p = rec.profile;
  return (
    <div className="stack">
      <section className="panel stack" aria-label="Who">
        <Dl
          rows={[
            ["Learner number", p.learner_number],
            ["Born", p.date_of_birth ? date(p.date_of_birth) : "Not recorded"],
            ["Now", p.school ? `${p.school} · ${p.year ?? ""}${p.class_name ? ` ${p.class_name}` : ""}` : "Not enrolled"],
            ["Status", p.status],
            ...(p.student_login ? ([["Own account", p.student_login]] as [string, string][]) : []),
          ]}
        />
        <h2>Parents and guardians</h2>
        <ul className="list">
          {p.guardians.map((g) => (
            <li key={`${g.name}-${g.relationship}`}>
              {g.name} · {g.relationship}
              {g.parental_responsibility && " · parental responsibility"}
              {g.phone && ` · ${g.phone}`}
              {g.has_account && " · has an account"}
            </li>
          ))}
        </ul>
      </section>
      {rec.completeness.length > 0 && (
        <section className="panel stack" aria-label="Is the record complete">
          <h2>Is the record complete?</h2>
          <ul className="list">
            {rec.completeness.map((c) => (
              <li key={c.label} className={c.ok ? "tone-good" : "tone-bad"}>
                {c.ok ? "✓" : "✗"} {c.label}
                {!c.ok && c.action && <span className="muted"> · {c.action}</span>}
              </li>
            ))}
          </ul>
        </section>
      )}
      <div className="grid-2">
        {rec.sections.map((x) => (
          <section key={x.key} className="card stack" aria-label={x.title}>
            <h2>{x.title}</h2>
            {x.status === "restricted" && <p className="small muted">🔒 {x.note}</p>}
            {x.status === "empty" && <p className="small muted">Nothing yet.</p>}
            {x.status === "shown" && (
              <ul className="list small">
                {summary(x.key, x.data).map((line, i) => (
                  <li key={i}>{line}</li>
                ))}
              </ul>
            )}
            {x.key === "learning_profile" && x.status === "shown" && (
              <Link className="small" to={`/learners/${rec.profile.learner_id}/learning-profile`}>
                Open the learning profile
              </Link>
            )}
            <span className="small muted">From {x.source}</span>
          </section>
        ))}
      </div>
    </div>
  );
}

export function LearnerRecordPage() {
  const { id = "" } = useParams();
  const v = useLoad(() => api<LearnerRecord>(`/v1/learners/${id}/record`), [id]);
  if (v.loading && !v.data) return <Loading />;
  if (v.error) return <ErrorNote error={v.error} />;
  const rec = v.data!;
  return (
    <div className="page">
      <PageHead eyebrow="Learner 360" title={rec.profile.name}>
        {rec.viewer === "staff" && (
          <Link className="btn btn-quiet" to={`/learners/${id}`}>
            Learner page
          </Link>
        )}
      </PageHead>
      <p className="small muted">Everything held about this learner across the platform, as you may see it. Each part is read from where it is kept; nothing is copied.</p>
      <RecordView rec={rec} />
    </div>
  );
}

export function MyRecordPage() {
  const v = useLoad(() => api<{ link: RecordLink; record: LearnerRecord | null }>("/v1/me/record"), []);
  if (v.loading && !v.data) return <Loading />;
  if (v.error) return <ErrorNote error={v.error} />;
  const { link, record } = v.data!;
  return (
    <div className="page">
      <PageHead eyebrow="Learner 360" title="My record" />
      <details className="card" open={!record}>
        <summary>How we found your record</summary>
        <ol className="stack small">
          {link.steps.map((st) => (
            <li key={st.label}>
              <strong>{st.label}:</strong> {st.found ?? <span className="tone-bad">not found</span>}
            </li>
          ))}
        </ol>
        <p className="small muted">Your account belongs to a person; your learner record is the one for that person. The school links them when it gives you your account.</p>
      </details>
      {!record && <Empty title={`No record is shown: ${link.reason ?? ""}`} />}
      {record && <RecordView rec={record} />}
    </div>
  );
}
