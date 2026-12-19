/**
 * The learning system (ADR-048) and lectures from the classroom to online (ADR-050).
 *
 * - Courses: a teacher's subjects (opened or not), a learner's courses, a parent's children's;
 *   with the lectures live now and in the next days.
 * - A course: its lectures, resources and assignments. The subject's teacher schedules lectures
 *   (classroom, online or hybrid), adds resources and drafts assignments.
 * - A lecture: the teacher starts it, marks who is in the room and ends it with its recording; a
 *   learner joins online, which records their attendance and only then gives the link; a parent
 *   sees whether their child attended.
 * - An assignment: the teacher sets it, grades the work (by score or rubric) and releases the
 *   grades; a learner hands in work, a new version each time.
 * - The gradebook: every learner against every assignment.
 * - Posting to the result sheet: from an assignment or the gradebook, what each learner's released
 *   grade would write to the term's sheet (scaled to the part's maximum), the sheet's rules, and
 *   after posting, who was posted and who was skipped and why.
 *
 * Rubrics are built on their own screen (Rubrics.tsx).
 */
import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { api, download, saveBlob } from "../api";
import { useLoad } from "../session";
import { bytes, dateTime, words } from "../format";
import { Button, Dl, Empty, ErrorNote, Field, Loading, PageHead, useAction } from "../components/ui";

// --------------------------------------------------------------------------- types

interface CourseCard {
  offering_id: string;
  course_id: string | null;
  title: string;
  subject: string;
  class_name: string | null;
  year_code: string;
  open_assignments: number;
  learners: string[];
}

interface Resource {
  id: string;
  kind: string;
  title: string;
  note: string | null;
  url: string | null;
  filename: string | null;
  size: number | null;
  scan_status: string | null;
  published: boolean;
}

interface Mine {
  learner_id: string;
  name: string;
  status?: string;
  score?: string | null;
  attended?: boolean;
  mode?: string | null;
}

interface AssignmentCard {
  id: string;
  title: string;
  due_at: string;
  status: string;
  max_score: string;
  component: string | null;
  submitted: number;
  graded: number;
  mine: Mine[];
}

interface Course {
  id: string;
  offering_id: string;
  institution_id: string;
  title: string;
  description: string | null;
  subject: string;
  class_name: string | null;
  year_code: string;
  role: string;
  learners: number;
  resources: Resource[];
  assignments: AssignmentCard[];
  terms?: Term[]; // where grades can be posted (staff)
}

export interface Term {
  id: string;
  name: string;
  parts: { code: string; name: string; max_score: number }[];
}

interface RegisterLine {
  learner_id: string;
  name: string;
  mode: string | null;
  joined_at: string | null;
  left_at: string | null;
  minutes: number | null;
}

export interface Lecture {
  id: string;
  course_id: string;
  course_title: string;
  title: string;
  note: string | null;
  delivery: string;
  starts_at: string;
  ends_at: string;
  room: string | null;
  provider: string | null;
  join_url: string | null;
  status: string;
  started_at: string | null;
  ended_at: string | null;
  recording_url: string | null;
  cancel_reason: string | null;
  role: string;
  can_join: boolean;
  expected: number;
  attended: number;
  online: number;
  mine: Mine[];
  register: RegisterLine[];
}

interface Level {
  label: string;
  points: string;
  descriptor?: string;
}

interface Rubric {
  id: string;
  title: string;
  max_points: string;
  criteria: { id: string; title: string; levels: Level[] }[];
}

interface Submission {
  id: string;
  version_no: number;
  submitted_at: string;
  text: string | null;
  files: { filename: string; size: number; scan_status: string }[];
  status: string;
}

interface Grade {
  score: string;
  out_of: string;
  percent: string;
  rubric_scores: { criterion: string; label: string; points: string }[];
  feedback: string | null;
  status: string;
  released_at: string | null;
  posted_at?: string | null;
  posted_score?: string | null;
}

interface Work {
  learner_id: string;
  name: string;
  status: string;
  submissions: Submission[];
  grade: Grade | null;
}

interface Assignment {
  id: string;
  course_id: string;
  course_title: string;
  title: string;
  instructions: string;
  due_at: string;
  late_policy: string;
  max_score: string;
  status: string;
  term_id: string | null;
  component: string | null;
  component_max: number | null;
  rubric: Rubric | null;
  role: string;
  open: boolean;
  work: Work[];
  time_limit_minutes: number | null;
}

interface Gradebook {
  course_id: string;
  title: string;
  assignments: { id: string; title: string; due_at: string; max_score: string; status: string; component: string | null; term_id: string | null }[];
  rows: {
    learner_id: string;
    name: string;
    cells: Record<string, { status: string; score: string | null; released: boolean; posted: boolean }>;
    average_percent: string | null;
    missing: number;
  }[];
}

// --------------------------------------------------------------------------- helpers

const TONE: Record<string, string> = {
  live: "tone-good",
  scheduled: "tone-info",
  ended: "tone-muted",
  cancelled: "tone-bad",
  draft: "tone-warn",
  set: "tone-good",
  closed: "tone-muted",
  submitted: "tone-info",
  late: "tone-warn",
  resubmit: "tone-warn",
  graded: "tone-good",
  not_submitted: "tone-muted",
  released: "tone-good",
  ready: "tone-info",
  posted: "tone-good",
  skipped: "tone-muted",
};

/** 17.00 → 17, 12.50 → 12.5: scores as a teacher writes them. */
const sc = (v: string | null | undefined) => (v == null ? "" : v.includes(".") ? v.replace(/\.?0+$/, "") : v);

function Tag({ v }: { v: string }) {
  return <span className={`status ${TONE[v] ?? "tone-muted"}`}>{v === "set" ? "Set" : words(v)}</span>;
}

const DELIVERY: Record<string, string> = {
  classroom: "In the classroom",
  online: "Online",
  hybrid: "Classroom and online",
};

const PROVIDER: Record<string, string> = {
  platform: "The school's video room",
  zoom: "Zoom",
  teams: "Microsoft Teams",
  meet: "Google Meet",
  other: "Another service",
};

/** A datetime-local value to an ISO time with its zone, so the API stores the right moment. */
const iso = (local: string) => new Date(local).toISOString();

function localIn(minutes: number): string {
  const d = new Date(Date.now() + minutes * 60_000);
  d.setSeconds(0, 0);
  const off = d.getTimezoneOffset() * 60_000;
  return new Date(d.getTime() - off).toISOString().slice(0, 16);
}

function when(l: { starts_at: string; ends_at: string }) {
  const end = dateTime(l.ends_at);
  return `${dateTime(l.starts_at)} to ${end.slice(end.lastIndexOf(" ") + 1)}`;
}

function attendance(l: Lecture) {
  if (l.status === "scheduled" || l.status === "cancelled") return "—";
  return `${l.attended} of ${l.expected}${l.online ? ` · ${l.online} online` : ""}`;
}

// --------------------------------------------------------------------------- the result sheet

/** The parts of each term's result sheet an assignment can count towards, as choices. */
export function sheetChoices(terms: Term[] | undefined): { value: string; label: string }[] {
  return (terms ?? []).flatMap((t) =>
    t.parts.map((p) => ({ value: `${t.id}|${p.code}`, label: `${t.name}: ${p.name} (${p.code}, out of ${p.max_score})` })),
  );
}

/** A choice from `sheetChoices` back to the term and part the API takes. */
export function splitChoice(v: string): { term_id: string | null; component: string | null } {
  const [term_id, component] = v ? v.split("|") : [];
  return { term_id: term_id || null, component: component || null };
}

export interface PostingLine {
  learner_id: string;
  name: string;
  score: string | null;
  grade_status: string | null;
  to_post: string | null;
  on_sheet: string | null;
  outcome: "ready" | "posted" | "skipped";
  reason: string | null;
}

export interface Posting {
  assignment_id: string;
  term_id: string;
  term_name: string;
  component: string;
  component_name: string;
  component_max: number;
  out_of: string;
  sheet_status: string;
  pass_mark: number;
  parts: { code: string; name: string; max_score: number }[];
  can_post: boolean;
  ready: number;
  lines: PostingLine[];
}

export const SHEET_STATE: Record<string, string> = {
  open: "Open: it takes scores",
  submitted: "Submitted to the head: it takes no scores until the head returns it",
  approved: "Approved: it takes no scores unless the head reopens it",
};

/** "2 posted · 1 ready · 1 skipped": the outcome of posting, learner by learner. */
export function postingSummary(lines: Pick<PostingLine, "outcome">[]): string {
  const n = (o: string) => lines.filter((l) => l.outcome === o).length;
  const parts = [`${n("posted")} posted`, `${n("ready")} ready`, `${n("skipped")} skipped`];
  return parts.filter((p) => !p.startsWith("0 ")).join(" · ") || "No learners";
}

/** Why a learner is skipped, or what their score replaces on the sheet. */
export function postingDetail(l: PostingLine): string {
  if (l.outcome === "skipped") return l.reason ?? "";
  if (l.outcome === "ready" && l.on_sheet != null && l.on_sheet !== l.to_post) return `replaces ${sc(l.on_sheet)}`;
  return "";
}

function PostToSheet({ assignmentId, posted }: { assignmentId: string; posted?: () => void }) {
  const p = useLoad(() => api<Posting>(`/v1/lms/assignments/${assignmentId}/posting`), [assignmentId]);
  const [result, setResult] = useState("");
  const go = useAction(
    () => api(`/v1/lms/assignments/${assignmentId}/post`, { json: {} }),
    () => {
      setResult("Posted to the result sheet.");
      p.reload();
      posted?.();
    },
  );
  if (p.loading && !p.data) return <Loading what="Reading the result sheet" />;
  if (p.error && !p.data) return <ErrorNote error={p.error} />;
  const d = p.data!;
  const open = d.sheet_status === "open";
  return (
    <div className="stack">
      <Dl
        rows={[
          ["Term", d.term_name],
          ["Part of the sheet", `${d.component_name} (${d.component}), out of ${d.component_max}`],
          ["Scaled", `Each grade out of ${sc(d.out_of)} becomes a score out of ${d.component_max}`],
          ["The sheet", SHEET_STATE[d.sheet_status] ?? words(d.sheet_status)],
          ["Its parts", d.parts.map((x) => `${x.name} (${x.code}) out of ${x.max_score}`).join(" · ")],
          ["Pass mark", `${d.pass_mark} of the total`],
        ]}
      />
      <p className="small muted">
        Only released grades are posted, once each. A score posted here is changed on the result sheet afterwards, not here; the head still approves the sheet.
      </p>
      <div className="table-wrap">
        <table className="table">
          <caption className="sr-only">What posting writes to the {d.term_name} sheet, learner by learner</caption>
          <thead>
            <tr>
              <th scope="col">Learner</th>
              <th scope="col" className="num">
                Grade / {sc(d.out_of)}
              </th>
              <th scope="col" className="num">
                Score / {d.component_max}
              </th>
              <th scope="col" className="num">
                On the sheet now
              </th>
              <th scope="col">Outcome</th>
            </tr>
          </thead>
          <tbody>
            {d.lines.map((l) => (
              <tr key={l.learner_id}>
                <th scope="row">{l.name}</th>
                <td className="num">
                  {l.score != null ? sc(l.score) : "—"}
                  {l.grade_status === "draft" && <div className="small muted">not released</div>}
                </td>
                <td className="num">{l.to_post != null && l.outcome !== "skipped" ? sc(l.to_post) : "—"}</td>
                <td className="num">{l.on_sheet != null ? sc(l.on_sheet) : "—"}</td>
                <td>
                  <Tag v={l.outcome} /> <span className="small">{postingDetail(l)}</span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div role="status" aria-live="polite" className="small">
        {result && (
          <p className="note-info">
            {result} {postingSummary(d.lines)}.
          </p>
        )}
      </div>
      {d.ready > 0 && !open && (
        <p className="note-warn">
          The {d.term_name} sheet is {d.sheet_status}: {d.ready} grade{d.ready === 1 ? "" : "s"} wait until the head returns it.
        </p>
      )}
      <ErrorNote error={go.error} />
      {d.can_post && d.ready > 0 && open && (
        <div>
          <Button busy={go.busy} onClick={() => go.run()}>
            Post {d.ready} grade{d.ready === 1 ? "" : "s"} to the result sheet
          </Button>
        </div>
      )}
      {d.ready === 0 && !result && <p className="small muted">{postingSummary(d.lines)}. Nothing is waiting to be posted.</p>}
    </div>
  );
}

// --------------------------------------------------------------------------- courses

export function CoursesPage() {
  const nav = useNavigate();
  const c = useLoad(() => api<{ items: CourseCard[] }>("/v1/lms/courses"), []);
  const l = useLoad(() => api<{ items: Lecture[] }>("/v1/lms/lectures"), []);
  const open = useAction(
    (x: CourseCard) =>
      api<Course>("/v1/lms/courses", { json: { offering_id: x.offering_id, title: x.title } }),
    (r) => nav(`/courses/${r.id}`),
  );
  if (c.loading && !c.data) return <Loading what="Loading your courses" />;
  if (c.error && !c.data) return <ErrorNote error={c.error} />;
  const items = c.data!.items;
  const lectures = l.data?.items ?? [];
  return (
    <div className="page">
      <PageHead eyebrow="Learning" title="Courses" />
      <section className="card" aria-label="Lectures now and next">
        <h2>Lectures now and in the next 7 days</h2>
        {lectures.length === 0 ? (
          <Empty title="No lectures coming up">A lecture appears here when its teacher schedules it.</Empty>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>Lecture</th>
                <th>Course</th>
                <th>When</th>
                <th>Where</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {lectures.map((x) => (
                <tr key={x.id}>
                  <td>
                    <Link to={`/lectures/${x.id}`}>{x.title}</Link>
                  </td>
                  <td className="small">{x.course_title}</td>
                  <td className="small">{when(x)}</td>
                  <td className="small">
                    {DELIVERY[x.delivery]}
                    {x.room && <div className="muted">{x.room}</div>}
                  </td>
                  <td>
                    <Tag v={x.status} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
      <section className="card" aria-label="My courses">
        <h2>My courses</h2>
        <ErrorNote error={open.error} />
        {items.length === 0 ? (
          <Empty title="No courses yet">Courses come from the subjects you teach or take.</Empty>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>Course</th>
                <th>Class</th>
                <th className="num">Open assignments</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {items.map((x) => (
                <tr key={x.offering_id}>
                  <td>
                    {x.course_id ? <Link to={`/courses/${x.course_id}`}>{x.title}</Link> : x.title}
                    {x.learners.length > 0 && <div className="small muted">For {x.learners.join(", ")}</div>}
                  </td>
                  <td className="small">
                    {x.class_name ?? "—"} · {x.year_code}
                  </td>
                  <td className="num">{x.open_assignments}</td>
                  <td>
                    {!x.course_id && (
                      <Button kind="secondary" busy={open.busy} onClick={() => open.run(x)}>
                        Open the course
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}

// --------------------------------------------------------------------------- a course

function ScheduleLecture({ courseId, done }: { courseId: string; done: () => void }) {
  const [title, setTitle] = useState("");
  const [start, setStart] = useState(localIn(60));
  const [end, setEnd] = useState(localIn(120));
  const [delivery, setDelivery] = useState("hybrid");
  const [room, setRoom] = useState("");
  const [provider, setProvider] = useState("platform");
  const [link, setLink] = useState("");
  const [note, setNote] = useState("");
  const online = delivery !== "classroom";
  const go = useAction(
    () =>
      api<Lecture>(`/v1/lms/courses/${courseId}/lectures`, {
        json: {
          title,
          starts_at: iso(start),
          ends_at: iso(end),
          delivery,
          room: room || null,
          provider: online ? provider : null,
          join_url: online && provider !== "platform" ? link : null,
          note: note || null,
        },
      }),
    () => {
      setTitle("");
      setNote("");
      done();
    },
  );
  return (
    <form
      className="form-grid"
      aria-label="Schedule a lecture"
      onSubmit={(e) => {
        e.preventDefault();
        void go.run();
      }}
    >
      <Field label="Lecture title">
        {(id) => <input id={id} value={title} onChange={(e) => setTitle(e.target.value)} required minLength={3} />}
      </Field>
      <Field label="Starts">
        {(id) => <input id={id} type="datetime-local" value={start} onChange={(e) => setStart(e.target.value)} required />}
      </Field>
      <Field label="Ends">
        {(id) => <input id={id} type="datetime-local" value={end} onChange={(e) => setEnd(e.target.value)} required />}
      </Field>
      <Field label="Delivery">
        {(id) => (
          <select id={id} value={delivery} onChange={(e) => setDelivery(e.target.value)}>
            {Object.entries(DELIVERY).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        )}
      </Field>
      {delivery !== "online" && (
        <Field label="Classroom">
          {(id) => <input id={id} value={room} onChange={(e) => setRoom(e.target.value)} />}
        </Field>
      )}
      {online && (
        <Field label="Online through" hint="The school's video room is made for this lecture alone.">
          {(id) => (
            <select id={id} value={provider} onChange={(e) => setProvider(e.target.value)}>
              {Object.entries(PROVIDER).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
          )}
        </Field>
      )}
      {online && provider !== "platform" && (
        <Field label="Join link" hint="An https link from the service chosen.">
          {(id) => <input id={id} type="url" value={link} onChange={(e) => setLink(e.target.value)} required />}
        </Field>
      )}
      <Field label="Note for learners">
        {(id) => <input id={id} value={note} onChange={(e) => setNote(e.target.value)} />}
      </Field>
      <div className="form-actions">
        <ErrorNote error={go.error} />
        <Button busy={go.busy}>Schedule the lecture</Button>
      </div>
    </form>
  );
}

function AddResource({ courseId, done }: { courseId: string; done: () => void }) {
  const [kind, setKind] = useState("link");
  const [title, setTitle] = useState("");
  const [url, setUrl] = useState("");
  const [note, setNote] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const go = useAction(
    () => {
      const f = new FormData();
      f.set("kind", kind);
      f.set("title", title);
      if (note) f.set("note", note);
      if (kind === "document" && file) f.set("file", file, file.name);
      else f.set("url", url);
      return api(`/v1/lms/courses/${courseId}/resources`, { form: f });
    },
    () => {
      setTitle("");
      setUrl("");
      setNote("");
      setFile(null);
      done();
    },
  );
  return (
    <form
      className="form-grid"
      aria-label="Add a resource"
      onSubmit={(e) => {
        e.preventDefault();
        void go.run();
      }}
    >
      <Field label="Kind">
        {(id) => (
          <select id={id} value={kind} onChange={(e) => setKind(e.target.value)}>
            <option value="link">A link</option>
            <option value="video">A video link</option>
            <option value="document">A document</option>
          </select>
        )}
      </Field>
      <Field label="Resource title">
        {(id) => <input id={id} value={title} onChange={(e) => setTitle(e.target.value)} required minLength={3} />}
      </Field>
      {kind === "document" ? (
        <Field label="File" hint="PDF, Word, slides or an image; it is checked for viruses.">
          {(id) => <input id={id} type="file" onChange={(e) => setFile(e.target.files?.[0] ?? null)} required />}
        </Field>
      ) : (
        <Field label="Address">
          {(id) => <input id={id} type="url" value={url} onChange={(e) => setUrl(e.target.value)} required />}
        </Field>
      )}
      <Field label="Note">
        {(id) => <input id={id} value={note} onChange={(e) => setNote(e.target.value)} />}
      </Field>
      <div className="form-actions">
        <ErrorNote error={go.error} />
        <Button busy={go.busy}>Add the resource</Button>
      </div>
    </form>
  );
}

function DraftAssignment({ course, done }: { course: Course; done: (id: string) => void }) {
  const rubrics = useLoad(
    () => api<{ items: Rubric[] }>("/v1/lms/rubrics", { query: { institution_id: course.institution_id } }),
    [course.institution_id],
  );
  const [title, setTitle] = useState("");
  const [instructions, setInstructions] = useState("");
  const [due, setDue] = useState(localIn(7 * 24 * 60));
  const [max, setMax] = useState("20");
  const [late, setLate] = useState("accept");
  const [rubric, setRubric] = useState("");
  const [counts, setCounts] = useState("");
  const [test, setTest] = useState("");
  const chosen = test ? undefined : rubrics.data?.items.find((r) => r.id === rubric);
  const choices = sheetChoices(course.terms);
  const go = useAction(
    () =>
      api<Assignment>(`/v1/lms/courses/${course.id}/assignments`, {
        json: {
          title,
          instructions,
          due_at: iso(due),
          max_score: chosen ? chosen.max_points : max,
          late_policy: late,
          rubric_id: test ? null : rubric || null,
          time_limit_minutes: test ? Number(test) : null,
          ...splitChoice(counts),
        },
      }),
    (r) => done(r.id),
  );
  return (
    <form
      className="form-grid"
      aria-label="Draft an assignment"
      onSubmit={(e) => {
        e.preventDefault();
        void go.run();
      }}
    >
      <Field label="Assignment title">
        {(id) => <input id={id} value={title} onChange={(e) => setTitle(e.target.value)} required minLength={3} />}
      </Field>
      <Field label="Due">
        {(id) => <input id={id} type="datetime-local" value={due} onChange={(e) => setDue(e.target.value)} required />}
      </Field>
      <Field label="Online test" hint="An online test is multiple choice, sat on screen against the clock and marked at once.">
        {(id) => (
          <select id={id} value={test} onChange={(e) => setTest(e.target.value)}>
            <option value="">No: learners hand work in</option>
            {TEST_MINUTES.map((m) => (
              <option key={m} value={m}>
                Yes, {m} minutes to sit it
              </option>
            ))}
          </select>
        )}
      </Field>
      {!test && (
      <Field label="Marked by" hint="Rubrics are built on the school's Rubrics page.">
        {(id) => (
          <select id={id} value={rubric} onChange={(e) => setRubric(e.target.value)}>
            <option value="">A score</option>
            {rubrics.data?.items.map((r) => (
              <option key={r.id} value={r.id}>
                Rubric: {r.title} (out of {r.max_points})
              </option>
            ))}
          </select>
        )}
      </Field>
      )}
      {!chosen && (
        <Field label="Out of">
          {(id) => <input id={id} type="number" min="1" max="1000" value={max} onChange={(e) => setMax(e.target.value)} />}
        </Field>
      )}
      <Field label="Late work">
        {(id) => (
          <select id={id} value={late} onChange={(e) => setLate(e.target.value)}>
            <option value="accept">Accepted, marked late</option>
            <option value="refuse">Not accepted after the due time</option>
          </select>
        )}
      </Field>
      {choices.length > 0 && (
        <Field label="Counts towards" hint="Released grades can then be posted to that part of the term's result sheet.">
          {(id) => (
            <select id={id} value={counts} onChange={(e) => setCounts(e.target.value)}>
              <option value="">Not the result sheet</option>
              {choices.map((c) => (
                <option key={c.value} value={c.value}>
                  {c.label}
                </option>
              ))}
            </select>
          )}
        </Field>
      )}
      <div style={{ gridColumn: "1 / -1" }}>
        <Field label="Instructions">
          {(id) => (
            <textarea
              id={id}
              rows={4}
              value={instructions}
              onChange={(e) => setInstructions(e.target.value)}
              required
              minLength={10}
            />
          )}
        </Field>
      </div>
      <div className="form-actions">
        <ErrorNote error={go.error} />
        <Button busy={go.busy}>Save as a draft</Button>
      </div>
    </form>
  );
}

function ResourceLink({ r }: { r: Resource }) {
  if (r.kind === "document")
    return r.scan_status === "clean" ? (
      <button
        type="button"
        className="linklike"
        onClick={async () => {
          const f = await download(`/v1/lms/resources/${r.id}/file`);
          saveBlob(f.blob, r.filename ?? f.name);
        }}
      >
        {r.filename} ({bytes(r.size ?? 0)})
      </button>
    ) : (
      <span className="muted">{r.scan_status === "pending" ? "Being checked for viruses" : "Withheld: it failed the virus check"}</span>
    );
  return (
    <a href={r.url ?? "#"} target="_blank" rel="noopener noreferrer">
      {r.url}
    </a>
  );
}

export function CoursePage() {
  const { id = "" } = useParams();
  const nav = useNavigate();
  const c = useLoad(() => api<Course>(`/v1/lms/courses/${id}`), [id]);
  const l = useLoad(() => api<{ items: Lecture[] }>(`/v1/lms/courses/${id}/lectures`), [id]);
  const [adding, setAdding] = useState<"" | "lecture" | "resource" | "assignment">("");
  const publish = useAction(
    (r: Resource) => api(`/v1/lms/resources/${r.id}/published`, { method: "PUT", json: { published: !r.published } }),
    () => c.reload(),
  );
  if (c.loading && !c.data) return <Loading what="Loading the course" />;
  if (c.error && !c.data) return <ErrorNote error={c.error} />;
  const d = c.data!;
  const teacher = d.role === "teacher";
  const staff = teacher || d.role === "head";
  const family = !staff;
  const lectures = l.data?.items ?? [];
  return (
    <div className="page">
      <PageHead eyebrow={`${d.subject} · ${d.class_name ?? ""} · ${d.year_code}`} title={d.title}>
        <span className="small muted">
          {d.learners} learners · you are the {d.role === "head" ? "head" : d.role}
        </span>
        {staff && (
          <Link className="btn btn-secondary" to={`/courses/${d.id}/gradebook`}>
            Gradebook
          </Link>
        )}
        {staff && (
          <Link className="btn btn-secondary" to={`/rubrics/${d.institution_id}`}>
            Rubrics
          </Link>
        )}
      </PageHead>
      {d.description && <p>{d.description}</p>}

      <section className="card" aria-label="Lectures">
        <h2>Lectures</h2>
        {lectures.length === 0 ? (
          <Empty title="No lectures yet" />
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>Lecture</th>
                <th>When</th>
                <th>Delivery</th>
                <th>Status</th>
                <th>{family ? "Attended" : "Attendance"}</th>
                <th>Recording</th>
              </tr>
            </thead>
            <tbody>
              {lectures.map((x) => (
                <tr key={x.id}>
                  <td>
                    <Link to={`/lectures/${x.id}`}>{x.title}</Link>
                  </td>
                  <td className="small">{when(x)}</td>
                  <td className="small">
                    {DELIVERY[x.delivery]}
                    {x.room && <div className="muted">{x.room}</div>}
                  </td>
                  <td>
                    <Tag v={x.status} />
                  </td>
                  <td className="small">
                    {family
                      ? x.mine.map((m) => (
                          <div key={m.learner_id}>
                            {x.mine.length > 1 && `${m.name}: `}
                            {m.attended ? (m.mode === "online" ? "Yes, online" : "Yes, in the room") : x.status === "ended" ? "No" : "—"}
                          </div>
                        ))
                      : attendance(x)}
                  </td>
                  <td className="small">
                    {x.recording_url ? (
                      <a href={x.recording_url} target="_blank" rel="noopener noreferrer">
                        Watch
                      </a>
                    ) : (
                      "—"
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {teacher &&
          (adding === "lecture" ? (
            <ScheduleLecture
              courseId={d.id}
              done={() => {
                setAdding("");
                l.reload();
              }}
            />
          ) : (
            <Button kind="secondary" onClick={() => setAdding("lecture")}>
              Schedule a lecture
            </Button>
          ))}
      </section>

      <section className="card" aria-label="Resources">
        <h2>Resources</h2>
        <ErrorNote error={publish.error} />
        {d.resources.length === 0 ? (
          <Empty title="No resources yet" />
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>Resource</th>
                <th>Kind</th>
                <th>Where</th>
                {teacher && <th />}
              </tr>
            </thead>
            <tbody>
              {d.resources.map((r) => (
                <tr key={r.id}>
                  <td>
                    {r.title}
                    {r.note && <div className="small muted">{r.note}</div>}
                    {!r.published && <div className="small muted">Withdrawn: learners do not see it</div>}
                  </td>
                  <td className="small">{words(r.kind)}</td>
                  <td className="small">
                    <ResourceLink r={r} />
                  </td>
                  {teacher && (
                    <td>
                      <Button kind="quiet" busy={publish.busy} onClick={() => publish.run(r)}>
                        {r.published ? "Withdraw" : "Publish"}
                      </Button>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {teacher &&
          (adding === "resource" ? (
            <AddResource
              courseId={d.id}
              done={() => {
                setAdding("");
                c.reload();
              }}
            />
          ) : (
            <Button kind="secondary" onClick={() => setAdding("resource")}>
              Add a resource
            </Button>
          ))}
      </section>

      <section className="card" aria-label="Assignments">
        <h2>Assignments</h2>
        {d.assignments.length === 0 ? (
          <Empty title="No assignments yet" />
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>Assignment</th>
                <th>Due</th>
                <th>Status</th>
                {staff ? (
                  <>
                    <th className="num">Handed in</th>
                    <th className="num">Graded</th>
                  </>
                ) : (
                  <th>{d.role === "parent" ? "Your child" : "Your work"}</th>
                )}
              </tr>
            </thead>
            <tbody>
              {d.assignments.map((x) => (
                <tr key={x.id}>
                  <td>
                    <Link to={`/assignments/${x.id}`}>{x.title}</Link>
                    <div className="small muted">Out of {sc(x.max_score)}</div>
                  </td>
                  <td className="small">{dateTime(x.due_at)}</td>
                  <td>
                    <Tag v={x.status} />
                  </td>
                  {staff ? (
                    <>
                      <td className="num">
                        {x.submitted} of {d.learners}
                      </td>
                      <td className="num">{x.graded}</td>
                    </>
                  ) : (
                    <td className="small">
                      {x.mine.map((m) => (
                        <div key={m.learner_id}>
                          {x.mine.length > 1 && `${m.name}: `}
                          <Tag v={m.status ?? "not_submitted"} />
                          {m.score && ` ${sc(m.score)} / ${sc(x.max_score)}`}
                        </div>
                      ))}
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {teacher &&
          (adding === "assignment" ? (
            <DraftAssignment course={d} done={(aid) => nav(`/assignments/${aid}`)} />
          ) : (
            <Button kind="secondary" onClick={() => setAdding("assignment")}>
              Draft an assignment
            </Button>
          ))}
      </section>
    </div>
  );
}

// --------------------------------------------------------------------------- a lecture

export function LecturePage() {
  const { id = "" } = useParams();
  const l = useLoad(() => api<Lecture>(`/v1/lms/lectures/${id}`), [id]);
  const [inRoom, setInRoom] = useState<Set<string> | null>(null);
  const [recording, setRecording] = useState("");
  const [reason, setReason] = useState("");
  const act = useAction((path: string, json?: unknown, method?: "PUT") => api<Lecture>(`/v1/lms/lectures/${id}/${path}`, { json: json ?? {}, method }), () => {
    setRecording("");
    l.reload();
  });
  const save = useAction(
    (ids: string[]) => api<Lecture>(`/v1/lms/lectures/${id}/register`, { json: { learner_ids: ids } }),
    () => {
      setInRoom(null);
      l.reload();
    },
  );
  if (l.loading && !l.data) return <Loading what="Loading the lecture" />;
  if (l.error && !l.data) return <ErrorNote error={l.error} />;
  const x = l.data!;
  const teacher = x.role === "teacher";
  const staff = teacher || x.role === "head";
  const learner = x.role === "learner";
  const marked = inRoom ?? new Set(x.register.filter((r) => r.mode === "in_room").map((r) => r.learner_id));
  const joined = learner && x.mine.some((m) => m.attended);
  return (
    <div className="page">
      <PageHead eyebrow={x.course_title} title={x.title}>
        <Tag v={x.status} />
        <Link className="btn btn-secondary" to={`/courses/${x.course_id}`}>
          The course
        </Link>
      </PageHead>
      <section className="card" aria-label="The lecture">
        <Dl
          rows={[
            ["When", when(x)],
            ["Delivery", DELIVERY[x.delivery]],
            ...(x.room ? ([["Classroom", x.room]] as [string, string][]) : []),
            ...(x.provider ? ([["Online through", PROVIDER[x.provider]]] as [string, string][]) : []),
            ...(x.note ? ([["Note", x.note]] as [string, string][]) : []),
            ...(x.started_at ? ([["Went live", dateTime(x.started_at)]] as [string, string][]) : []),
            ...(x.ended_at ? ([["Ended", dateTime(x.ended_at)]] as [string, string][]) : []),
            ...(x.cancel_reason ? ([["Cancelled", x.cancel_reason]] as [string, string][]) : []),
            ...(staff && x.status !== "scheduled" ? ([["Attendance", attendance(x)]] as [string, string][]) : []),
          ]}
        />
        {x.join_url && (
          <p>
            <a className="btn btn-primary" href={x.join_url} target="_blank" rel="noopener noreferrer">
              Open the video room
            </a>{" "}
            <span className="small muted">{x.join_url}</span>
          </p>
        )}
        {x.recording_url && (
          <p>
            <a href={x.recording_url} target="_blank" rel="noopener noreferrer">
              Watch the recording
            </a>
          </p>
        )}
        <ErrorNote error={act.error} />
        {learner && x.can_join && !joined && (
          <div className="stack">
            <p className="small muted">Joining records your attendance and opens the lecture's video room.</p>
            <Button busy={act.busy} onClick={() => act.run("join")}>
              Join the lecture online
            </Button>
          </div>
        )}
        {learner && joined && x.status !== "ended" && (
          <p className="note-info">
            You have joined: your attendance is recorded.
            <Button kind="quiet" busy={act.busy} onClick={() => act.run("leave")}>
              Leave
            </Button>
          </p>
        )}
        {!staff && x.mine.length > 0 && !learner && (
          <ul>
            {x.mine.map((m) => (
              <li key={m.learner_id}>
                {m.name}: {m.attended ? (m.mode === "online" ? "attended online" : "attended in the classroom") : x.status === "ended" ? "did not attend" : "not yet"}
              </li>
            ))}
          </ul>
        )}
        {teacher && x.status === "scheduled" && (
          <div className="row wrap">
            <Button busy={act.busy} onClick={() => act.run("start")}>
              Go live
            </Button>
            <Field label="Reason to cancel">
              {(fid) => <input id={fid} value={reason} onChange={(e) => setReason(e.target.value)} />}
            </Field>
            <Button kind="danger" busy={act.busy} disabled={reason.length < 3} onClick={() => act.run("cancel", { note: reason })}>
              Cancel the lecture
            </Button>
          </div>
        )}
        {teacher && x.status === "live" && (
          <form
            className="row wrap"
            aria-label="End the lecture"
            onSubmit={(e) => {
              e.preventDefault();
              void act.run("end", { recording_url: recording || null });
            }}
          >
            <Field label="Recording link (if recorded)">
              {(fid) => <input id={fid} type="url" value={recording} onChange={(e) => setRecording(e.target.value)} />}
            </Field>
            <Button kind="danger" busy={act.busy}>
              End the lecture
            </Button>
          </form>
        )}
        {teacher && x.status === "ended" && !x.recording_url && (
          <form
            className="row wrap"
            aria-label="Add the recording"
            onSubmit={(e) => {
              e.preventDefault();
              void act.run("recording", { url: recording }, "PUT");
            }}
          >
            <Field label="Recording link">
              {(fid) => <input id={fid} type="url" value={recording} onChange={(e) => setRecording(e.target.value)} required />}
            </Field>
            <Button busy={act.busy}>Add the recording</Button>
          </form>
        )}
      </section>
      {staff && x.status !== "scheduled" && x.status !== "cancelled" && (
        <section className="card" aria-label="Register">
          <h2>Register</h2>
          <table className="table">
            <thead>
              <tr>
                <th>Learner</th>
                <th>Attended</th>
                <th>Joined</th>
                <th className="num">Minutes</th>
              </tr>
            </thead>
            <tbody>
              {x.register.map((r) => (
                <tr key={r.learner_id}>
                  <td>{r.name}</td>
                  <td>
                    {r.mode === "online" ? (
                      "Online"
                    ) : teacher && x.status === "live" ? (
                      <label className="small">
                        <input
                          type="checkbox"
                          checked={marked.has(r.learner_id)}
                          onChange={(e) => {
                            const n = new Set(marked);
                            if (e.target.checked) n.add(r.learner_id);
                            else n.delete(r.learner_id);
                            setInRoom(n);
                          }}
                        />{" "}
                        In the classroom
                      </label>
                    ) : r.mode === "in_room" ? (
                      "In the classroom"
                    ) : (
                      <span className="muted">Absent</span>
                    )}
                  </td>
                  <td className="small">{r.joined_at ? dateTime(r.joined_at) : "—"}</td>
                  <td className="num">{r.minutes ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {teacher && x.status === "live" && (
            <div className="stack">
              <ErrorNote error={save.error} />
              <Button kind="secondary" busy={save.busy} onClick={() => save.run([...marked])}>
                Save the classroom register
              </Button>
            </div>
          )}
        </section>
      )}
    </div>
  );
}

// --------------------------------------------------------------------------- an assignment

/** The total of the levels chosen, one per criterion. */
export function rubricTotal(r: Pick<Rubric, "criteria">, levels: number[]): string {
  const cents = r.criteria.reduce((t, c, i) => t + Math.round(Number(c.levels[levels[i] ?? 0]?.points ?? 0) * 100), 0);
  return (cents / 100).toFixed(2);
}

function GradeForm({ a, w, done }: { a: Assignment; w: Work; done: () => void }) {
  const [score, setScore] = useState(w.grade?.score ?? "");
  const [levels, setLevels] = useState<number[]>(a.rubric ? a.rubric.criteria.map(() => 0) : []);
  const [feedback, setFeedback] = useState(w.grade?.feedback ?? "");
  const go = useAction(
    () =>
      api(`/v1/lms/assignments/${a.id}/grades/${w.learner_id}`, {
        method: "PUT",
        json: a.rubric ? { levels, feedback: feedback || null } : { score, feedback: feedback || null },
      }),
    done,
  );
  return (
    <form
      className="form-grid"
      aria-label={`Grade ${w.name}`}
      onSubmit={(e) => {
        e.preventDefault();
        void go.run();
      }}
    >
      {a.rubric ? (
        a.rubric.criteria.map((c, i) => (
          <Field key={c.id} label={c.title} hint={c.levels[levels[i] ?? 0]?.descriptor || undefined}>
            {(id) => (
              <select
                id={id}
                value={levels[i]}
                onChange={(e) => setLevels(levels.map((v, j) => (j === i ? Number(e.target.value) : v)))}
              >
                {c.levels.map((lv, k) => (
                  <option key={k} value={k}>
                    {lv.label} ({sc(lv.points)})
                  </option>
                ))}
              </select>
            )}
          </Field>
        ))
      ) : (
        <Field label={`Score out of ${sc(a.max_score)}`}>
          {(id) => <input id={id} type="number" step="0.5" min="0" max={a.max_score} value={score} onChange={(e) => setScore(e.target.value)} required />}
        </Field>
      )}
      {a.rubric && (
        <p className="small" aria-live="polite">
          Total: <strong>{sc(rubricTotal(a.rubric, levels))}</strong> out of {sc(a.max_score)}
        </p>
      )}
      <Field label="Feedback">
        {(id) => <input id={id} value={feedback} onChange={(e) => setFeedback(e.target.value)} />}
      </Field>
      <div className="form-actions">
        <ErrorNote error={go.error} />
        <Button busy={go.busy}>Save the grade</Button>
      </div>
    </form>
  );
}

// --------------------------------------------------------------------------- online tests (ADR-067)

const TEST_MINUTES = [10, 15, 20, 30, 45, 60, 90, 120];

interface TestQuestion {
  id: string;
  position: number;
  stem: string;
  options: string[];
  answer: number;
  marks: string;
}

interface TestPaper {
  assignment_id: string;
  title: string;
  deadline: string;
  submitted: boolean;
  score: string | null;
  out_of: string;
  questions: { id: string; number: number; stem: string; options: string[]; marks: string; chosen: number | null }[];
}

interface TestResult {
  learner_id: string;
  name: string;
  state: "not_started" | "in_progress" | "submitted";
  score: string | null;
  right: number | null;
}

const LETTER = "ABCDEF";

/** Seconds left on the clock, as m:ss (or h:mm:ss). */
export function clock(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = String(s % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${r}` : `${m}:${r}`;
}

const utc = (s: string) => new Date(s.replace(" ", "T") + (s.includes("Z") || s.includes("+") ? "" : "Z")).getTime();

/** The teacher writes the questions while the test is a draft; the marks must add up to its total. */
function TestQuestions({ a }: { a: Assignment }) {
  const qs = useLoad(() => api<{ items: TestQuestion[] }>(`/v1/lms/assignments/${a.id}/questions`), [a.id]);
  const [stem, setStem] = useState("");
  const [options, setOptions] = useState(["", "", "", ""]);
  const [answer, setAnswer] = useState(0);
  const [marks, setMarks] = useState("1");
  const draft = a.status === "draft";
  const add = useAction(
    () =>
      api(`/v1/lms/assignments/${a.id}/questions`, {
        json: { stem, options: options.filter((o) => o.trim()), answer, marks },
      }),
    () => {
      setStem("");
      setOptions(["", "", "", ""]);
      setAnswer(0);
      qs.reload();
    },
  );
  const drop = useAction((qid: string) => api(`/v1/lms/assignments/${a.id}/questions/${qid}`, { method: "DELETE" }), qs.reload);
  const items = qs.data?.items ?? [];
  const total = items.reduce((t, q) => t + Number(q.marks), 0);
  return (
    <section className="card" aria-label="The test's questions">
      <h2>The test's questions</h2>
      <p className="small muted">
        {items.length} question{items.length === 1 ? "" : "s"}, worth {sc(String(total))} of {sc(a.max_score)} marks. Each learner sees the questions and options in a
        different order.
      </p>
      <ErrorNote error={qs.error ?? drop.error} />
      <ol className="stack">
        {items.map((q) => (
          <li key={q.id}>
            <div className="row wrap between">
              <strong>{q.stem}</strong>
              <span className="small muted">
                {sc(q.marks)} mark{q.marks === "1.00" ? "" : "s"}
                {draft && (
                  <>
                    {" "}
                    <button className="link bad" onClick={() => void drop.run(q.id)}>
                      Remove
                    </button>
                  </>
                )}
              </span>
            </div>
            <ul className="plain small">
              {q.options.map((o, i) => (
                <li key={i}>
                  {LETTER[i]}. {o} {i === q.answer && <span className="status tone-good">Right answer</span>}
                </li>
              ))}
            </ul>
          </li>
        ))}
      </ol>
      {draft && (
        <form
          className="form-grid"
          aria-label="Add a question"
          onSubmit={(e) => {
            e.preventDefault();
            void add.run();
          }}
        >
          <div style={{ gridColumn: "1 / -1" }}>
            <Field label="Question">{(id) => <textarea id={id} rows={2} value={stem} onChange={(e) => setStem(e.target.value)} required />}</Field>
          </div>
          {options.map((o, i) => (
            <Field key={i} label={`Option ${LETTER[i]}`}>
              {(id) => (
                <input
                  id={id}
                  value={o}
                  required={i < 2}
                  onChange={(e) => setOptions(options.map((v, j) => (j === i ? e.target.value : v)))}
                />
              )}
            </Field>
          ))}
          <Field label="Right answer">
            {(id) => (
              <select id={id} value={answer} onChange={(e) => setAnswer(Number(e.target.value))}>
                {options.map((o, i) =>
                  o.trim() ? (
                    <option key={i} value={i}>
                      {LETTER[i]}
                    </option>
                  ) : null,
                )}
              </select>
            )}
          </Field>
          <Field label="Marks">{(id) => <input id={id} type="number" min="0.5" step="0.5" value={marks} onChange={(e) => setMarks(e.target.value)} required />}</Field>
          <div className="form-actions">
            {options.length < 6 && (
              <Button kind="quiet" type="button" onClick={() => setOptions([...options, ""])}>
                Another option
              </Button>
            )}
            <ErrorNote error={add.error} />
            <Button busy={add.busy}>Add the question</Button>
          </div>
        </form>
      )}
    </section>
  );
}

const TEST_STATE: Record<TestResult["state"], [string, string]> = {
  not_started: ["Not started", "tone-muted"],
  in_progress: ["Sitting it", "tone-info"],
  submitted: ["Handed in", "tone-good"],
};

function TestResults({ a, reloads }: { a: Assignment; reloads: number }) {
  const r = useLoad(() => api<{ items: TestResult[] }>(`/v1/lms/assignments/${a.id}/test/results`), [a.id, reloads]);
  return (
    <section className="card" aria-label="Who has sat the test">
      <h2>Who has sat the test</h2>
      <ErrorNote error={r.error} />
      {r.data && (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Learner</th>
                <th>State</th>
                <th>Mark</th>
              </tr>
            </thead>
            <tbody>
              {r.data.items.map((l) => (
                <tr key={l.learner_id}>
                  <td>{l.name}</td>
                  <td>
                    <span className={`status ${TEST_STATE[l.state][1]}`}>{TEST_STATE[l.state][0]}</span>
                  </td>
                  <td>{l.score == null ? "—" : `${sc(l.score)} / ${sc(a.max_score)} (${l.right} right)`}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

/** The learner sits the test: one sitting, against the clock; it is marked when handed in. */
function SitTest({ a, done }: { a: Assignment; done: () => void }) {
  const [paper, setPaper] = useState<TestPaper | null>(null);
  const [now, setNow] = useState(() => Date.now());
  const start = useAction(() => api<TestPaper>(`/v1/lms/assignments/${a.id}/test`, { json: {} }), (p) => {
    setPaper(p);
    if (p.submitted) done();
  });
  const choose = useAction(
    (question_id: string, option: number) => api<TestPaper>(`/v1/lms/assignments/${a.id}/test/answer`, { method: "PUT", json: { question_id, option } }),
    setPaper,
  );
  const handIn = useAction(() => api<TestPaper>(`/v1/lms/assignments/${a.id}/test/hand-in`, { json: {} }), (p) => {
    setPaper(p);
    done();
  });
  const sitting = paper && !paper.submitted;
  const left = paper ? (utc(paper.deadline) - now) / 1000 : 0;
  useEffect(() => {
    if (!sitting) return;
    const t = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(t);
  }, [sitting]);
  useEffect(() => {
    // Time's up: asking again hands the test in on the server, which marks it.
    if (sitting && left <= 0 && !start.busy) void start.run();
  }, [sitting, left <= 0]);
  const answered = paper?.questions.filter((q) => q.chosen != null).length ?? 0;
  return (
    <section className="card" aria-label="Sit the test">
      <h2>Sit the test</h2>
      {!paper && (
        <>
          <p>
            You have {a.time_limit_minutes} minutes once you start, and one sitting. Your answers are saved as you choose them, and the test is handed in for you when the time is
            up.
          </p>
          <ErrorNote error={start.error} />
          <Button busy={start.busy} onClick={() => void start.run()}>
            Start the test
          </Button>
        </>
      )}
      {paper?.submitted && (
        <p role="status">
          Handed in. Your mark: <strong>{sc(paper.score)}</strong> out of {sc(paper.out_of)}.
        </p>
      )}
      {sitting && (
        <div className="stack">
          <div className="row wrap between test-clock" role="timer" aria-live="off">
            <span>
              {answered} of {paper.questions.length} answered
            </span>
            <strong className={left < 60 ? "bad" : undefined}>Time left {clock(left)}</strong>
          </div>
          <ErrorNote error={choose.error ?? handIn.error} />
          <ol className="stack">
            {paper.questions.map((q) => (
              <li key={q.id}>
                <fieldset>
                  <legend>
                    {q.stem} <span className="small muted">({sc(q.marks)})</span>
                  </legend>
                  {q.options.map((o, i) => (
                    <label key={i} className="row">
                      <input type="radio" name={q.id} checked={q.chosen === i} onChange={() => void choose.run(q.id, i)} />
                      {LETTER[i]}. {o}
                    </label>
                  ))}
                </fieldset>
              </li>
            ))}
          </ol>
          <Button busy={handIn.busy} onClick={() => void handIn.run()}>
            Hand it in
          </Button>
        </div>
      )}
    </section>
  );
}

export function AssignmentPage() {
  const { id = "" } = useParams();
  const a = useLoad(() => api<Assignment>(`/v1/lms/assignments/${id}`), [id]);
  const [grading, setGrading] = useState("");
  const [text, setText] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  // A change to the grades (released, graded) is read again by the posting panel too.
  const [reloads, setReloads] = useState(0);
  const act = useAction(
    (path: string) => api(`/v1/lms/assignments/${id}/${path}`, { json: {} }),
    () => {
      a.reload();
      setReloads((n) => n + 1);
    },
  );
  const hand = useAction(
    () => {
      const f = new FormData();
      f.set("text", text);
      for (const x of files) f.append("files", x, x.name);
      return api(`/v1/lms/assignments/${id}/submissions`, { form: f });
    },
    () => {
      setText("");
      setFiles([]);
      a.reload();
    },
  );
  if (a.loading && !a.data) return <Loading what="Loading the assignment" />;
  if (a.error && !a.data) return <ErrorNote error={a.error} />;
  const x = a.data!;
  const teacher = x.role === "teacher";
  const staff = teacher || x.role === "head";
  const learner = x.role === "learner";
  const test = x.time_limit_minutes != null;
  const graded = x.work.filter((w) => w.grade).length;
  const unreleased = x.work.some((w) => w.grade && w.grade.status !== "released");
  return (
    <div className="page">
      <PageHead eyebrow={x.course_title} title={x.title}>
        <Tag v={x.status} />
        <Link className="btn btn-secondary" to={`/courses/${x.course_id}`}>
          The course
        </Link>
      </PageHead>
      <section className="card" aria-label="The assignment">
        <Dl
          rows={[
            ["Due", dateTime(x.due_at)],
            ["Out of", x.rubric ? `${sc(x.max_score)}, by the rubric "${x.rubric.title}"` : sc(x.max_score)],
            ["Counts towards", x.component ? `${x.component} on the term's result sheet, out of ${x.component_max}` : "Not the result sheet"],
            test
              ? ["Online test", `${x.time_limit_minutes} minutes, one sitting, marked automatically`]
              : ["Late work", x.late_policy === "accept" ? "Accepted, marked late" : "Not accepted after the due time"],
          ]}
        />
        <p style={{ whiteSpace: "pre-wrap" }}>{x.instructions}</p>
        <ErrorNote error={act.error} />
        {teacher && (
          <div className="row wrap">
            {x.status === "draft" && (
              <Button busy={act.busy} onClick={() => act.run("set")}>
                Set it: tell learners and families
              </Button>
            )}
            {x.status === "set" && (
              <Button kind="secondary" busy={act.busy} onClick={() => act.run("close")}>
                Stop taking work
              </Button>
            )}
            {graded > 0 && unreleased && (
              <Button busy={act.busy} onClick={() => act.run("release")}>
                Release the grades to families
              </Button>
            )}
          </div>
        )}
      </section>

      {teacher && test && <TestQuestions a={x} />}
      {staff && test && x.status !== "draft" && <TestResults a={x} reloads={reloads} />}
      {learner && test && x.open && !x.work.some((w) => w.submissions.length) && (
        <SitTest
          a={x}
          done={() => {
            a.reload();
          }}
        />
      )}

      {learner && x.open && !test && (
        <section className="card" aria-label="Hand in your work">
          <h2>Hand in your work</h2>
          <form
            className="stack"
            onSubmit={(e) => {
              e.preventDefault();
              void hand.run();
            }}
          >
            <Field label="Your answer">
              {(fid) => <textarea id={fid} rows={6} value={text} onChange={(e) => setText(e.target.value)} />}
            </Field>
            <Field label="Files" hint="Up to five; each is checked for viruses.">
              {(fid) => <input id={fid} type="file" multiple onChange={(e) => setFiles([...(e.target.files ?? [])])} />}
            </Field>
            <ErrorNote error={hand.error} />
            <Button busy={hand.busy} disabled={!text.trim() && files.length === 0}>
              Hand it in
            </Button>
          </form>
        </section>
      )}

      <section className="card" aria-label={staff ? "The class's work" : "Work"}>
        <h2>{staff ? "The class's work" : "Work"}</h2>
        {x.work.length === 0 ? (
          <Empty title="Nothing to show yet" />
        ) : (
          <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Learner</th>
                <th>Status</th>
                <th>Latest version</th>
                <th>Grade</th>
                {teacher && <th />}
              </tr>
            </thead>
            <tbody>
              {x.work.map((w) => {
                const last = w.submissions[w.submissions.length - 1];
                return (
                  <tr key={w.learner_id}>
                    <td>{w.name}</td>
                    <td>
                      <Tag v={w.status} />
                    </td>
                    <td className="small">
                      {last ? (
                        <>
                          Version {last.version_no}, {dateTime(last.submitted_at)}
                          {last.text && <div className="muted">“{last.text.slice(0, 140)}{last.text.length > 140 ? "…" : ""}”</div>}
                          {last.files.map((f) => (
                            <div key={f.filename} className="muted">
                              {f.filename} ({bytes(f.size)})
                            </div>
                          ))}
                        </>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td className="small">
                      {w.grade ? (
                        <>
                          <strong>
                            {sc(w.grade.score)} / {sc(w.grade.out_of)}
                          </strong>{" "}
                          ({sc(w.grade.percent)}%) <Tag v={w.grade.status} />
                          {w.grade.rubric_scores.map((r) => (
                            <div key={r.criterion} className="muted">
                              {r.criterion}: {r.label} ({sc(r.points)})
                            </div>
                          ))}
                          {w.grade.feedback && <div>{w.grade.feedback}</div>}
                          {w.grade.posted_at && <div className="muted">On the result sheet: {sc(w.grade.posted_score)}</div>}
                        </>
                      ) : (
                        "—"
                      )}
                    </td>
                    {teacher && (
                      <td>
                        {last && !test && grading !== w.learner_id && (
                          <Button kind="quiet" onClick={() => setGrading(w.learner_id)}>
                            {w.grade ? "Change the grade" : "Grade"}
                          </Button>
                        )}
                      </td>
                    )}
                  </tr>
                );
              })}
            </tbody>
          </table>
          </div>
        )}
        {teacher && grading && (
          <GradeForm
            key={grading}
            a={x}
            w={x.work.find((w) => w.learner_id === grading)!}
            done={() => {
              setGrading("");
              a.reload();
              setReloads((n) => n + 1);
            }}
          />
        )}
      </section>

      {staff && x.component && x.status !== "draft" && (
        <section className="card" aria-label="Post to the result sheet">
          <h2>Post to the result sheet</h2>
          <PostToSheet key={reloads} assignmentId={x.id} posted={() => a.reload()} />
        </section>
      )}
    </div>
  );
}

// --------------------------------------------------------------------------- the gradebook

export function GradebookPage() {
  const { id = "" } = useParams();
  const g = useLoad(() => api<Gradebook>(`/v1/lms/courses/${id}/gradebook`), [id]);
  const [posting, setPosting] = useState("");
  if (g.loading && !g.data) return <Loading what="Loading the gradebook" />;
  if (g.error && !g.data) return <ErrorNote error={g.error} />;
  const d = g.data!;
  const counting = d.assignments.filter((x) => x.component);
  const shown = counting.find((x) => x.id === posting);
  return (
    <div className="page">
      <PageHead eyebrow="Gradebook" title={d.title}>
        <Link className="btn btn-secondary" to={`/courses/${d.course_id}`}>
          The course
        </Link>
      </PageHead>
      <section className="card" aria-label="Gradebook">
        {d.rows.length === 0 ? (
          <Empty title="No learners yet" />
        ) : (
          <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Learner</th>
                {d.assignments.map((x) => (
                  <th key={x.id} className="num">
                    <Link to={`/assignments/${x.id}`}>{x.title}</Link>
                    <div className="small muted">/ {sc(x.max_score)}</div>
                  </th>
                ))}
                <th className="num">Average</th>
                <th className="num">Missing</th>
              </tr>
            </thead>
            <tbody>
              {d.rows.map((r) => (
                <tr key={r.learner_id}>
                  <td>{r.name}</td>
                  {d.assignments.map((x) => {
                    const c = r.cells[x.id];
                    return (
                      <td key={x.id} className="num">
                        {c?.score ? sc(c.score) : <span className="muted">{c ? words(c.status) : "—"}</span>}
                        {c?.score && !c.released && <div className="small muted">not released</div>}
                        {c?.posted && <div className="small muted">on the sheet</div>}
                      </td>
                    );
                  })}
                  <td className="num">{r.average_percent ? `${sc(r.average_percent)}%` : "—"}</td>
                  <td className="num">{r.missing ? <span className="tone-bad">{r.missing}</span> : "0"}</td>
                </tr>
              ))}
            </tbody>
          </table>
          </div>
        )}
      </section>
      <section className="card" aria-label="Posting to the result sheet">
        <h2>Posting to the result sheet</h2>
        {counting.length === 0 ? (
          <Empty title="No assignment counts towards a result sheet">Choose a part of a term's sheet when drafting an assignment.</Empty>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <caption className="sr-only">Assignments that count towards a result sheet</caption>
              <thead>
                <tr>
                  <th scope="col">Assignment</th>
                  <th scope="col">Part</th>
                  <th scope="col" className="num">
                    Released
                  </th>
                  <th scope="col" className="num">
                    Posted
                  </th>
                  <th scope="col">
                    <span className="sr-only">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {counting.map((x) => {
                  const cells = d.rows.flatMap((r) => r.cells[x.id] ?? []);
                  return (
                    <tr key={x.id} aria-current={posting === x.id ? "true" : undefined}>
                      <th scope="row">
                        <Link to={`/assignments/${x.id}`}>{x.title}</Link>
                      </th>
                      <td>{x.component}</td>
                      <td className="num">{cells.filter((c) => c.released).length}</td>
                      <td className="num">{cells.filter((c) => c.posted).length}</td>
                      <td>
                        <Button
                          kind="quiet"
                          aria-expanded={posting === x.id}
                          aria-controls="gradebook-posting"
                          aria-label={`Review and post ${x.title}`}
                          onClick={() => setPosting(posting === x.id ? "" : x.id)}
                        >
                          {posting === x.id ? "Close" : "Review and post"}
                        </Button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
        {shown && (
          <section id="gradebook-posting" className="stack" aria-label={`Posting ${shown.title}`}>
            <h3>{shown.title}</h3>
            <PostToSheet key={shown.id} assignmentId={shown.id} posted={() => g.reload()} />
          </section>
        )}
      </section>
    </div>
  );
}
