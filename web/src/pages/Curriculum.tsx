/**
 * Curriculum delivery (ADR-037).
 * - Schemes of work: the topics of each subject, term by term and week by week, written where the
 *   curriculum is owned.
 * - Lesson plans: the subject's teacher plans each topic; the head approves or returns it.
 * - Curriculum oversight: every class's subject against its scheme, with the findings, and the
 *   head's sign-off of the term.
 */
import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { api } from "../api";
import { useYears } from "../academic";
import { useLoad, useSession } from "../session";
import { Button, Dl, Empty, ErrorNote, Field, Loading, PageHead, useAction } from "../components/ui";
import { NeedInstitution } from "../App";
import { localToday } from "./Attendance";
import type { SchemeTopic } from "./Absence";
import { TermPicker, useTerm } from "./Results";
import type { Items } from "../types";

// --------------------------------------------------------------------------- types

export type PlanStatus = "draft" | "submitted" | "approved" | "returned";

interface PlanEvent {
  action: string;
  note: string | null;
  by: string | null;
  at: string;
  content_sha256: string;
}

export interface Plan {
  id: string;
  offering_id: string;
  subject: string;
  class_name: string;
  topic_id: string;
  topic: string;
  outcomes: string | null;
  term_id: string;
  term_no: number;
  week_no: number;
  status: PlanStatus;
  objectives: string;
  activities: string;
  resources: string | null;
  assessment: string | null;
  author: string | null;
  author_user_id: string | null;
  submitted_at: string | null;
  decided_by: string | null;
  decided_at: string | null;
  decision_note: string | null;
  events: PlanEvent[];
}

interface TopicPlan {
  topic: SchemeTopic;
  plan_id: string | null;
  status: PlanStatus | null;
  taught: number;
}

interface TeacherSubject {
  offering_id: string;
  subject: string;
  class_name: string;
  term_id: string;
  term_name: string;
  in_curriculum: boolean;
  week_now: number | null;
  weeks: number;
  topics: TopicPlan[];
}

export interface CoverageRow {
  offering_id: string;
  subject: string;
  class_name: string;
  teachers: string[];
  in_curriculum: boolean;
  topics: number;
  due: number;
  taught: number;
  untaught_due: string[];
  registers: number;
  cover: number;
  no_topic: number;
  unplanned: number;
  plans: Partial<Record<PlanStatus, number>>;
  last_register: string | null;
  flags: string[];
}

interface Oversight {
  term_id: string;
  term_name: string;
  week_now: number | null;
  weeks: number;
  rows: CoverageRow[];
  cover_lessons: { offering_id: string; subject: string; class_name: string; on_date: string; period_no: number; taken_by: string | null; reason: string }[];
  waiting: { id: string; subject: string; class_name: string; topic: string; author: string | null; days: number; overdue: boolean }[];
  untaught_exams: { learner_name: string; exam: string; subject: string; reason: string; by: string | null }[];
  findings: number;
  flag_labels: Record<string, string>;
  reviews: { id: string; statement: string; findings: number; by: string | null; at: string }[];
}

interface EntryScheme {
  entry_id: string;
  subject_code: string;
  subject: string;
  year_code: string;
  kind: string;
  topics_by_term: number[];
}

interface CurriculumVersion {
  version_id: string;
  code: string;
  name: string;
  version: number;
  status: string;
}

// --------------------------------------------------------------------------- helpers

export const PLAN_STATUS: Record<PlanStatus, string> = {
  draft: "Draft",
  submitted: "Waiting for the head",
  approved: "Approved",
  returned: "Returned",
};

export function planTone(status: PlanStatus | null): string {
  if (status === "approved") return "tone-good";
  if (status === "returned") return "tone-bad";
  if (status === "submitted") return "tone-info";
  return "tone-warn";
}

/** "2 of 4 due topics taught" — or why there is nothing to measure. */
export function coverage(r: Pick<CoverageRow, "in_curriculum" | "topics" | "due" | "taught">): string {
  if (!r.in_curriculum) return "Not in the curriculum";
  if (!r.topics) return "No scheme of work";
  if (!r.due) return `${r.taught} taught; nothing due yet`;
  return `${Math.min(r.taught, r.due)} of ${r.due} due topics taught`;
}

/** Plans a teacher may still write: no plan yet, a draft, or one the head returned. */
export function mayEdit(status: PlanStatus | null): boolean {
  return status === null || status === "draft" || status === "returned";
}

const when = (iso: string) => new Date(iso).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

// --------------------------------------------------------------------------- lesson plans

export function LessonPlansPage() {
  const s = useSession();
  const [params, setParams] = useSearchParams();
  const writer = s.can("lesson_plan:write");
  const approver = s.can("lesson_plan:approve");
  const tab = params.get("tab") ?? (writer ? "mine" : "approve");
  const planId = params.get("plan");
  const show = (next: Record<string, string>) => setParams(next);
  return (
    <div className="page">
      <PageHead eyebrow="Curriculum" title="Lesson plans" />
      <p className="small muted">
        Plan each topic of the scheme of work for your classes. The head approves each plan before it is taught; returned plans come back with a note.
      </p>
      {writer && approver && (
        <div className="row wrap" role="tablist" aria-label="Lesson plans">
          <Button kind={tab === "mine" ? "primary" : "quiet"} onClick={() => show({ tab: "mine" })}>
            My subjects
          </Button>
          <Button kind={tab === "approve" ? "primary" : "quiet"} onClick={() => show({ tab: "approve" })}>
            To approve
          </Button>
        </div>
      )}
      {planId ? (
        <PlanView id={planId} approver={approver} onBack={() => show({ tab })} />
      ) : tab === "approve" && approver ? (
        <ToApprove onOpen={(id) => show({ tab, plan: id })} />
      ) : writer ? (
        <MySubjects onOpen={(id) => show({ tab, plan: id })} />
      ) : (
        <Empty title="Nothing to show">You do not plan or approve lessons.</Empty>
      )}
    </div>
  );
}

function MySubjects({ onOpen }: { onOpen: (planId: string) => void }) {
  const d = useLoad(() => api<Items<TeacherSubject>>("/v1/me/lesson-plans", { query: { on: localToday() } }), []);
  const [offering, setOffering] = useState("");
  const [writing, setWriting] = useState<SchemeTopic | null>(null);
  const items = d.data?.items ?? [];
  useEffect(() => {
    if (!offering && items.length) setOffering(items[0]!.offering_id);
  }, [items, offering]);
  if (d.loading && !d.data) return <Loading />;
  if (d.error) return <ErrorNote error={d.error} />;
  if (!items.length) return <Empty title="No subjects">You are not assigned to teach any subject this term.</Empty>;
  const x = items.find((i) => i.offering_id === offering) ?? items[0]!;
  return (
    <>
      <div className="filters">
        <Field label="Subject">
          {(id) => (
            <select id={id} value={x.offering_id} onChange={(e) => (setOffering(e.target.value), setWriting(null))}>
              {items.map((i) => (
                <option key={i.offering_id} value={i.offering_id}>
                  {i.subject} · {i.class_name}
                </option>
              ))}
            </select>
          )}
        </Field>
      </div>
      <p className="small muted">
        {x.term_name}
        {x.week_now ? `, week ${x.week_now} of ${x.weeks}` : ", not started yet"}.
      </p>
      {!x.in_curriculum && <p className="note-warn">This subject is not in the class's curriculum, so it has no scheme of work.</p>}
      {x.in_curriculum && !x.topics.length && <Empty title="No scheme of work yet">The curriculum authority has not written this term's topics.</Empty>}
      {writing ? (
        <PlanForm offeringId={x.offering_id} topic={writing} onDone={() => (setWriting(null), d.reload())} />
      ) : (
        x.topics.length > 0 && (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Week</th>
                  <th>Topic</th>
                  <th>Plan</th>
                  <th>Lessons</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {x.topics.map((t) => (
                  <tr key={t.topic.id}>
                    <td>{t.topic.week_no}</td>
                    <td>
                      {t.topic.title}
                      {t.topic.outcomes && <div className="small muted">{t.topic.outcomes}</div>}
                    </td>
                    <td>{t.status ? <span className={`status ${planTone(t.status)}`}>{PLAN_STATUS[t.status]}</span> : <span className="muted">Not planned</span>}</td>
                    <td>{t.taught || "—"}</td>
                    <td className="row wrap">
                      {mayEdit(t.status) && (
                        <Button kind="quiet" onClick={() => setWriting(t.topic)}>
                          {t.status ? "Edit" : "Plan"}
                        </Button>
                      )}
                      {t.plan_id && (
                        <Button kind="quiet" onClick={() => onOpen(t.plan_id!)}>
                          View
                        </Button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )
      )}
    </>
  );
}

function PlanForm({ offeringId, topic, onDone }: { offeringId: string; topic: SchemeTopic; onDone: () => void }) {
  const path = `/v1/offerings/${offeringId}/topics/${topic.id}/plan`;
  const existing = useLoad(() => api<Plan | null>(path), [path]);
  const [f, setF] = useState({ objectives: "", activities: "", resources: "", assessment: "" });
  useEffect(() => {
    const p = existing.data;
    if (p) setF({ objectives: p.objectives, activities: p.activities, resources: p.resources ?? "", assessment: p.assessment ?? "" });
  }, [existing.data]);
  const body = () => ({ objectives: f.objectives, activities: f.activities, resources: f.resources || null, assessment: f.assessment || null });
  const save = useAction(() => api<Plan>(path, { method: "PUT", json: body() }), onDone);
  const submit = useAction(async () => {
    const p = await api<Plan>(path, { method: "PUT", json: body() });
    return api<Plan>(`/v1/lesson-plans/${p.id}/submit`, { method: "POST" });
  }, onDone);
  if (existing.loading && !existing.data) return <Loading />;
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  return (
    <section className="panel stack" aria-label="Lesson plan">
      <h2>
        Week {topic.week_no}: {topic.title}
      </h2>
      {topic.outcomes && <p className="small muted">Learners should: {topic.outcomes}</p>}
      {existing.data?.status === "returned" && existing.data.decision_note && (
        <p className="note-warn">
          Returned by {existing.data.decided_by ?? "the head"}: {existing.data.decision_note}
        </p>
      )}
      <Field label="Objectives" hint="What learners will know or be able to do. 10 to 2,000 characters.">
        {(id) => <textarea id={id} rows={3} value={f.objectives} onChange={set("objectives")} maxLength={2000} />}
      </Field>
      <Field label="Activities" hint="How the lesson runs. 10 to 4,000 characters.">
        {(id) => <textarea id={id} rows={5} value={f.activities} onChange={set("activities")} maxLength={4000} />}
      </Field>
      <Field label="Resources">{(id) => <input id={id} value={f.resources} onChange={set("resources")} maxLength={1000} />}</Field>
      <Field label="How learning is checked">{(id) => <input id={id} value={f.assessment} onChange={set("assessment")} maxLength={1000} />}</Field>
      <ErrorNote error={save.error ?? submit.error} />
      <div className="row wrap">
        <Button busy={submit.busy} onClick={() => void submit.run()}>
          Send to the head
        </Button>
        <Button kind="quiet" busy={save.busy} onClick={() => void save.run()}>
          Save draft
        </Button>
        <Button kind="quiet" onClick={onDone}>
          Cancel
        </Button>
      </div>
    </section>
  );
}

function ToApprove({ onOpen }: { onOpen: (planId: string) => void }) {
  const d = useLoad(() => api<Items<Plan>>("/v1/lesson-plans"), []);
  if (d.loading && !d.data) return <Loading />;
  if (d.error) return <ErrorNote error={d.error} />;
  const items = d.data?.items ?? [];
  if (!items.length) return <Empty title="No plans waiting">Plans sent by teachers appear here.</Empty>;
  return (
    <div className="table-wrap">
      <table className="table">
        <thead>
          <tr>
            <th>Subject</th>
            <th>Topic</th>
            <th>Teacher</th>
            <th>Sent</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {items.map((p) => (
            <tr key={p.id}>
              <td>
                {p.subject} · {p.class_name}
              </td>
              <td>
                Week {p.week_no}: {p.topic}
              </td>
              <td>{p.author ?? "—"}</td>
              <td>{p.submitted_at ? when(p.submitted_at) : "—"}</td>
              <td>
                <Button kind="quiet" onClick={() => onOpen(p.id)}>
                  Review
                </Button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function PlanView({ id, approver, onBack }: { id: string; approver: boolean; onBack: () => void }) {
  const s = useSession();
  const d = useLoad(() => api<Plan>(`/v1/lesson-plans/${id}`), [id]);
  const [note, setNote] = useState("");
  const [reason, setReason] = useState("");
  const decide = useAction((approve: boolean) => api<Plan>(`/v1/lesson-plans/${id}/decision`, { method: "POST", json: { approve, note: note || null } }), () => d.reload());
  const reopen = useAction(() => api<Plan>(`/v1/lesson-plans/${id}/reopen`, { method: "POST", json: { reason } }), () => d.reload());
  if (d.loading && !d.data) return <Loading />;
  if (d.error) return <ErrorNote error={d.error} />;
  const p = d.data!;
  const mine = p.author_user_id === s.me?.user_id;
  return (
    <section className="panel stack" aria-label="Lesson plan">
      <div className="row wrap between">
        <h2>
          {p.subject} · {p.class_name} · Week {p.week_no}: {p.topic}
        </h2>
        <span className={`status ${planTone(p.status)}`}>{PLAN_STATUS[p.status]}</span>
      </div>
      <Dl
        rows={[
          ["Objectives", p.objectives],
          ["Activities", <span style={{ whiteSpace: "pre-wrap" }}>{p.activities}</span>],
          ["Resources", p.resources ?? "—"],
          ["How learning is checked", p.assessment ?? "—"],
          ["Teacher", p.author ?? "—"],
          ...(p.decision_note ? ([["Head's note", p.decision_note]] as [string, string][]) : []),
        ]}
      />
      {p.status === "submitted" && approver && !mine && (
        <>
          <Field label="Note to the teacher" hint="Needed when you return the plan.">
            {(fid) => <input id={fid} value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} />}
          </Field>
          <ErrorNote error={decide.error} />
          <div className="row wrap">
            <Button busy={decide.busy} onClick={() => void decide.run(true)}>
              Approve
            </Button>
            <Button kind="quiet" busy={decide.busy} onClick={() => void decide.run(false)}>
              Return with the note
            </Button>
          </div>
        </>
      )}
      {p.status === "submitted" && mine && <p className="small muted">You wrote this plan, so someone else approves it.</p>}
      {p.status === "approved" && (
        <>
          <Field label="Why reopen it?" hint="An approved plan is locked. Reopening sends it back to draft.">
            {(fid) => <input id={fid} value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} />}
          </Field>
          <ErrorNote error={reopen.error} />
          <Button kind="quiet" busy={reopen.busy} onClick={() => void reopen.run()}>
            Reopen
          </Button>
        </>
      )}
      <h3>History</h3>
      <ol className="small">
        {p.events.map((e, i) => (
          <li key={i}>
            {when(e.at)} · {e.action} by {e.by ?? "—"}
            {e.note ? `: ${e.note}` : ""} <span className="muted">({e.content_sha256.slice(0, 12)})</span>
          </li>
        ))}
      </ol>
      <div>
        <Button kind="quiet" onClick={onBack}>
          Back
        </Button>
      </div>
    </section>
  );
}

// --------------------------------------------------------------------------- oversight

export function CurriculumOversightPage() {
  const s = useSession();
  const { parts, term, setTerm } = useTerm();
  const inst = s.institution?.id;
  const d = useLoad(
    () => (inst && term ? api<Oversight>(`/v1/institutions/${inst}/curriculum-oversight`, { query: { term_id: term } }) : Promise.resolve(null)),
    [inst, term],
  );
  const [onlyFlagged, setOnlyFlagged] = useState(true);
  const [statement, setStatement] = useState("");
  const sign = useAction(
    () => api(`/v1/institutions/${inst}/term-reviews`, { method: "POST", json: { term_id: term, statement } }),
    () => (setStatement(""), d.reload()),
  );
  if (!inst) return <NeedInstitution />;
  const v = d.data;
  const rows = (v?.rows ?? []).filter((r) => !onlyFlagged || r.flags.length);
  return (
    <div className="page">
      <PageHead eyebrow="Curriculum" title="Curriculum oversight" />
      <p className="small muted">
        Every class's subject against its scheme of work: what is due, what was taught at lesson registers, lessons taught without an approved plan, and lessons taken by someone other than the teacher.
      </p>
      <div className="filters">
        <TermPicker parts={parts} term={term} setTerm={setTerm} />
        <Field label="Show">
          {(id) => (
            <select id={id} value={onlyFlagged ? "flagged" : "all"} onChange={(e) => setOnlyFlagged(e.target.value === "flagged")}>
              <option value="flagged">Subjects with findings</option>
              <option value="all">All subjects</option>
            </select>
          )}
        </Field>
      </div>
      {d.loading && !v && <Loading />}
      <ErrorNote error={d.error} />
      {v && (
        <>
          <p role="status">
            <strong>{v.findings}</strong> finding{v.findings === 1 ? "" : "s"} · {v.term_name}
            {v.week_now ? `, week ${v.week_now} of ${v.weeks}` : ", not started"}
          </p>
          {!rows.length && <Empty title="No findings">Every subject is on track.</Empty>}
          {rows.length > 0 && (
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Subject</th>
                    <th>Teacher</th>
                    <th>Coverage</th>
                    <th>Lessons</th>
                    <th>Findings</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r) => (
                    <tr key={r.offering_id}>
                      <td>
                        {r.subject} · {r.class_name}
                      </td>
                      <td>{r.teachers.join(", ") || "—"}</td>
                      <td>
                        {coverage(r)}
                        {r.untaught_due.length > 0 && <div className="small muted">Not yet: {r.untaught_due.join("; ")}</div>}
                      </td>
                      <td>
                        {r.registers}
                        {r.cover ? ` (${r.cover} cover)` : ""}
                        {r.last_register && <div className="small muted">last {r.last_register}</div>}
                      </td>
                      <td>
                        <ul className="small">
                          {r.flags.map((f) => (
                            <li key={f}>{v.flag_labels[f] ?? f}</li>
                          ))}
                        </ul>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {v.waiting.length > 0 && (
            <section className="stack" aria-label="Plans waiting">
              <h2>Plans waiting for a decision</h2>
              <ul>
                {v.waiting.map((w) => (
                  <li key={w.id}>
                    <Link to={`/lesson-plans?tab=approve&plan=${w.id}`}>
                      {w.subject} · {w.class_name}: {w.topic}
                    </Link>{" "}
                    by {w.author ?? "—"}, {w.days} day{w.days === 1 ? "" : "s"}
                    {w.overdue && <strong> (overdue)</strong>}
                  </li>
                ))}
              </ul>
            </section>
          )}
          {v.cover_lessons.length > 0 && (
            <section className="stack" aria-label="Cover lessons">
              <h2>Lessons taken by someone else</h2>
              <ul className="small">
                {v.cover_lessons.map((c, i) => (
                  <li key={i}>
                    {c.on_date}, period {c.period_no}: {c.subject} · {c.class_name}, by {c.taken_by ?? "—"} — {c.reason}
                  </li>
                ))}
              </ul>
            </section>
          )}
          {v.untaught_exams.length > 0 && (
            <section className="stack" aria-label="Untaught exam subjects">
              <h2>Exam subjects not taught here</h2>
              <ul className="small">
                {v.untaught_exams.map((u, i) => (
                  <li key={i}>
                    {u.learner_name}, {u.exam}: {u.subject} — {u.reason} ({u.by ?? "—"})
                  </li>
                ))}
              </ul>
            </section>
          )}
          {s.can("lesson_plan:approve") && (
            <section className="panel stack" aria-label="Sign off the term">
              <h2>Sign off the term</h2>
              <p className="small muted">Your statement is kept with the findings as they stand now.</p>
              <Field label="Statement" hint="10 to 1,000 characters.">
                {(id) => <textarea id={id} rows={3} value={statement} onChange={(e) => setStatement(e.target.value)} maxLength={1000} />}
              </Field>
              <ErrorNote error={sign.error} />
              <div>
                <Button busy={sign.busy} onClick={() => void sign.run()}>
                  Sign off
                </Button>
              </div>
            </section>
          )}
          {v.reviews.length > 0 && (
            <section className="stack" aria-label="Sign-offs">
              <h2>Sign-offs</h2>
              <ul>
                {v.reviews.map((r) => (
                  <li key={r.id}>
                    {when(r.at)}, {r.by ?? "—"} ({r.findings} findings): {r.statement}
                  </li>
                ))}
              </ul>
            </section>
          )}
        </>
      )}
    </div>
  );
}

// --------------------------------------------------------------------------- schemes of work

export function SchemesPage() {
  const s = useSession();
  const versions = useLoad(() => api<Items<CurriculumVersion>>("/v1/curricula"), []);
  const years = useYears();
  const [version, setVersion] = useState("");
  const [year, setYear] = useState("");
  const [entry, setEntry] = useState<EntryScheme | null>(null);
  const vs = versions.data?.items ?? [];
  const ys = years.data?.items ?? [];
  useEffect(() => {
    if (!version && vs.length) setVersion(vs[0]!.version_id);
  }, [vs, version]);
  useEffect(() => {
    if (!year && ys.length) setYear(ys[0]!.code);
  }, [ys, year]);
  const list = useLoad(
    () => (version && year ? api<Items<EntryScheme>>(`/v1/curricula/${version}/years/${year}/scheme`) : Promise.resolve({ items: [] as EntryScheme[] })),
    [version, year],
  );
  return (
    <div className="page">
      <PageHead eyebrow="Curriculum" title="Schemes of work" />
      <p className="small muted">The topics of each subject, term by term. Lesson plans and lesson registers name a topic from here.</p>
      <div className="filters">
        <Field label="Curriculum">
          {(id) => (
            <select id={id} value={version} onChange={(e) => (setVersion(e.target.value), setEntry(null))}>
              {vs.map((v) => (
                <option key={v.version_id} value={v.version_id}>
                  {v.name} (version {v.version})
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label="Class year">
          {(id) => (
            <select id={id} value={year} onChange={(e) => (setYear(e.target.value), setEntry(null))}>
              {ys.map((y) => (
                <option key={y.code} value={y.code}>
                  {y.name}
                </option>
              ))}
            </select>
          )}
        </Field>
      </div>
      <ErrorNote error={versions.error ?? list.error} />
      {entry ? (
        <EntryTopics entry={entry} canWrite={s.can("scheme:manage")} onBack={() => (setEntry(null), list.reload())} />
      ) : (
        <>
          {list.loading && !list.data && <Loading />}
          {list.data && !list.data.items.length && <Empty title="No subjects">This curriculum lists no subjects for the year.</Empty>}
          {(list.data?.items.length ?? 0) > 0 && (
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Subject</th>
                    <th>First term</th>
                    <th>Second term</th>
                    <th>Third term</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {list.data!.items.map((e) => (
                    <tr key={e.entry_id}>
                      <td>
                        {e.subject} <span className="muted small">{e.subject_code}</span>
                      </td>
                      {e.topics_by_term.map((n, i) => (
                        <td key={i}>{n ? `${n} topic${n === 1 ? "" : "s"}` : "—"}</td>
                      ))}
                      <td>
                        <Button kind="quiet" onClick={() => setEntry(e)}>
                          Open
                        </Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </div>
  );
}

function EntryTopics({ entry, canWrite, onBack }: { entry: EntryScheme; canWrite: boolean; onBack: () => void }) {
  const d = useLoad(() => api<Items<SchemeTopic>>(`/v1/curriculum-entries/${entry.entry_id}/topics`), [entry.entry_id]);
  const [f, setF] = useState({ term: 1, week: 1, title: "", outcomes: "" });
  const add = useAction(
    () => api<SchemeTopic>(`/v1/curriculum-entries/${entry.entry_id}/topics`, { method: "POST", json: { ...f, outcomes: f.outcomes || null } }),
    () => (setF({ ...f, title: "", outcomes: "" }), d.reload()),
  );
  const remove = useAction((id: string) => api(`/v1/scheme-topics/${id}`, { method: "DELETE" }), () => d.reload());
  const items = d.data?.items ?? [];
  return (
    <section className="stack" aria-label={`${entry.subject} scheme of work`}>
      <h2>
        {entry.subject} · {entry.year_code}
      </h2>
      {d.loading && !d.data && <Loading />}
      <ErrorNote error={d.error ?? remove.error} />
      {[1, 2, 3].map((term) => {
        const ts = items.filter((t) => t.term_no === term);
        return (
          <div key={term} className="stack">
            <h3>Term {term}</h3>
            {!ts.length ? (
              <p className="small muted">No topics yet.</p>
            ) : (
              <ol>
                {ts.map((t) => (
                  <li key={t.id}>
                    Week {t.week_no}: {t.title}
                    {t.outcomes && <span className="small muted"> — {t.outcomes}</span>}{" "}
                    {canWrite && (
                      <Button kind="quiet" busy={remove.busy} onClick={() => void remove.run(t.id)}>
                        Remove
                      </Button>
                    )}
                  </li>
                ))}
              </ol>
            )}
          </div>
        );
      })}
      {canWrite && (
        <div className="panel stack">
          <h3>Add a topic</h3>
          <div className="filters">
            <Field label="Term">
              {(id) => (
                <select id={id} value={f.term} onChange={(e) => setF({ ...f, term: Number(e.target.value) })}>
                  {[1, 2, 3].map((n) => (
                    <option key={n} value={n}>
                      Term {n}
                    </option>
                  ))}
                </select>
              )}
            </Field>
            <Field label="Week">{(id) => <input id={id} type="number" min={1} max={16} value={f.week} onChange={(e) => setF({ ...f, week: Number(e.target.value) })} />}</Field>
          </div>
          <Field label="Topic">{(id) => <input id={id} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} maxLength={200} />}</Field>
          <Field label="Learning outcomes">{(id) => <input id={id} value={f.outcomes} onChange={(e) => setF({ ...f, outcomes: e.target.value })} maxLength={1000} />}</Field>
          <ErrorNote error={add.error} />
          <div>
            <Button busy={add.busy} onClick={() => void add.run()}>
              Add topic
            </Button>
          </div>
        </div>
      )}
      <div>
        <Button kind="quiet" onClick={onBack}>
          Back to subjects
        </Button>
      </div>
    </section>
  );
}
