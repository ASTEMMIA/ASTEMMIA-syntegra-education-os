/**
 * SEND and inclusion (CEDA §23.2, ADR-043). The SENCO keeps the register: a profile for each
 * learner with special educational needs, a support plan the head approves, reviews against its
 * outcomes, classroom adjustments and exam access arrangements, and the specialists involved.
 * Teachers see only what to do differently, never the needs. The head and the DSL open a profile
 * only for a stated reason; every reading is logged. Parents see their own child's support.
 *
 * ADR-044: the SENCO asks the State for a statutory assessment and applies to the exam boards
 * for access arrangements; a parent agrees or disagrees with the plan; a learner reads their own.
 */
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { ApiError, api } from "../api";
import { useLoad, useSession } from "../session";
import { Button, Dl, Empty, ErrorNote, Field, Loading, PageHead, Status, useAction } from "../components/ui";
import { date, dateTime } from "../format";
import { SearchPupilPicker } from "./Safeguarding";
import type { Items } from "../types";

// --------------------------------------------------------------------------- types

interface Review {
  id: string;
  held_on: string;
  progress: { outcome: string; progress: string; comment: string | null }[];
  parent_views: string | null;
  learner_views: string | null;
  notes: string | null;
  next_review_due: string;
  recorded_by: string | null;
}

export interface Plan {
  id: string;
  version: number;
  kind: string;
  outcomes: string[];
  provision: string;
  starts_on: string;
  review_due: string;
  status: string;
  written_by: string | null;
  submitted_at: string | null;
  decided_by: string | null;
  decided_at: string | null;
  decision_note: string | null;
  reviews: Review[];
  can_edit: boolean;
  can_decide: boolean;
  responses: PlanResponse[];
}

export interface PlanResponse {
  who: string;
  response: "agreed" | "disagreed";
  comment: string | null;
  at: string;
  mine: boolean;
}

export interface Application {
  id: string;
  series_id: string;
  series_name: string;
  candidate_number: string;
  status: string;
  applied_at: string;
  body_reference: string | null;
  decided_on: string | null;
  note: string | null;
}

export interface StatutoryRow {
  id: string;
  profile_id: string;
  learner_name: string;
  school: string;
  status: string;
  requested_by: string | null;
  requested_at: string;
  parent_consent_on: string;
  evidence: string[];
  decide_by: string;
  issue_by: string;
  overdue: boolean;
  advice: number;
  decided_by: string | null;
  decided_at: string | null;
  decision_note: string | null;
  plan_id: string | null;
}

export interface Adjustment {
  id: string;
  learner_id: string;
  category: string;
  teacher_text: string;
  starts_on: string;
  ends_on: string | null;
  added_by: string | null;
  ended: boolean;
  end_reason: string | null;
}

export interface Arrangement {
  id: string;
  learner_id: string;
  kind: string;
  extra_time_percent: number | null;
  evidence: string | null;
  starts_on: string;
  ends_on: string | null;
  ended: boolean;
  end_reason: string | null;
  applications?: Application[];
}

export interface Involvement {
  id: string;
  agency: string;
  professional: string | null;
  started_on: string;
  ended_on: string | null;
  note: string | null;
}

interface Handover {
  id: string;
  profile_id: string;
  learner_name: string;
  from_school: string;
  to_school: string;
  note: string | null;
  sent_at: string;
  status: string;
}

export interface Profile {
  id: string;
  learner_id: string;
  learner_name: string;
  school: string;
  class_name: string | null;
  primary_need: string;
  other_needs: string[];
  stage: string;
  status: string;
  identified_on: string;
  background: string | null;
  opened_by: string | null;
  closed_on: string | null;
  closed_reason: string | null;
  plans: Plan[];
  adjustments: Adjustment[];
  arrangements: Arrangement[];
  involvement: Involvement[];
  access_log: { who: string; mode: string; purpose: string | null; at: string }[];
  handover: Handover | null;
  access: "manage" | "purpose" | "state";
  can_hand_over: boolean;
  statutory: StatutoryRow[];
  exam_entries: { series_id: string; series_name: string; candidate_number: string }[];
  can_request_statutory: boolean;
}

interface Row {
  id: string;
  learner_id: string;
  learner_name: string;
  class_name: string | null;
  stage: string;
  status: string;
  plan_status: string | null;
  review_due: string | null;
  review_overdue: boolean;
  adjustments: number;
}

interface Register {
  profiles: Row[];
  handovers: Handover[];
  may_open: boolean;
}

interface ApprovalRow {
  plan_id: string;
  profile_id: string;
  learner_name: string;
  version: number;
  kind: string;
  written_by: string | null;
  submitted_at: string | null;
}

interface ClassAdjustments {
  class_id: string | null;
  class_name: string;
  learners: { learner_id: string; learner_name: string; adjustments: Adjustment[]; arrangements: Arrangement[] }[];
}

interface Family {
  learner_id: string;
  learner_name: string;
  primary_need: string;
  other_needs: string[];
  stage: string;
  plan: Plan | null;
  adjustments: Adjustment[];
  arrangements: Arrangement[];
  involvement: Involvement[];
  statutory: string | null;
  can_respond: boolean;
}

// --------------------------------------------------------------------------- words

export const NEED: Record<string, string> = {
  learning: "General learning difficulty",
  specific_learning: "Specific learning difficulty (for example dyslexia)",
  speech_language: "Speech, language and communication",
  autism: "Autism",
  social_emotional: "Social, emotional and mental health",
  hearing: "Hearing impairment",
  vision: "Visual impairment",
  multi_sensory: "Multi-sensory impairment",
  physical: "Physical disability",
  medical: "Medical condition",
  other: "Other",
};
export const STAGE: Record<string, string> = {
  monitoring: "Monitoring",
  school_support: "School support",
  statutory_plan: "Statutory plan",
};
export const PLAN_KIND: Record<string, string> = {
  iep: "Individual education plan",
  isp: "Individual support plan",
  statutory: "Statutory plan",
};
export const PROGRESS: Record<string, string> = {
  not_started: "Not started",
  progressing: "Progressing",
  achieved: "Achieved",
};
export const ADJUSTMENT: Record<string, string> = {
  seating: "Seating",
  instructions: "Instructions",
  materials: "Materials",
  time: "Time",
  movement: "Movement breaks",
  sensory: "Sensory",
  communication: "Communication",
  assessment: "Tests and assessment",
  personal_care: "Personal care",
  other: "Other",
};
export const ARRANGEMENT: Record<string, string> = {
  extra_time: "Extra time",
  reader: "Reader",
  scribe: "Scribe",
  separate_room: "Separate room",
  rest_breaks: "Rest breaks",
  word_processor: "Word processor",
  enlarged_papers: "Enlarged papers",
  braille: "Braille papers",
  sign_interpreter: "Sign language interpreter",
  other: "Other",
};
export const AGENCY: Record<string, string> = {
  educational_psychologist: "Educational psychologist",
  speech_therapist: "Speech and language therapist",
  occupational_therapist: "Occupational therapist",
  physiotherapist: "Physiotherapist",
  audiologist: "Audiologist",
  eye_specialist: "Eye specialist",
  doctor: "Medical doctor",
  social_welfare: "Social welfare",
  special_school_outreach: "Special school outreach",
  other: "Other",
};
export const ACCESS_MODE: Record<string, string> = {
  senco: "SENCO",
  purpose: "Read for a reason",
  approval: "Plan approval",
  handover: "Handover",
  parent: "Parent",
  state: "State SEND officer",
  learner: "The learner",
};
export const STATUTORY: Record<string, string> = {
  requested: "With the State to decide",
  assessing: "Being assessed",
  declined: "Not assessed",
  issued: "Statutory plan issued",
  withdrawn: "Withdrawn",
};
export const APPLICATION: Record<string, string> = {
  applied: "Applied",
  approved: "Approved by the board",
  declined: "Refused by the board",
  withdrawn: "Withdrawn",
};

export function arrangementText(x: Pick<Arrangement, "kind" | "extra_time_percent">): string {
  if (x.kind === "extra_time" && x.extra_time_percent) return `Extra time (${x.extra_time_percent}%)`;
  return ARRANGEMENT[x.kind] ?? x.kind;
}

/** A support plan's status as the SENCO and the head say it. */
export function planStatusText(status: string | null): string {
  if (!status) return "No plan yet";
  return (
    {
      draft: "Draft",
      submitted: "With the head",
      returned: "Returned for changes",
      active: "Active",
      superseded: "Replaced",
      ended: "Ended",
    } as Record<string, string>
  )[status] ?? status;
}

/** A 403 from the profile that asks for a reason: the head or DSL must say why. */
export function needsReason(e: unknown): boolean {
  return e instanceof ApiError && e.status === 403 && /say why/i.test(e.detail);
}

function Options({ of }: { of: Record<string, string> }) {
  return (
    <>
      {Object.entries(of).map(([k, v]) => (
        <option key={k} value={k}>
          {v}
        </option>
      ))}
    </>
  );
}

// --------------------------------------------------------------------------- the register

export function SendPage() {
  const s = useSession();
  const scope = s.me?.active_scope_id;
  const [closed, setClosed] = useState(false);
  const reg = useLoad(() => api<Register>("/v1/send", { query: { include_closed: closed } }), [scope, closed]);
  const accept = useAction((id: string) => api(`/v1/send/handovers/${id}/accept`, { method: "POST" }), reg.reload);
  return (
    <div className="page">
      <PageHead eyebrow="Inclusion" title="SEND register">
        {s.can("send_plan:approve") && (
          <Link className="btn btn-secondary" to="/send/approvals">
            Plans to approve
          </Link>
        )}
      </PageHead>
      {reg.loading && !reg.data && <Loading />}
      <ErrorNote error={reg.error} />
      {reg.data && (
        <>
          {reg.data.handovers.length > 0 && (
            <section className="panel stack card-alert" aria-label="Handovers waiting">
              <h2>Profiles sent to this school</h2>
              <ErrorNote error={accept.error} />
              <ul className="list">
                {reg.data.handovers.map((h) => (
                  <li key={h.id} className="row">
                    <span>
                      <strong>{h.learner_name}</strong> from {h.from_school} · sent {date(h.sent_at)}
                      {h.note && <span className="muted"> · {h.note}</span>}
                    </span>
                    <Button kind="secondary" busy={accept.busy} onClick={() => accept.run(h.id)}>
                      Accept
                    </Button>
                  </li>
                ))}
              </ul>
            </section>
          )}
          {reg.data.may_open && <OpenProfile />}
          <section className="panel stack">
            <div className="row">
              <h2>Learners on the register</h2>
              <label className="small">
                <input type="checkbox" checked={closed} onChange={(e) => setClosed(e.target.checked)} /> Show closed
              </label>
            </div>
            <p className="small muted">The needs are not listed here. Open a profile to read them; the reading is logged.</p>
            {reg.data.profiles.length === 0 && <Empty title="Nobody on the register" />}
            {reg.data.profiles.length > 0 && (
              <table className="table">
                <thead>
                  <tr>
                    <th>Learner</th>
                    <th>Class</th>
                    <th>Stage</th>
                    <th>Plan</th>
                    <th>Next review</th>
                    <th>Adjustments</th>
                  </tr>
                </thead>
                <tbody>
                  {reg.data.profiles.map((p) => (
                    <tr key={p.id}>
                      <td>
                        <Link to={`/send/profiles/${p.id}`}>{p.learner_name}</Link>
                        {p.status === "closed" && <span className="muted"> · closed</span>}
                      </td>
                      <td>{p.class_name ?? "—"}</td>
                      <td>{STAGE[p.stage] ?? p.stage}</td>
                      <td>{planStatusText(p.plan_status)}</td>
                      <td>
                        {p.review_due ? date(p.review_due) : "—"}
                        {p.review_overdue && <span className="status tone-bad"> Overdue</span>}
                      </td>
                      <td>{p.adjustments}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>
        </>
      )}
    </div>
  );
}

function OpenProfile() {
  const go = useNavigate();
  const [learner, setLearner] = useState<{ id: string; name: string } | null>(null);
  const [need, setNeed] = useState("learning");
  const [stage, setStage] = useState("monitoring");
  const [background, setBackground] = useState("");
  const open = useAction(
    () =>
      api<Profile>("/v1/send/profiles", {
        json: { learner_id: learner!.id, primary_need: need, stage, background: background.trim() || null },
      }),
    (p) => go(`/send/profiles/${p.id}`),
  );
  return (
    <section className="panel stack" aria-label="Add a learner">
      <h2>Add a learner to the register</h2>
      {!learner && <SearchPupilPicker onPick={(p) => setLearner({ id: p.id, name: p.name })} />}
      {learner && (
        <form
          className="stack"
          onSubmit={(e) => {
            e.preventDefault();
            void open.run();
          }}
        >
          <p>
            <strong>{learner.name}</strong>{" "}
            <button type="button" className="link" onClick={() => setLearner(null)}>
              Choose someone else
            </button>
          </p>
          <div className="grid-2">
            <Field label="Main need">
              {(id) => (
                <select id={id} value={need} onChange={(e) => setNeed(e.target.value)}>
                  <Options of={NEED} />
                </select>
              )}
            </Field>
            <Field label="Stage">
              {(id) => (
                <select id={id} value={stage} onChange={(e) => setStage(e.target.value)}>
                  <Options of={STAGE} />
                </select>
              )}
            </Field>
          </div>
          <Field label="Background" hint="Assessments, history, what helps. Kept encrypted; teachers never see it.">
            {(id) => <textarea id={id} rows={3} maxLength={4000} value={background} onChange={(e) => setBackground(e.target.value)} />}
          </Field>
          <ErrorNote error={open.error} />
          <div className="row">
            <Button type="submit" busy={open.busy}>
              Add to the register
            </Button>
          </div>
        </form>
      )}
    </section>
  );
}

// --------------------------------------------------------------------------- a profile

export function SendProfilePage() {
  const { id = "" } = useParams();
  const [purpose, setPurpose] = useState<string | null>(null);
  const v = useLoad(() => api<Profile>(`/v1/send/profiles/${id}`, { query: { purpose } }), [id, purpose]);
  if (v.loading && !v.data) return <Loading what="Opening the profile" />;
  if (needsReason(v.error)) return <ReasonGate onGive={setPurpose} />;
  if (v.error)
    return (
      <div className="page">
        <PageHead title="Profile not available" />
        <ErrorNote error={v.error} />
        <Link to="/send">Back to the register</Link>
      </div>
    );
  return <ProfileView p={v.data!} reload={v.reload} />;
}

function ReasonGate({ onGive }: { onGive: (p: string) => void }) {
  const [text, setText] = useState("");
  return (
    <div className="page narrow">
      <PageHead eyebrow="SEND profile" title="Why do you need this profile?" />
      <p>
        SEND profiles are special category information. You can read this one for a stated reason, which is kept in its
        access log with your name. The SENCO can see who has read it.
      </p>
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault();
          if (text.trim().length >= 10) onGive(text.trim());
        }}
      >
        <Field label="Reason" hint="For example: meeting the parents this afternoon about the support plan.">
          {(fid) => <textarea id={fid} value={text} onChange={(e) => setText(e.target.value)} rows={3} minLength={10} required maxLength={500} />}
        </Field>
        <div className="row">
          <Button type="submit">Open the profile</Button>
          <Link to="/" className="btn btn-quiet">
            Cancel
          </Link>
        </div>
      </form>
    </div>
  );
}

function ProfileView({ p, reload }: { p: Profile; reload: () => void }) {
  const manage = p.access === "manage" && p.status === "open";
  const current = p.plans.find((x) => ["draft", "submitted", "returned", "active"].includes(x.status));
  const writable = !p.plans.some((x) => ["draft", "submitted", "returned"].includes(x.status));
  return (
    <div className="page">
      <PageHead eyebrow="SEND profile" title={p.learner_name}>
        <Link className="btn btn-quiet" to="/send">
          Register
        </Link>
      </PageHead>
      {p.access === "purpose" && (
        <p className="note-info" role="note">
          You are reading this profile for a stated reason. The reading is logged.
        </p>
      )}
      <section className="panel stack">
        <h2>Needs</h2>
        <Dl
          rows={[
            ["School", `${p.school}${p.class_name ? ` · ${p.class_name}` : ""}`],
            ["Main need", NEED[p.primary_need] ?? p.primary_need],
            ["Other needs", p.other_needs.length ? p.other_needs.map((x) => NEED[x] ?? x).join(", ") : "None"],
            ["Stage", STAGE[p.stage] ?? p.stage],
            ["Identified", date(p.identified_on)],
            ["Opened by", p.opened_by ?? "—"],
            ...(p.status === "closed" ? ([["Closed", `${date(p.closed_on)} · ${p.closed_reason ?? ""}`]] as [string, string][]) : []),
          ]}
        />
        {p.background && (
          <>
            <h3>Background</h3>
            <p className="prewrap">{p.background}</p>
          </>
        )}
        {manage && <EditNeeds p={p} done={reload} />}
      </section>

      <section className="panel stack" aria-label="Support plan">
        <h2>Support plan</h2>
        {!current && <Empty title="No plan yet" />}
        {current && <PlanCard plan={current} manage={manage} done={reload} />}
        {manage && writable && <PlanForm profileId={p.id} done={reload} />}
        {p.plans.filter((x) => x !== current).length > 0 && (
          <details>
            <summary>Earlier plans</summary>
            {p.plans
              .filter((x) => x !== current)
              .map((x) => (
                <PlanCard key={x.id} plan={x} manage={false} done={reload} />
              ))}
          </details>
        )}
      </section>

      <section className="panel stack" aria-label="Adjustments">
        <h2>Classroom adjustments</h2>
        <p className="small muted">What the class teacher sees. The teacher is told when one is added.</p>
        {p.adjustments.length === 0 && <Empty title="None" />}
        <ul className="list">
          {p.adjustments.map((a) => (
            <li key={a.id}>
              <strong>{ADJUSTMENT[a.category] ?? a.category}:</strong> {a.teacher_text}
              <span className="muted">
                {" "}
                · from {date(a.starts_on)}
                {a.ends_on && ` to ${date(a.ends_on)}`}
                {a.added_by && ` · ${a.added_by}`}
              </span>
              {a.ended && <span className="muted"> · ended: {a.end_reason}</span>}
              {manage && !a.ended && <EndWithReason path={`/v1/send/adjustments/${a.id}/end`} done={reload} />}
            </li>
          ))}
        </ul>
        {manage && <AddAdjustment profileId={p.id} done={reload} />}
      </section>

      <section className="panel stack" aria-label="Access arrangements">
        <h2>Exam access arrangements</h2>
        {p.arrangements.length === 0 && <Empty title="None" />}
        <ul className="list">
          {p.arrangements.map((x) => (
            <li key={x.id}>
              <strong>{arrangementText(x)}</strong>
              {x.evidence && <span className="muted"> · {x.evidence}</span>}
              {x.ended && <span className="muted"> · ended: {x.end_reason}</span>}
              {manage && !x.ended && <EndWithReason path={`/v1/send/arrangements/${x.id}/end`} done={reload} />}
              {(x.applications ?? []).length > 0 && (
                <ul className="list small">
                  {(x.applications ?? []).map((a) => (
                    <li key={a.id}>
                      {a.series_name} · {APPLICATION[a.status] ?? a.status}
                      {a.body_reference && ` · ${a.body_reference}`}
                      {a.note && <span className="muted"> · {a.note}</span>}
                    </li>
                  ))}
                </ul>
              )}
              {manage && !x.ended && p.exam_entries.length > 0 && <ApplyToBoard arrangement={x} entries={p.exam_entries} done={reload} />}
            </li>
          ))}
        </ul>
        {manage && <AddArrangement profileId={p.id} done={reload} />}
        {manage && (
          <p className="small">
            <Link to="/send/exam-arrangements">Exam boards: send the lists and record decisions</Link>
          </p>
        )}
      </section>

      {(p.statutory.length > 0 || p.can_request_statutory) && (
        <section className="panel stack" aria-label="Statutory assessment">
          <h2>Statutory assessment</h2>
          <ul className="list">
            {p.statutory.map((r) => (
              <li key={r.id}>
                <strong>{STATUTORY[r.status] ?? r.status}</strong> · asked {date(r.requested_at)}
                {r.requested_by && ` by ${r.requested_by}`}
                {["requested", "assessing"].includes(r.status) && (
                  <span className="muted">
                    {" "}
                    · {r.status === "requested" ? `decision due ${date(r.decide_by)}` : `plan due ${date(r.issue_by)}`}
                    {r.overdue && " (overdue)"}
                  </span>
                )}
                {r.decision_note && <div className="small muted">{r.decision_note}</div>}
                {p.access === "manage" && ["requested", "assessing"].includes(r.status) && (
                  <EndWithReason path={`/v1/send/statutory/${r.id}/withdraw`} done={reload} label="Withdraw" />
                )}
              </li>
            ))}
          </ul>
          {manage && p.can_request_statutory && <RequestStatutory profileId={p.id} done={reload} />}
        </section>
      )}

      <section className="panel stack" aria-label="Specialists">
        <h2>Specialists involved</h2>
        {p.involvement.length === 0 && <Empty title="None recorded" />}
        <ul className="list">
          {p.involvement.map((x) => (
            <li key={x.id}>
              <strong>{AGENCY[x.agency] ?? x.agency}</strong>
              {x.professional && ` · ${x.professional}`}
              <span className="muted">
                {" "}
                · since {date(x.started_on)}
                {x.ended_on && `, until ${date(x.ended_on)}`}
              </span>
              {x.note && <div className="small muted">{x.note}</div>}
              {manage && !x.ended_on && <EndInvolvement id={x.id} done={reload} />}
            </li>
          ))}
        </ul>
        {manage && <AddInvolvement profileId={p.id} done={reload} />}
      </section>

      {p.access === "manage" && <HandoverPanel p={p} done={reload} />}

      {p.access === "manage" && (
        <section className="panel stack" aria-label="Who has read this profile">
          <h2>Who has read this profile</h2>
          {p.access_log.length === 0 && <Empty title="Nobody yet" />}
          <ul className="list small">
            {p.access_log.map((x, i) => (
              <li key={i}>
                {dateTime(x.at)} · <strong>{x.who}</strong> · {ACCESS_MODE[x.mode] ?? x.mode}
                {x.purpose && <span className="muted"> · {x.purpose}</span>}
              </li>
            ))}
          </ul>
        </section>
      )}

      {manage && <CloseProfile id={p.id} done={reload} />}
    </div>
  );
}

function EditNeeds({ p, done }: { p: Profile; done: () => void }) {
  const [open, setOpen] = useState(false);
  const [need, setNeed] = useState(p.primary_need);
  const [others, setOthers] = useState<string[]>(p.other_needs);
  const [stage, setStage] = useState(p.stage);
  const save = useAction(
    () => api(`/v1/send/profiles/${p.id}`, { method: "PATCH", json: { primary_need: need, other_needs: others.filter((x) => x !== need), stage } }),
    () => {
      setOpen(false);
      done();
    },
  );
  if (!open)
    return (
      <div className="row">
        <Button kind="secondary" onClick={() => setOpen(true)}>
          Change needs or stage
        </Button>
      </div>
    );
  return (
    <form
      className="stack"
      onSubmit={(e) => {
        e.preventDefault();
        void save.run();
      }}
    >
      <div className="grid-2">
        <Field label="Main need">
          {(id) => (
            <select id={id} value={need} onChange={(e) => setNeed(e.target.value)}>
              <Options of={NEED} />
            </select>
          )}
        </Field>
        <Field label="Stage">
          {(id) => (
            <select id={id} value={stage} onChange={(e) => setStage(e.target.value)}>
              <Options of={STAGE} />
            </select>
          )}
        </Field>
      </div>
      <fieldset className="checks">
        <legend>Other needs</legend>
        {Object.entries(NEED)
          .filter(([k]) => k !== need)
          .map(([k, v]) => (
            <label key={k}>
              <input
                type="checkbox"
                checked={others.includes(k)}
                onChange={(e) => setOthers(e.target.checked ? [...others, k] : others.filter((x) => x !== k))}
              />{" "}
              {v}
            </label>
          ))}
      </fieldset>
      <ErrorNote error={save.error} />
      <div className="row">
        <Button type="submit" busy={save.busy}>
          Save
        </Button>
        <Button type="button" kind="quiet" onClick={() => setOpen(false)}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

function PlanCard({ plan, manage, done }: { plan: Plan; manage: boolean; done: () => void }) {
  const [editing, setEditing] = useState(false);
  const submit = useAction(() => api(`/v1/send/plans/${plan.id}/submit`, { method: "POST" }), done);
  return (
    <article className="card stack">
      <div className="row">
        <h3>
          {PLAN_KIND[plan.kind] ?? plan.kind}, version {plan.version}
        </h3>
        <span className={`status tone-${plan.status === "active" ? "good" : plan.status === "returned" ? "bad" : "info"}`}>
          {planStatusText(plan.status)}
        </span>
      </div>
      {plan.status === "returned" && plan.decision_note && (
        <p className="note-error" role="note">
          The head returned it: {plan.decision_note}
        </p>
      )}
      {editing ? (
        <PlanForm plan={plan} done={() => { setEditing(false); done(); }} />
      ) : (
        <>
          <h4>Outcomes</h4>
          <ol>
            {plan.outcomes.map((o) => (
              <li key={o}>{o}</li>
            ))}
          </ol>
          <h4>Provision</h4>
          <p className="prewrap">{plan.provision}</p>
          <Dl
            rows={[
              ["Starts", date(plan.starts_on)],
              ["Review due", date(plan.review_due)],
              ["Written by", plan.written_by ?? "—"],
              ...(plan.decided_by ? ([["Decided by", `${plan.decided_by} · ${dateTime(plan.decided_at)}`]] as [string, string][]) : []),
            ]}
          />
        </>
      )}
      {manage && plan.can_edit && !editing && (
        <div className="row">
          <Button kind="secondary" onClick={() => setEditing(true)}>
            Change the plan
          </Button>
          <Button busy={submit.busy} onClick={() => submit.run()}>
            Send to the head
          </Button>
        </div>
      )}
      <ErrorNote error={submit.error} />
      {plan.responses.length > 0 && (
        <>
          <h4>Parents' responses</h4>
          <ul className="list small">
            {plan.responses.map((r, i) => (
              <li key={i}>
                <strong>{r.who}</strong> {r.response === "agreed" ? "agreed" : "disagreed"} · {dateTime(r.at)}
                {r.comment && <span className="muted"> · {r.comment}</span>}
              </li>
            ))}
          </ul>
        </>
      )}
      {plan.reviews.length > 0 && (
        <>
          <h4>Reviews</h4>
          {plan.reviews.map((r) => (
            <div key={r.id} className="stack small">
              <strong>
                {date(r.held_on)}
                {r.recorded_by && ` · ${r.recorded_by}`}
              </strong>
              <ul className="list">
                {r.progress.map((x) => (
                  <li key={x.outcome}>
                    {x.outcome}: <strong>{PROGRESS[x.progress] ?? x.progress}</strong>
                    {x.comment && <span className="muted"> · {x.comment}</span>}
                  </li>
                ))}
              </ul>
              {r.parent_views && <p>Parents: {r.parent_views}</p>}
              {r.learner_views && <p>Learner: {r.learner_views}</p>}
              {r.notes && <p className="muted">Notes: {r.notes}</p>}
              <p className="muted">Next review by {date(r.next_review_due)}</p>
            </div>
          ))}
        </>
      )}
      {manage && plan.status === "active" && <ReviewForm plan={plan} done={done} />}
    </article>
  );
}

function PlanForm({ profileId, plan, done }: { profileId?: string; plan?: Plan; done: () => void }) {
  const [open, setOpen] = useState(!!plan);
  const [kind, setKind] = useState(plan?.kind ?? "iep");
  const [outcomes, setOutcomes] = useState<string[]>(plan?.outcomes ?? ["", ""]);
  const [provision, setProvision] = useState(plan?.provision ?? "");
  const [reviewDue, setReviewDue] = useState(plan?.review_due ?? "");
  const save = useAction(() => {
    const json = { kind, outcomes: outcomes.map((x) => x.trim()).filter(Boolean), provision: provision.trim(), review_due: reviewDue || null };
    return plan
      ? api(`/v1/send/plans/${plan.id}`, { method: "PUT", json: { ...json, starts_on: plan.starts_on } })
      : api(`/v1/send/profiles/${profileId}/plans`, { json });
  }, () => {
    if (!plan) setOpen(false);
    done();
  });
  if (!open)
    return (
      <div className="row">
        <Button kind="secondary" onClick={() => setOpen(true)}>
          Write a new plan
        </Button>
      </div>
    );
  return (
    <form
      className="stack"
      aria-label={plan ? "Change the plan" : "Write a plan"}
      onSubmit={(e) => {
        e.preventDefault();
        void save.run();
      }}
    >
      <div className="grid-2">
        <Field label="Kind of plan">
          {(id) => (
            <select id={id} value={kind} onChange={(e) => setKind(e.target.value)}>
              <Options of={PLAN_KIND} />
            </select>
          )}
        </Field>
        <Field label="Review by" hint="Twelve weeks from the start if left empty.">
          {(id) => <input id={id} type="date" value={reviewDue} onChange={(e) => setReviewDue(e.target.value)} />}
        </Field>
      </div>
      <fieldset className="stack">
        <legend>Outcomes (up to eight)</legend>
        {outcomes.map((o, i) => (
          <Field key={i} label={`Outcome ${i + 1}`}>
            {(id) => <input id={id} maxLength={300} value={o} onChange={(e) => setOutcomes(outcomes.map((x, j) => (j === i ? e.target.value : x)))} />}
          </Field>
        ))}
        {outcomes.length < 8 && (
          <button type="button" className="link" onClick={() => setOutcomes([...outcomes, ""])}>
            Add an outcome
          </button>
        )}
      </fieldset>
      <Field label="Provision" hint="What the school will do, how often and who does it.">
        {(id) => <textarea id={id} rows={4} maxLength={2000} value={provision} onChange={(e) => setProvision(e.target.value)} />}
      </Field>
      <ErrorNote error={save.error} />
      <div className="row">
        <Button type="submit" busy={save.busy}>
          {plan ? "Save changes" : "Save as a draft"}
        </Button>
        <Button type="button" kind="quiet" onClick={() => (plan ? done() : setOpen(false))}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

function ReviewForm({ plan, done }: { plan: Plan; done: () => void }) {
  const [open, setOpen] = useState(false);
  const [heldOn, setHeldOn] = useState(new Date().toISOString().slice(0, 10));
  const [next, setNext] = useState("");
  const [progress, setProgress] = useState(plan.outcomes.map(() => ({ progress: "progressing", comment: "" })));
  const [parents, setParents] = useState("");
  const [learner, setLearner] = useState("");
  const [notes, setNotes] = useState("");
  const save = useAction(
    () =>
      api(`/v1/send/plans/${plan.id}/reviews`, {
        json: {
          held_on: heldOn,
          next_review_due: next,
          progress: progress.map((x) => ({ progress: x.progress, comment: x.comment.trim() || null })),
          parent_views: parents.trim() || null,
          learner_views: learner.trim() || null,
          notes: notes.trim() || null,
        },
      }),
    () => {
      setOpen(false);
      done();
    },
  );
  if (!open)
    return (
      <div className="row">
        <Button kind="secondary" onClick={() => setOpen(true)}>
          Record a review
        </Button>
      </div>
    );
  return (
    <form
      className="stack"
      aria-label="Record a review"
      onSubmit={(e) => {
        e.preventDefault();
        void save.run();
      }}
    >
      <div className="grid-2">
        <Field label="Held on">{(id) => <input id={id} type="date" value={heldOn} onChange={(e) => setHeldOn(e.target.value)} required />}</Field>
        <Field label="Next review by">{(id) => <input id={id} type="date" value={next} onChange={(e) => setNext(e.target.value)} required />}</Field>
      </div>
      {plan.outcomes.map((o, i) => (
        <div key={o} className="grid-2">
          <Field label={o}>
            {(id) => (
              <select id={id} value={progress[i]?.progress ?? "progressing"} onChange={(e) => setProgress(progress.map((x, j) => (j === i ? { ...x, progress: e.target.value } : x)))}>
                <Options of={PROGRESS} />
              </select>
            )}
          </Field>
          <Field label="Comment">
            {(id) => <input id={id} maxLength={300} value={progress[i]?.comment ?? ""} onChange={(e) => setProgress(progress.map((x, j) => (j === i ? { ...x, comment: e.target.value } : x)))} />}
          </Field>
        </div>
      ))}
      <Field label="What the parents said">{(id) => <textarea id={id} rows={2} maxLength={1000} value={parents} onChange={(e) => setParents(e.target.value)} />}</Field>
      <Field label="What the learner said">{(id) => <textarea id={id} rows={2} maxLength={1000} value={learner} onChange={(e) => setLearner(e.target.value)} />}</Field>
      <Field label="Staff notes" hint="Encrypted; not shown to parents or teachers.">
        {(id) => <textarea id={id} rows={2} maxLength={2000} value={notes} onChange={(e) => setNotes(e.target.value)} />}
      </Field>
      <ErrorNote error={save.error} />
      <div className="row">
        <Button type="submit" busy={save.busy}>
          Save the review
        </Button>
        <Button type="button" kind="quiet" onClick={() => setOpen(false)}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

function AddAdjustment({ profileId, done }: { profileId: string; done: () => void }) {
  const [category, setCategory] = useState("seating");
  const [text, setText] = useState("");
  const [until, setUntil] = useState("");
  const add = useAction(
    () => api(`/v1/send/profiles/${profileId}/adjustments`, { json: { category, teacher_text: text.trim(), ends_on: until || null } }),
    () => {
      setText("");
      setUntil("");
      done();
    },
  );
  return (
    <form
      className="stack"
      aria-label="Add an adjustment"
      onSubmit={(e) => {
        e.preventDefault();
        void add.run();
      }}
    >
      <div className="grid-2">
        <Field label="Kind of adjustment">
          {(id) => (
            <select id={id} value={category} onChange={(e) => setCategory(e.target.value)}>
              <Options of={ADJUSTMENT} />
            </select>
          )}
        </Field>
        <Field label="Until (optional)">{(id) => <input id={id} type="date" value={until} onChange={(e) => setUntil(e.target.value)} />}</Field>
      </div>
      <Field label="What the teacher should do" hint="Write it for the teacher. Do not name the need.">
        {(id) => <textarea id={id} rows={2} maxLength={500} value={text} onChange={(e) => setText(e.target.value)} />}
      </Field>
      <ErrorNote error={add.error} />
      <div className="row">
        <Button type="submit" kind="secondary" busy={add.busy}>
          Add the adjustment
        </Button>
      </div>
    </form>
  );
}

function AddArrangement({ profileId, done }: { profileId: string; done: () => void }) {
  const [kind, setKind] = useState("extra_time");
  const [percent, setPercent] = useState("25");
  const [evidence, setEvidence] = useState("");
  const add = useAction(
    () =>
      api(`/v1/send/profiles/${profileId}/arrangements`, {
        json: { kind, evidence: evidence.trim(), extra_time_percent: kind === "extra_time" ? Number(percent) : null },
      }),
    () => {
      setEvidence("");
      done();
    },
  );
  return (
    <form
      className="stack"
      aria-label="Add an access arrangement"
      onSubmit={(e) => {
        e.preventDefault();
        void add.run();
      }}
    >
      <div className="grid-2">
        <Field label="Arrangement">
          {(id) => (
            <select id={id} value={kind} onChange={(e) => setKind(e.target.value)}>
              <Options of={ARRANGEMENT} />
            </select>
          )}
        </Field>
        {kind === "extra_time" && (
          <Field label="Extra time (%)">{(id) => <input id={id} type="number" min={5} max={100} value={percent} onChange={(e) => setPercent(e.target.value)} />}</Field>
        )}
      </div>
      <Field label="Evidence" hint="The assessment it rests on, for the exam board.">
        {(id) => <input id={id} maxLength={500} value={evidence} onChange={(e) => setEvidence(e.target.value)} />}
      </Field>
      <ErrorNote error={add.error} />
      <div className="row">
        <Button type="submit" kind="secondary" busy={add.busy}>
          Add the arrangement
        </Button>
      </div>
    </form>
  );
}

function ApplyToBoard({ arrangement, entries, done }: { arrangement: Arrangement; entries: Profile["exam_entries"]; done: () => void }) {
  const taken = new Set((arrangement.applications ?? []).filter((a) => a.status !== "withdrawn").map((a) => a.series_id));
  const open = entries.filter((e) => !taken.has(e.series_id));
  const [series, setSeries] = useState(open[0]?.series_id ?? "");
  const apply = useAction(() => api(`/v1/send/arrangements/${arrangement.id}/applications`, { json: { series_id: series } }), done);
  if (open.length === 0) return null;
  return (
    <form
      className="row"
      aria-label={`Apply to the exam board for ${arrangementText(arrangement)}`}
      onSubmit={(e) => {
        e.preventDefault();
        void apply.run();
      }}
    >
      <Field label="Exam series">
        {(id) => (
          <select id={id} value={series} onChange={(e) => setSeries(e.target.value)}>
            {open.map((o) => (
              <option key={o.series_id} value={o.series_id}>
                {o.series_name} · {o.candidate_number}
              </option>
            ))}
          </select>
        )}
      </Field>
      <Button type="submit" kind="secondary" busy={apply.busy}>
        Apply to the board
      </Button>
      <ErrorNote error={apply.error} />
    </form>
  );
}

function RequestStatutory({ profileId, done }: { profileId: string; done: () => void }) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [evidence, setEvidence] = useState("");
  const [consent, setConsent] = useState("");
  const ask = useAction(
    () =>
      api(`/v1/send/profiles/${profileId}/statutory`, {
        json: {
          reason: reason.trim(),
          evidence: evidence.split("\n").map((x) => x.trim()).filter(Boolean),
          parent_consent_on: consent,
        },
      }),
    () => {
      setOpen(false);
      done();
    },
  );
  if (!open)
    return (
      <div className="row">
        <Button kind="secondary" onClick={() => setOpen(true)}>
          Ask the State for a statutory assessment
        </Button>
      </div>
    );
  return (
    <form
      className="stack"
      aria-label="Ask for a statutory assessment"
      onSubmit={(e) => {
        e.preventDefault();
        void ask.run();
      }}
    >
      <Field label="Why school support is not enough" hint="What has been tried, for how long, and what changed.">
        {(id) => <textarea id={id} rows={4} minLength={20} maxLength={4000} value={reason} onChange={(e) => setReason(e.target.value)} />}
      </Field>
      <Field label="Evidence sent with the request" hint="One item per line, up to ten.">
        {(id) => <textarea id={id} rows={3} value={evidence} onChange={(e) => setEvidence(e.target.value)} />}
      </Field>
      <Field label="Parents gave consent on">{(id) => <input id={id} type="date" value={consent} onChange={(e) => setConsent(e.target.value)} />}</Field>
      <ErrorNote error={ask.error} />
      <div className="row">
        <Button type="submit" busy={ask.busy}>
          Send to the State
        </Button>
        <Button kind="quiet" onClick={() => setOpen(false)}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

function AddInvolvement({ profileId, done }: { profileId: string; done: () => void }) {
  const [agency, setAgency] = useState("educational_psychologist");
  const [who, setWho] = useState("");
  const [note, setNote] = useState("");
  const add = useAction(
    () => api(`/v1/send/profiles/${profileId}/involvement`, { json: { agency, professional: who.trim(), note: note.trim() || null } }),
    () => {
      setWho("");
      setNote("");
      done();
    },
  );
  return (
    <form
      className="stack"
      aria-label="Add a specialist"
      onSubmit={(e) => {
        e.preventDefault();
        void add.run();
      }}
    >
      <div className="grid-2">
        <Field label="Specialist">
          {(id) => (
            <select id={id} value={agency} onChange={(e) => setAgency(e.target.value)}>
              <Options of={AGENCY} />
            </select>
          )}
        </Field>
        <Field label="Name or service">{(id) => <input id={id} maxLength={200} value={who} onChange={(e) => setWho(e.target.value)} />}</Field>
      </div>
      <Field label="Note (optional)">{(id) => <input id={id} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />}</Field>
      <ErrorNote error={add.error} />
      <div className="row">
        <Button type="submit" kind="secondary" busy={add.busy}>
          Add the specialist
        </Button>
      </div>
    </form>
  );
}

function EndWithReason({ path, done, label = "End" }: { path: string; done: () => void; label?: string }) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const end = useAction(() => api(path, { json: { reason: reason.trim() } }), done);
  if (!open)
    return (
      <>
        {" "}
        <button type="button" className="link" onClick={() => setOpen(true)}>
          {label}
        </button>
      </>
    );
  return (
    <form
      className="row"
      onSubmit={(e) => {
        e.preventDefault();
        void end.run();
      }}
    >
      <Field label="Why">{(id) => <input id={id} minLength={5} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
      <Button type="submit" kind="secondary" busy={end.busy}>
        {label === "End" ? "End it" : label}
      </Button>
      <ErrorNote error={end.error} />
    </form>
  );
}

function EndInvolvement({ id, done }: { id: string; done: () => void }) {
  const end = useAction(() => api(`/v1/send/involvement/${id}/end`, { json: {} }), done);
  return (
    <>
      {" "}
      <button type="button" className="link" disabled={end.busy} onClick={() => end.run()}>
        Ended today
      </button>
      <ErrorNote error={end.error} />
    </>
  );
}

function HandoverPanel({ p, done }: { p: Profile; done: () => void }) {
  const [note, setNote] = useState("");
  const send = useAction(() => api(`/v1/send/profiles/${p.id}/handover`, { json: { note: note.trim() || null } }), done);
  const withdraw = useAction((id: string) => api(`/v1/send/handovers/${id}/withdraw`, { method: "POST" }), done);
  if (!p.handover && !p.can_hand_over) return null;
  return (
    <section className="panel stack" aria-label="Handover">
      <h2>Handover to the new school</h2>
      {p.handover && (
        <p>
          Sent to <strong>{p.handover.to_school}</strong> on {date(p.handover.sent_at)} · <Status value={p.handover.status} />{" "}
          {p.handover.status === "sent" && (
            <Button kind="quiet" busy={withdraw.busy} onClick={() => withdraw.run(p.handover!.id)}>
              Withdraw
            </Button>
          )}
        </p>
      )}
      {p.can_hand_over && (
        <form
          className="stack"
          onSubmit={(e) => {
            e.preventDefault();
            void send.run();
          }}
        >
          <p className="small muted">{p.learner_name} has moved school. Their SENCO receives the profile, plans and reviews.</p>
          <Field label="A note for the new SENCO (optional)">
            {(id) => <textarea id={id} rows={2} maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} />}
          </Field>
          <div className="row">
            <Button type="submit" busy={send.busy}>
              Send the profile
            </Button>
          </div>
        </form>
      )}
      <ErrorNote error={send.error ?? withdraw.error} />
    </section>
  );
}

function CloseProfile({ id, done }: { id: string; done: () => void }) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const close = useAction(() => api(`/v1/send/profiles/${id}/close`, { json: { reason: reason.trim() } }), done);
  return (
    <section className="panel stack" aria-label="Take off the register">
      {!open ? (
        <div className="row">
          <Button kind="quiet" onClick={() => setOpen(true)}>
            Take off the register
          </Button>
        </div>
      ) : (
        <form
          className="stack"
          onSubmit={(e) => {
            e.preventDefault();
            void close.run();
          }}
        >
          <Field label="Why" hint="Plans end and adjustments stop. The record is kept.">
            {(fid) => <input id={fid} minLength={5} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />}
          </Field>
          <ErrorNote error={close.error} />
          <div className="row">
            <Button type="submit" kind="danger" busy={close.busy}>
              Take off the register
            </Button>
            <Button type="button" kind="quiet" onClick={() => setOpen(false)}>
              Cancel
            </Button>
          </div>
        </form>
      )}
    </section>
  );
}

// --------------------------------------------------------------------------- the head's approvals

export function SendApprovalsPage() {
  const s = useSession();
  const scope = s.me?.active_scope_id;
  const list = useLoad(() => api<Items<ApprovalRow>>("/v1/send/approvals"), [scope]);
  return (
    <div className="page">
      <PageHead eyebrow="Inclusion" title="Support plans to approve" />
      {list.loading && !list.data && <Loading />}
      <ErrorNote error={list.error} />
      {list.data && list.data.items.length === 0 && <Empty title="Nothing waiting" />}
      {list.data && list.data.items.length > 0 && (
        <ul className="list">
          {list.data.items.map((x) => (
            <li key={x.plan_id}>
              <Link to={`/send/approvals/${x.plan_id}`}>
                {x.learner_name} · {PLAN_KIND[x.kind] ?? x.kind}, version {x.version}
              </Link>
              <span className="muted">
                {" "}
                · from {x.written_by ?? "—"}, {dateTime(x.submitted_at)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function SendApprovalPage() {
  const { planId = "" } = useParams();
  const go = useNavigate();
  const v = useLoad(() => api<Profile>(`/v1/send/plans/${planId}/approval`), [planId]);
  const [note, setNote] = useState("");
  const decide = useAction((approve: boolean) => api(`/v1/send/plans/${planId}/decide`, { json: { approve, note: note.trim() || null } }), () => go("/send/approvals"));
  if (v.loading && !v.data) return <Loading what="Opening the plan" />;
  if (v.error)
    return (
      <div className="page">
        <PageHead title="Plan not available" />
        <ErrorNote error={v.error} />
        <Link to="/send/approvals">Back</Link>
      </div>
    );
  const p = v.data!;
  const plan = p.plans.find((x) => x.id === planId);
  return (
    <div className="page">
      <PageHead eyebrow="Support plan to approve" title={p.learner_name} />
      <p className="note-info" role="note">
        You are reading this profile to decide the plan. The reading is logged.
      </p>
      <section className="panel stack">
        <Dl
          rows={[
            ["Class", p.class_name ?? "—"],
            ["Main need", NEED[p.primary_need] ?? p.primary_need],
            ["Stage", STAGE[p.stage] ?? p.stage],
          ]}
        />
        {p.background && <p className="prewrap">{p.background}</p>}
      </section>
      {plan && (
        <section className="panel stack" aria-label="The plan">
          <PlanCard plan={plan} manage={false} done={v.reload} />
        </section>
      )}
      {plan?.can_decide && (
        <section className="panel stack" aria-label="Decision">
          <h2>Decision</h2>
          <Field label="Note" hint="Needed to return the plan: say what to change. On approval it goes to the SENCO.">
            {(id) => <textarea id={id} rows={2} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />}
          </Field>
          <ErrorNote error={decide.error} />
          <div className="row">
            <Button busy={decide.busy} onClick={() => decide.run(true)}>
              Approve
            </Button>
            <Button kind="secondary" busy={decide.busy} onClick={() => decide.run(false)}>
              Return for changes
            </Button>
          </div>
        </section>
      )}
      {plan && !plan.can_decide && plan.status === "submitted" && <p className="muted">You wrote this plan, so another approver must decide it.</p>}
    </div>
  );
}

// --------------------------------------------------------------------------- teachers

export function AdjustmentsPage() {
  const s = useSession();
  const scope = s.me?.active_scope_id;
  const v = useLoad(() => api<Items<ClassAdjustments>>("/v1/send/adjustments"), [scope]);
  return (
    <div className="page">
      <PageHead eyebrow="Inclusion" title="Adjustments for my learners" />
      <p className="small muted">What to do differently in lessons and tests. Ask the SENCO if anything is unclear.</p>
      {v.loading && !v.data && <Loading />}
      <ErrorNote error={v.error} />
      {v.data && v.data.items.length === 0 && <Empty title="No adjustments for your classes" />}
      {v.data?.items.map((c) => (
        <section key={c.class_id ?? "none"} className="panel stack">
          <h2>{c.class_name}</h2>
          {c.learners.map((l) => (
            <div key={l.learner_id} className="stack">
              <h3>{l.learner_name}</h3>
              <ul className="list">
                {l.adjustments.map((a) => (
                  <li key={a.id}>
                    <strong>{ADJUSTMENT[a.category] ?? a.category}:</strong> {a.teacher_text}
                    {a.ends_on && <span className="muted"> · until {date(a.ends_on)}</span>}
                  </li>
                ))}
                {l.arrangements.map((x) => (
                  <li key={x.id}>
                    <strong>In tests:</strong> {arrangementText(x)}
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </section>
      ))}
    </div>
  );
}

// --------------------------------------------------------------------------- parents

export function MySendPage() {
  const v = useLoad(() => api<Items<Family> & { learner?: boolean }>("/v1/my/send"), []);
  const learner = v.data?.learner === true;
  return (
    <div className="page">
      <PageHead eyebrow={learner ? "My support" : "My children"} title="Support at school" />
      {v.loading && !v.data && <Loading />}
      <ErrorNote error={v.error} />
      {v.data && v.data.items.length === 0 && <Empty title="Nothing to show" />}
      {v.data?.items.map((c) => (
        <section key={c.learner_id} className="panel stack">
          <h2>{c.learner_name}</h2>
          <Dl
            rows={[
              ["Main need", NEED[c.primary_need] ?? c.primary_need],
              ["Support", STAGE[c.stage] ?? c.stage],
              ...(c.statutory ? ([["Statutory assessment", STATUTORY[c.statutory] ?? c.statutory]] as [string, string][]) : []),
            ]}
          />
          {c.plan && (
            <>
              <h3>{PLAN_KIND[c.plan.kind] ?? c.plan.kind}</h3>
              <ol>
                {c.plan.outcomes.map((o) => (
                  <li key={o}>{o}</li>
                ))}
              </ol>
              <p className="prewrap">{c.plan.provision}</p>
              <p className="muted">Next review by {date(c.plan.review_due)}</p>
              {c.can_respond && <RespondToPlan plan={c.plan} done={v.reload} />}
              {c.plan.reviews.slice(0, 1).map((r) => (
                <div key={r.id} className="stack small">
                  <strong>Last review, {date(r.held_on)}</strong>
                  <ul className="list">
                    {r.progress.map((x) => (
                      <li key={x.outcome}>
                        {x.outcome}: <strong>{PROGRESS[x.progress] ?? x.progress}</strong>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </>
          )}
          {(c.adjustments.length > 0 || c.arrangements.length > 0) && (
            <>
              <h3>In class and in tests</h3>
              <ul className="list">
                {c.adjustments.map((a) => (
                  <li key={a.id}>{a.teacher_text}</li>
                ))}
                {c.arrangements.map((x) => (
                  <li key={x.id}>{arrangementText(x)}</li>
                ))}
              </ul>
            </>
          )}
          {c.involvement.length > 0 && (
            <>
              <h3>Specialists</h3>
              <ul className="list">
                {c.involvement.map((x) => (
                  <li key={x.id}>
                    {AGENCY[x.agency] ?? x.agency} · since {date(x.started_on)}
                  </li>
                ))}
              </ul>
            </>
          )}
        </section>
      ))}
    </div>
  );
}

function RespondToPlan({ plan, done }: { plan: Plan; done: () => void }) {
  const mine = plan.responses.find((r) => r.mine);
  const [comment, setComment] = useState("");
  const [changing, setChanging] = useState(!mine);
  const say = useAction(
    (agree: boolean) => api(`/v1/my/send/plans/${plan.id}/response`, { json: { agree, comment: comment.trim() || null } }),
    () => {
      setComment("");
      setChanging(false);
      done();
    },
  );
  return (
    <div className="card stack" aria-label="Your response to the plan">
      {mine && (
        <p role="status">
          You {mine.response === "agreed" ? "agreed with" : "disagreed with"} this plan on {date(mine.at)}
          {mine.comment ? `: ${mine.comment.replace(/[.!?]+$/, "")}.` : "."}
        </p>
      )}
      {changing ? (
        <>
          <Field label="Your comments" hint="If you disagree, say what you would change.">
            {(id) => <textarea id={id} rows={3} maxLength={1000} value={comment} onChange={(e) => setComment(e.target.value)} />}
          </Field>
          <ErrorNote error={say.error} />
          <div className="row">
            <Button busy={say.busy} onClick={() => say.run(true)}>
              I agree with the plan
            </Button>
            <Button kind="secondary" busy={say.busy} onClick={() => say.run(false)}>
              I disagree
            </Button>
          </div>
        </>
      ) : (
        <div className="row">
          <Button kind="quiet" onClick={() => setChanging(true)}>
            Change my response
          </Button>
        </div>
      )}
    </div>
  );
}
