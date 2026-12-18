/**
 * The learner portal and transfer records (ADR-039): a student's own learning, the lessons published
 * from plans the head approved (for students and parents), the record sealed when a transfer is
 * accepted, and installing the app on a phone.
 */
import { useEffect, useState } from "react";
import { Link, useParams } from "react-router";
import { api } from "../api";
import { useLoad } from "../session";
import { Button, Dl, Empty, ErrorNote, Loading, PageHead } from "../components/ui";
import { ChildExams } from "./ExternalExams";
import type { Items } from "../types";
import { date, dateTime } from "../format";
import { AttendanceOverview } from "./AttendanceOffice";

export interface LessonNote {
  plan_id: string;
  offering_id: string;
  subject: string;
  topic: string;
  outcomes: string | null;
  term_no: number;
  week_no: number;
  objectives: string;
  resources: string | null;
  teacher: string | null;
  approved_at: string | null;
}

export interface Attendance {
  opened: number;
  present: number;
  late: number;
  absent: number;
  excused: number;
  rate: number | null;
}

interface Paper {
  id: string;
  subject: string;
  starts_at: string;
  ends_at: string;
  room: string | null;
}

interface MyLearning {
  learner_id: string;
  name: string;
  learner_number: string;
  school: string | null;
  class_name: string | null;
  year: string | null;
  term: string | null;
  attendance: Attendance | null;
  subjects: { offering_id: string; code: string; name: string; kind: string; teachers: string[] }[];
  exam_timetable: Paper[];
  report_cards: { id: string; term: string; session: string; published_at: string }[];
}

interface RecordContent {
  learner: { learner_number: string; name: string; sex: string; date_of_birth: string | null; first_enrolled_on: string | null };
  from_school: { name: string; code: string };
  to_school: { name: string; code: string };
  transfer: { year: string; effective_on: string; reason: string; handover_note: string | null };
  guardians: { name: string; relationship: string; parental_responsibility: boolean; court_order: boolean }[];
  enrolments: { session: string; year: string; admission_number: string | null; from: string; to: string | null; status: string }[];
  attendance: (Attendance & { session: string; term: string })[];
  report_cards: {
    term: string;
    session: string;
    version: number;
    content_sha256: string;
    content: { summary?: { average: string | null; position: string | null; out_of: number }; subjects?: { code: string; subject: string; total: string | null; grade: string | null }[] };
  }[];
  subjects: { code: string; name: string; kind: string }[];
  external_exams: { series_id: string; body_code: string; exam_name: string; year: number; sitting: string; result_status: string; summary: string | null }[];
}

export interface TransferRecord {
  id: string;
  transfer_id: string;
  learner_id: string;
  compiled_at: string;
  content_sha256: string;
  intact: boolean;
  content: RecordContent;
}

/** Who is signed in as family: parents and students see the portal, not the school's screens. */
export function family(grants: { role: string }[]): { familyOnly: boolean; parent: boolean; student: boolean } {
  const familyOnly = grants.length > 0 && grants.every((g) => g.role === "PAR" || g.role === "STU");
  return { familyOnly, parent: grants.some((g) => g.role === "PAR"), student: grants.some((g) => g.role === "STU") };
}

/** Notes by week, in order: week 2's lessons, then week 4's … */
export function byWeek(notes: LessonNote[]): [number, LessonNote[]][] {
  const weeks = new Map<number, LessonNote[]>();
  for (const n of notes) weeks.set(n.week_no, [...(weeks.get(n.week_no) ?? []), n]);
  return [...weeks.entries()].sort((a, b) => a[0] - b[0]);
}

export function attendanceText(a: Attendance | null): string {
  if (!a || !a.opened) return "No registers taken yet this term.";
  const rate = a.rate === null ? "" : ` (${Math.round(a.rate * 100)}%)`;
  return `Present ${a.present} of ${a.opened} times${rate}; absent ${a.absent}, late ${a.late}, excused ${a.excused}.`;
}

/** Lessons this term from plans the head approved: what each is about and what to bring. */
export function LessonNotes({ learnerId, name }: { learnerId: string; name?: string }) {
  const d = useLoad(() => api<{ term: string | null; items: LessonNote[] }>(`/v1/learners/${learnerId}/lesson-notes`), [learnerId]);
  if (d.error) return <ErrorNote error={d.error} />;
  if (!d.data) return null;
  return (
    <section className="stack" aria-label={name ? `Lessons for ${name}` : "Lessons this term"}>
      <h3 className="small">Lessons this term{d.data.term ? ` (${d.data.term})` : ""}</h3>
      {!d.data.items.length && <p className="small muted">No lessons published yet.</p>}
      {byWeek(d.data.items).map(([week, notes]) => (
        <details key={week} className="lesson-week">
          <summary>
            Week {week}: {notes.map((n) => n.subject).filter((x, i, a) => a.indexOf(x) === i).join(", ")}
          </summary>
          <ul className="plain">
            {notes.map((n) => (
              <li key={n.plan_id} className="lesson-note">
                <strong>
                  {n.subject}: {n.topic}
                </strong>
                {n.teacher && <span className="small muted"> · {n.teacher}</span>}
                <p className="small">{n.objectives}</p>
                {n.outcomes && <p className="small muted">By the end: {n.outcomes}</p>}
                {n.resources && <p className="small">Bring or read: {n.resources}</p>}
              </li>
            ))}
          </ul>
        </details>
      ))}
    </section>
  );
}

/** Links to the records sealed when this learner moved school. */
export function TransferRecords({ learnerId }: { learnerId: string }) {
  const d = useLoad(() => api<Items<TransferRecord>>(`/v1/learners/${learnerId}/transfer-records`), [learnerId]);
  if (!d.data?.items.length) return null;
  return (
    <section className="stack" aria-label="Transfer records">
      <h3 className="small">Transfer records</h3>
      <ul className="plain">
        {d.data.items.map((r) => (
          <li key={r.id}>
            <Link to={`/transfer-records/${r.transfer_id}`}>
              {r.content.from_school.name} → {r.content.to_school.name}
            </Link>{" "}
            <span className="small muted">sealed {date(r.compiled_at)}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** The record as the sending school held it when the receiving school accepted the learner. */
export function TransferRecordPage() {
  const { id = "" } = useParams();
  const d = useLoad(() => api<TransferRecord>(`/v1/transfers/${id}/record`), [id]);
  if (d.loading && !d.data) return <Loading />;
  if (d.error) return <ErrorNote error={d.error} />;
  const r = d.data!;
  const c = r.content;
  return (
    <div className="page">
      <PageHead eyebrow="Transfer record" title={c.learner.name}>
        <Button kind="secondary" className="no-print" onClick={() => window.print()}>
          Print
        </Button>
      </PageHead>
      <p className={r.intact ? "small good" : "small bad"} role="note">
        {r.intact ? "Sealed" : "Altered since it was sealed"} on {dateTime(r.compiled_at)} · SHA-256 <span className="mono">{r.content_sha256.slice(0, 16)}…</span>
      </p>
      <div className="two">
        <section className="panel">
          <h2>The move</h2>
          <Dl
            rows={[
              ["From", `${c.from_school.name} (${c.from_school.code})`],
              ["To", `${c.to_school.name} (${c.to_school.code})`],
              ["Year", c.transfer.year],
              ["Moves on", date(c.transfer.effective_on)],
              ["Reason", c.transfer.reason],
            ]}
          />
          {c.transfer.handover_note && (
            <div className="handover">
              <strong>From the sending school</strong>
              <p>{c.transfer.handover_note}</p>
            </div>
          )}
        </section>
        <section className="panel">
          <h2>Learner</h2>
          <Dl
            rows={[
              ["Learner number", <span className="mono">{c.learner.learner_number}</span>],
              ["Born", date(c.learner.date_of_birth)],
              ["First enrolled", date(c.learner.first_enrolled_on)],
              ["Parents and guardians", c.guardians.map((g) => `${g.name} (${g.relationship})`).join("; ") || "—"],
            ]}
          />
        </section>
      </div>
      <section className="panel">
        <h2>At {c.from_school.name}</h2>
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Session</th>
                <th>Year</th>
                <th>Admission no.</th>
                <th>From</th>
              </tr>
            </thead>
            <tbody>
              {c.enrolments.map((e) => (
                <tr key={`${e.session}${e.from}`}>
                  <td>{e.session}</td>
                  <td>{e.year}</td>
                  <td>{e.admission_number ?? "—"}</td>
                  <td>{date(e.from)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <h3>Attendance</h3>
        {!c.attendance.length && <p className="small muted">No registers were taken.</p>}
        <ul className="plain">
          {c.attendance.map((a) => (
            <li key={`${a.session}${a.term}`}>
              {a.term}, {a.session}: {attendanceText(a)}
            </li>
          ))}
        </ul>
        {c.subjects.length > 0 && (
          <>
            <h3>Subjects registered</h3>
            <p>{c.subjects.map((x) => x.name).join(", ")}</p>
          </>
        )}
      </section>
      <section className="panel">
        <h2>Report cards</h2>
        {!c.report_cards.length && <p className="small muted">None published.</p>}
        {c.report_cards.map((card) => (
          <div key={card.content_sha256} className="stack">
            <h3>
              {card.term}, {card.session}
              {card.content.summary?.average && <span className="small muted"> · average {card.content.summary.average}</span>}
            </h3>
            <ul className="plain small">
              {(card.content.subjects ?? []).map((x) => (
                <li key={x.code}>
                  {x.subject}: {x.total ?? "—"} {x.grade && <strong>{x.grade}</strong>}
                </li>
              ))}
            </ul>
          </div>
        ))}
        {c.external_exams.length > 0 && (
          <>
            <h2>External examinations</h2>
            <ul className="plain">
              {c.external_exams.map((x) => (
                <li key={x.series_id}>
                  {x.body_code} {x.exam_name}, {x.sitting} {x.year}: {x.summary ?? x.result_status}
                </li>
              ))}
            </ul>
          </>
        )}
      </section>
    </div>
  );
}

interface InstallEvent extends Event {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: string }>;
}

/** "Install the app": offered when the browser can install it and it is not installed yet. */
export function InstallApp() {
  const [ask, setAsk] = useState<InstallEvent | null>(null);
  useEffect(() => {
    const keep = (e: Event) => {
      e.preventDefault();
      setAsk(e as InstallEvent);
    };
    const done = () => setAsk(null);
    window.addEventListener("beforeinstallprompt", keep);
    window.addEventListener("appinstalled", done);
    return () => {
      window.removeEventListener("beforeinstallprompt", keep);
      window.removeEventListener("appinstalled", done);
    };
  }, []);
  if (!ask) return null;
  return (
    <Button
      kind="secondary"
      onClick={() => {
        void ask.prompt().then(() => setAsk(null));
      }}
    >
      Install the app
    </Button>
  );
}

/** A student's own learning (JSS 1 and above). */
export function MyLearningPage() {
  const d = useLoad(() => api<MyLearning>("/v1/me/learning"), []);
  if (d.loading && !d.data) return <Loading />;
  if (d.error) return <ErrorNote error={d.error} />;
  const m = d.data!;
  const first = m.name.split(" ")[0]!;
  return (
    <div className="page">
      <PageHead eyebrow={m.learner_number} title="My learning">
        <InstallApp />
      </PageHead>
      <p>
        {m.class_name ?? "Not in a class"}
        {m.school && ` · ${m.school}`}
        {m.term && ` · ${m.term}`}
      </p>
      <div className="two">
        <section className="panel stack">
          <h2>Attendance</h2>
          <p>{attendanceText(m.attendance)}</p>
          <h2>Report cards</h2>
          {!m.report_cards.length && <p className="small muted">None published yet.</p>}
          <ul className="plain">
            {m.report_cards.map((c) => (
              <li key={c.id}>
                <Link to={`/report-cards/${c.id}`}>
                  {c.term}, {c.session}
                </Link>
              </li>
            ))}
          </ul>
          <ChildExams learnerId={m.learner_id} name={first} />
          <TransferRecords learnerId={m.learner_id} />
        </section>
        <section className="panel stack">
          <h2>My subjects</h2>
          {!m.subjects.length && <Empty title="No subjects yet">Your school places you in a class.</Empty>}
          <ul className="plain">
            {m.subjects.map((x) => (
              <li key={x.offering_id}>
                <strong>{x.name}</strong>
                {x.kind !== "core" && <span className="badge">{x.kind}</span>}
                <span className="small muted"> {x.teachers.join(", ")}</span>
              </li>
            ))}
          </ul>
          {m.exam_timetable.length > 0 && (
            <>
              <h2>Examinations this term</h2>
              <ul className="plain">
                {m.exam_timetable.map((p) => (
                  <li key={p.id}>
                    {dateTime(p.starts_at)}: <strong>{p.subject}</strong>
                    {p.room && <span className="small muted"> · {p.room}</span>}
                  </li>
                ))}
              </ul>
            </>
          )}
        </section>
      </div>
      <AttendanceOverview learnerId={m.learner_id} />
      <section className="panel">
        <LessonNotes learnerId={m.learner_id} />
      </section>
    </div>
  );
}
