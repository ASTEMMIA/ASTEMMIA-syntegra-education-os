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
 */
import { useState } from "react";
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
  rubric: Rubric | null;
  role: string;
  open: boolean;
  work: Work[];
}

interface Gradebook {
  course_id: string;
  title: string;
  assignments: { id: string; title: string; due_at: string; max_score: string; status: string }[];
  rows: {
    learner_id: string;
    name: string;
    cells: Record<string, { status: string; score: string | null; released: boolean }>;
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
  const chosen = rubrics.data?.items.find((r) => r.id === rubric);
  const go = useAction(
    () =>
      api<Assignment>(`/v1/lms/courses/${course.id}/assignments`, {
        json: {
          title,
          instructions,
          due_at: iso(due),
          max_score: chosen ? chosen.max_points : max,
          late_policy: late,
          rubric_id: rubric || null,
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
      <Field label="Marked by">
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
          <Field key={c.id} label={c.title}>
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

export function AssignmentPage() {
  const { id = "" } = useParams();
  const a = useLoad(() => api<Assignment>(`/v1/lms/assignments/${id}`), [id]);
  const [grading, setGrading] = useState("");
  const [text, setText] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const act = useAction((path: string) => api(`/v1/lms/assignments/${id}/${path}`, { json: {} }), () => a.reload());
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
            ["Late work", x.late_policy === "accept" ? "Accepted, marked late" : "Not accepted after the due time"],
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

      {learner && x.open && (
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
                        </>
                      ) : (
                        "—"
                      )}
                    </td>
                    {teacher && (
                      <td>
                        {last && grading !== w.learner_id && (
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
        )}
        {teacher && grading && (
          <GradeForm
            key={grading}
            a={x}
            w={x.work.find((w) => w.learner_id === grading)!}
            done={() => {
              setGrading("");
              a.reload();
            }}
          />
        )}
      </section>
    </div>
  );
}

// --------------------------------------------------------------------------- the gradebook

export function GradebookPage() {
  const { id = "" } = useParams();
  const g = useLoad(() => api<Gradebook>(`/v1/lms/courses/${id}/gradebook`), [id]);
  if (g.loading && !g.data) return <Loading what="Loading the gradebook" />;
  if (g.error && !g.data) return <ErrorNote error={g.error} />;
  const d = g.data!;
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
                      </td>
                    );
                  })}
                  <td className="num">{r.average_percent ? `${sc(r.average_percent)}%` : "—"}</td>
                  <td className="num">{r.missing ? <span className="tone-bad">{r.missing}</span> : "0"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}
