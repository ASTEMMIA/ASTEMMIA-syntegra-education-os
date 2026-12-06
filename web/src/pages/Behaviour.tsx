/**
 * Behaviour, wellbeing checks and interventions (CEDA §8.6, ADR-042). Staff record good and poor
 * behaviour with points, and set warnings and detentions; the head decides exclusions and
 * suspensions. Learners say how they are each day; a low mood or a wish to talk is followed up by
 * pastoral staff. Interventions are planned with a measure, reviewed every six weeks and closed
 * with an outcome. People decide; the platform tells parents and staff.
 */
import { useState } from "react";
import { Link, useParams } from "react-router";
import { api } from "../api";
import { useLoad, useSession } from "../session";
import { Button, Dl, Empty, ErrorNote, Field, Loading, PageHead, UserPicker, useAction } from "../components/ui";
import { date, dateTime } from "../format";
import { ClassPupilPicker, SearchPupilPicker } from "./Safeguarding";
import type { Items } from "../types";

// --------------------------------------------------------------------------- types

type Kind = "positive" | "negative";
type SanctionKind = "warning" | "detention" | "internal_exclusion" | "suspension";
type Measure = "attendance_rate" | "negative_points" | "wellbeing_mood" | "none";

export interface BehaviourEvent {
  id: string;
  learner_id: string;
  learner_name: string;
  kind: Kind;
  category: string;
  points: number;
  note: string | null;
  occurred_at: string;
  class_name: string | null;
  recorded_by_name: string | null;
  withdrawn: boolean;
  withdrawn_reason: string | null;
  can_withdraw: boolean;
}

export interface Sanction {
  id: string;
  learner_id: string;
  learner_name: string;
  kind: SanctionKind;
  reason: string;
  on_date: string;
  minutes: number | null;
  days: number | null;
  status: "set" | "served" | "missed" | "cancelled";
  decided_by_name: string | null;
  parents_told: boolean;
  closing_note: string | null;
}

interface Totals {
  positive: number;
  negative: number;
  positive_30_days: number;
  negative_30_days: number;
}

interface Check {
  id: string;
  learner_id: string;
  learner_name: string;
  checked_on: string;
  given_by: "learner" | "staff";
  mood: number;
  wants_to_talk: boolean;
  note: string | null;
  flagged: boolean;
  recorded_by_name: string | null;
  followed_up_by_name: string | null;
  followed_up_at: string | null;
  follow_up_note: string | null;
}

interface InterventionRow {
  id: string;
  learner_id: string;
  learner_name: string;
  area: string;
  reason: string;
  owner_id: string;
  owner_name: string | null;
  measure: Measure;
  baseline: number | null;
  target: number | null;
  started_on: string;
  review_due: string;
  overdue: boolean;
  status: "open" | "closed";
  outcome: string | null;
  outcome_value: number | null;
}

interface InterventionView {
  intervention: InterventionRow;
  plan: string;
  current: number | null;
  closed_on: string | null;
  outcome_note: string | null;
  notes: { id: string; kind: string; on_date: string; text: string; value: number | null; recorded_by_name: string | null }[];
}

interface Watch {
  learner_id: string;
  learner_name: string;
  negative_events: number;
  open_intervention: boolean;
}

interface School {
  recent: BehaviourEvent[];
  sanctions: Sanction[];
  watch: Watch[];
}

interface LearnerView {
  learner_id: string;
  learner_name: string;
  institution_name: string;
  class_name: string | null;
  totals: Totals;
  events: BehaviourEvent[];
  sanctions: Sanction[];
  can_exclude: boolean;
  checks: Check[] | null;
  interventions: InterventionRow[] | null;
}

interface Family {
  learner_id: string;
  learner_name: string;
  totals: Totals;
  events: BehaviourEvent[];
  sanctions: Sanction[];
}

// --------------------------------------------------------------------------- words

export const POSITIVE: Record<string, string> = {
  effort: "Effort",
  achievement: "Achievement",
  kindness: "Kindness",
  leadership: "Leadership",
  community: "Helping the school",
  other: "Other",
};
export const NEGATIVE: Record<string, string> = {
  lateness: "Lateness",
  disruption: "Disrupting learning",
  homework: "Homework not done",
  uniform: "Uniform",
  unkindness: "Unkindness",
  damage: "Damage to property",
  defiance: "Refusing instructions",
  other: "Other",
};
export const SANCTION: Record<SanctionKind, string> = {
  warning: "Warning",
  detention: "Detention",
  internal_exclusion: "Internal exclusion",
  suspension: "Suspension",
};
export const AREA: Record<string, string> = {
  attendance: "Attendance",
  behaviour: "Behaviour",
  wellbeing: "Wellbeing",
  learning: "Learning",
  other: "Other",
};
export const MEASURE: Record<Measure, string> = {
  attendance_rate: "Attendance over six weeks",
  negative_points: "Behaviour points against, over six weeks",
  wellbeing_mood: "Average mood over six weeks",
  none: "Nothing measured",
};
export const OUTCOME: Record<string, string> = { met: "Met", partly_met: "Partly met", not_met: "Not met", stopped: "Stopped" };
export const MOODS = ["", "Very low", "Low", "Okay", "Good", "Very good"];

export function categoryName(e: Pick<BehaviourEvent, "kind" | "category">): string {
  return (e.kind === "positive" ? POSITIVE : NEGATIVE)[e.category] ?? e.category;
}

/** A measure as people read it: attendance as a percentage, the rest as numbers. */
export function measureText(measure: Measure, value: number | null): string {
  if (value === null || measure === "none") return "—";
  if (measure === "attendance_rate") return `${Math.round(value * 1000) / 10}%`;
  return `${Math.round(value * 10) / 10}`;
}

export function sanctionText(s: Pick<Sanction, "kind" | "minutes" | "days" | "on_date">): string {
  if (s.kind === "detention") return `${s.minutes}-minute detention on ${date(s.on_date)}`;
  if (s.kind === "suspension") return `Suspension of ${s.days} school day${s.days === 1 ? "" : "s"} from ${date(s.on_date)}`;
  return `${SANCTION[s.kind]} on ${date(s.on_date)}`;
}

function Points({ e }: { e: Pick<BehaviourEvent, "kind" | "points"> }) {
  return <span className={`status tone-${e.kind === "positive" ? "good" : "bad"}`}>{(e.kind === "positive" ? "+" : "−") + e.points}</span>;
}

// --------------------------------------------------------------------------- the school's page

export function BehaviourPage() {
  const s = useSession();
  const scope = s.me?.active_scope_id;
  const school = useLoad(() => api<School>("/v1/behaviour"), [scope]);
  return (
    <div className="page">
      <PageHead eyebrow="Behaviour" title="Behaviour">
        {s.can("wellbeing:follow_up", "intervention:manage") && (
          <Link className="btn btn-secondary" to="/wellbeing">
            Wellbeing and interventions
          </Link>
        )}
      </PageHead>
      <RecordEvent done={school.reload} />
      {school.loading && !school.data && <Loading />}
      <ErrorNote error={school.error} />
      {school.data && (
        <>
          {school.data.watch.length > 0 && (
            <section className="panel stack card-alert">
              <h2>Learners to talk to</h2>
              <p className="small muted">Three or more incidents in the last seven days. Someone should decide what happens next.</p>
              <ul className="list">
                {school.data.watch.map((w) => (
                  <li key={w.learner_id}>
                    <Link to={`/behaviour/learners/${w.learner_id}`}>{w.learner_name}</Link> · {w.negative_events} incidents
                    {w.open_intervention && <span className="muted"> · intervention open</span>}
                  </li>
                ))}
              </ul>
            </section>
          )}
          <section className="panel stack">
            <h2>Sanctions to come</h2>
            {school.data.sanctions.length === 0 && <Empty title="Nothing set" />}
            {school.data.sanctions.length > 0 && (
              <ul className="list">
                {school.data.sanctions.map((x) => (
                  <SanctionItem key={x.id} x={x} showName done={school.reload} />
                ))}
              </ul>
            )}
          </section>
          <section className="panel stack">
            <h2>Recent</h2>
            {school.data.recent.length === 0 && <Empty title="Nothing recorded yet" />}
            {school.data.recent.length > 0 && <Events items={school.data.recent} showName done={school.reload} />}
          </section>
        </>
      )}
    </div>
  );
}

function RecordEvent({ done, learner }: { done: () => void; learner?: { id: string; name: string } }) {
  const s = useSession();
  const teacher = s.cell("learner:view") === "C";
  const [pupil, setPupil] = useState<{ id: string; name: string; class_id: string | null } | null>(learner ? { ...learner, class_id: null } : null);
  const [f, setF] = useState({ kind: "positive" as Kind, category: "", points: 1, note: "" });
  const [said, setSaid] = useState("");
  const act = useAction(
    () =>
      api<BehaviourEvent>("/v1/behaviour/events", {
        json: { learner_id: pupil?.id, kind: f.kind, category: f.category, points: f.points, note: f.note || null, class_id: pupil?.class_id ?? null },
      }),
    (e) => {
      setSaid(`${e.kind === "positive" ? "+" : "−"}${e.points} ${categoryName(e).toLowerCase()} recorded for ${e.learner_name}.`);
      setF({ ...f, category: "", note: "", points: 1 });
      if (!learner) setPupil(null);
      done();
    },
  );
  const options = f.kind === "positive" ? POSITIVE : NEGATIVE;
  return (
    <form
      className="panel stack"
      onSubmit={(e) => {
        e.preventDefault();
        void act.run();
      }}
    >
      <h2>Record behaviour</h2>
      {!learner &&
        (pupil ? (
          <div className="picked">
            <span>
              For <strong>{pupil.name}</strong>
            </span>
            <button type="button" className="link" onClick={() => setPupil(null)}>
              Change
            </button>
          </div>
        ) : teacher ? (
          <ClassPupilPicker onPick={setPupil} />
        ) : (
          <SearchPupilPicker onPick={setPupil} />
        ))}
      <fieldset className="row">
        <legend className="sr">Good or poor</legend>
        <label className="check">
          <input type="radio" name="kind" checked={f.kind === "positive"} onChange={() => setF({ ...f, kind: "positive", category: "" })} /> Reward
        </label>
        <label className="check">
          <input type="radio" name="kind" checked={f.kind === "negative"} onChange={() => setF({ ...f, kind: "negative", category: "" })} /> Incident
        </label>
      </fieldset>
      <div className="grid-3">
        <Field label="What for">
          {(id) => (
            <select id={id} value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })} required>
              <option value="">Choose…</option>
              {Object.entries(options).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label="Points">
          {(id) => (
            <select id={id} value={f.points} onChange={(e) => setF({ ...f, points: Number(e.target.value) })}>
              {[1, 2, 3, 4, 5].map((n) => (
                <option key={n} value={n}>
                  {n}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label="Note" hint="Optional. What happened, briefly.">
          {(id) => <input id={id} value={f.note} maxLength={500} onChange={(e) => setF({ ...f, note: e.target.value })} />}
        </Field>
      </div>
      <ErrorNote error={act.error} />
      {said && (
        <p className="small" role="status">
          {said}
        </p>
      )}
      <div className="row">
        <Button busy={act.busy} disabled={!pupil || !f.category}>
          Record
        </Button>
      </div>
    </form>
  );
}

function Events({ items, showName, done }: { items: BehaviourEvent[]; showName?: boolean; done: () => void }) {
  return (
    <div className="table-wrap">
      <table className="table">
        <thead>
          <tr>
            <th>When</th>
            {showName && <th>Learner</th>}
            <th>Points</th>
            <th>What for</th>
            <th>Recorded by</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {items.map((e) => (
            <tr key={e.id} className={e.withdrawn ? "muted" : undefined}>
              <td>{dateTime(e.occurred_at)}</td>
              {showName && (
                <td>
                  <Link to={`/behaviour/learners/${e.learner_id}`}>{e.learner_name}</Link>
                </td>
              )}
              <td>{e.withdrawn ? <s>{e.points}</s> : <Points e={e} />}</td>
              <td>
                {categoryName(e)}
                {e.note && <span className="small muted"> · {e.note}</span>}
                {e.withdrawn && <span className="small"> · Withdrawn: {e.withdrawn_reason}</span>}
              </td>
              <td className="small">{e.recorded_by_name ?? "—"}</td>
              <td>{e.can_withdraw && <Withdraw id={e.id} done={done} />}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Withdraw({ id, done }: { id: string; done: () => void }) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const act = useAction(() => api(`/v1/behaviour/events/${id}/withdraw`, { json: { reason } }), done);
  if (!open)
    return (
      <button type="button" className="link" onClick={() => setOpen(true)}>
        Withdraw
      </button>
    );
  return (
    <form
      className="row"
      onSubmit={(e) => {
        e.preventDefault();
        void act.run();
      }}
    >
      <label className="sr" htmlFor={`w-${id}`}>
        Why withdraw
      </label>
      <input id={`w-${id}`} placeholder="Why" value={reason} minLength={5} maxLength={500} onChange={(e) => setReason(e.target.value)} required />
      <Button kind="secondary" busy={act.busy}>
        Withdraw
      </Button>
      <ErrorNote error={act.error} />
    </form>
  );
}

function SanctionItem({ x, showName, done }: { x: Sanction; showName?: boolean; done: () => void }) {
  const [note, setNote] = useState("");
  const act = useAction((status: string) => api(`/v1/behaviour/sanctions/${x.id}/close`, { json: { status, note: note || null } }), done);
  return (
    <li className="stack">
      <div>
        {showName && (
          <>
            <Link to={`/behaviour/learners/${x.learner_id}`}>{x.learner_name}</Link> ·{" "}
          </>
        )}
        <strong>{sanctionText(x)}</strong> · {x.reason}
        <span className="small muted">
          {" "}
          · set by {x.decided_by_name ?? "—"}
          {x.parents_told && " · parents told"}
          {x.status !== "set" && ` · ${x.status}`}
          {x.closing_note && `: ${x.closing_note}`}
        </span>
      </div>
      {x.status === "set" && (
        <div className="row">
          <label className="sr" htmlFor={`n-${x.id}`}>
            Note
          </label>
          <input id={`n-${x.id}`} placeholder="Note (needed if missed or cancelled)" value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} />
          {x.kind !== "warning" && (
            <>
              <Button kind="secondary" busy={act.busy} onClick={() => void act.run("served")}>
                Served
              </Button>
              <Button kind="secondary" busy={act.busy} onClick={() => void act.run("missed")}>
                Missed
              </Button>
            </>
          )}
          <Button kind="quiet" busy={act.busy} onClick={() => void act.run("cancelled")}>
            Cancel
          </Button>
        </div>
      )}
      <ErrorNote error={act.error} />
    </li>
  );
}

// --------------------------------------------------------------------------- one learner

export function BehaviourLearnerPage() {
  const { id = "" } = useParams();
  const v = useLoad(() => api<LearnerView>(`/v1/behaviour/learners/${id}`), [id]);
  if (v.loading && !v.data) return <Loading />;
  if (!v.data) return <ErrorNote error={v.error} />;
  const d = v.data;
  return (
    <div className="page">
      <PageHead eyebrow="Behaviour" title={d.learner_name} />
      <section className="panel">
        <Dl
          rows={[
            ["School", d.institution_name],
            ["Class", d.class_name ?? "—"],
            ["Reward points", `${d.totals.positive} (${d.totals.positive_30_days} in the last 30 days)`],
            ["Points against", `${d.totals.negative} (${d.totals.negative_30_days} in the last 30 days)`],
          ]}
        />
      </section>
      <RecordEvent done={v.reload} learner={{ id: d.learner_id, name: d.learner_name }} />
      <SetSanction learnerId={d.learner_id} events={d.events} canExclude={d.can_exclude} done={v.reload} />
      <section className="panel stack">
        <h2>Sanctions</h2>
        {d.sanctions.length === 0 && <Empty title="None" />}
        <ul className="list">
          {d.sanctions.map((x) => (
            <SanctionItem key={x.id} x={x} done={v.reload} />
          ))}
        </ul>
      </section>
      <section className="panel stack">
        <h2>Behaviour</h2>
        {d.events.length === 0 ? <Empty title="Nothing recorded yet" /> : <Events items={d.events} done={v.reload} />}
      </section>
      <StaffCheck learnerId={d.learner_id} done={v.reload} />
      {d.checks && (
        <section className="panel stack">
          <h2>Wellbeing checks</h2>
          {d.checks.length === 0 && <Empty title="No checks yet" />}
          <ul className="list">
            {d.checks.map((c) => (
              <li key={c.id}>
                {date(c.checked_on)} · <strong>{MOODS[c.mood]}</strong> ({c.given_by === "learner" ? "said by the learner" : `recorded by ${c.recorded_by_name}`})
                {c.wants_to_talk && " · wants to talk"}
                {c.note && <span className="muted"> · {c.note}</span>}
                {c.followed_up_at && <span className="small"> · followed up by {c.followed_up_by_name}: {c.follow_up_note}</span>}
              </li>
            ))}
          </ul>
        </section>
      )}
      {d.interventions && (
        <section className="panel stack">
          <h2>Interventions</h2>
          {d.interventions.length > 0 && <InterventionTable items={d.interventions} />}
          <StartIntervention learnerId={d.learner_id} />
        </section>
      )}
    </div>
  );
}

function SetSanction({ learnerId, events, canExclude, done }: { learnerId: string; events: BehaviourEvent[]; canExclude: boolean; done: () => void }) {
  const [f, setF] = useState({ kind: "detention" as SanctionKind, reason: "", on_date: "", minutes: 30, days: 1, event_id: "" });
  const act = useAction(
    () =>
      api<Sanction>("/v1/behaviour/sanctions", {
        json: {
          learner_id: learnerId,
          kind: f.kind,
          reason: f.reason,
          on_date: f.on_date || null,
          minutes: f.kind === "detention" ? f.minutes : null,
          days: f.kind === "suspension" ? f.days : null,
          event_id: f.event_id || null,
        },
      }),
    () => {
      setF({ ...f, reason: "", event_id: "" });
      done();
    },
  );
  const incidents = events.filter((e) => e.kind === "negative" && !e.withdrawn);
  const kinds = Object.entries(SANCTION).filter(([k]) => canExclude || (k !== "internal_exclusion" && k !== "suspension"));
  return (
    <form
      className="panel stack"
      onSubmit={(e) => {
        e.preventDefault();
        void act.run();
      }}
    >
      <h2>Set a sanction</h2>
      <div className="grid-3">
        <Field label="Sanction">
          {(id) => (
            <select id={id} value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value as SanctionKind })}>
              {kinds.map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label="On" hint="Today if left empty.">
          {(id) => <input id={id} type="date" value={f.on_date} onChange={(e) => setF({ ...f, on_date: e.target.value })} />}
        </Field>
        {f.kind === "detention" && (
          <Field label="Minutes">
            {(id) => <input id={id} type="number" min={10} max={180} value={f.minutes} onChange={(e) => setF({ ...f, minutes: Number(e.target.value) })} />}
          </Field>
        )}
        {f.kind === "suspension" && (
          <Field label="School days">
            {(id) => <input id={id} type="number" min={1} max={20} value={f.days} onChange={(e) => setF({ ...f, days: Number(e.target.value) })} />}
          </Field>
        )}
      </div>
      <Field label="Reason" hint="Parents are told of detentions, exclusions and suspensions, with this reason.">
        {(id) => <input id={id} value={f.reason} minLength={5} maxLength={500} onChange={(e) => setF({ ...f, reason: e.target.value })} required />}
      </Field>
      {incidents.length > 0 && (
        <Field label="For the incident">
          {(id) => (
            <select id={id} value={f.event_id} onChange={(e) => setF({ ...f, event_id: e.target.value })}>
              <option value="">Not linked</option>
              {incidents.map((e) => (
                <option key={e.id} value={e.id}>
                  {dateTime(e.occurred_at)} · {categoryName(e)}
                </option>
              ))}
            </select>
          )}
        </Field>
      )}
      <ErrorNote error={act.error} />
      <div className="row">
        <Button busy={act.busy}>Set</Button>
      </div>
    </form>
  );
}

function MoodPicker({ value, onChange, name }: { value: number; onChange: (n: number) => void; name: string }) {
  return (
    <fieldset className="mood">
      <legend>How are they feeling?</legend>
      {[1, 2, 3, 4, 5].map((n) => (
        <label key={n} className="check">
          <input type="radio" name={name} checked={value === n} onChange={() => onChange(n)} /> {MOODS[n]}
        </label>
      ))}
    </fieldset>
  );
}

function StaffCheck({ learnerId, done }: { learnerId: string; done: () => void }) {
  const s = useSession();
  const [f, setF] = useState({ mood: 0, wants_to_talk: false, note: "" });
  const act = useAction(
    () => api("/v1/wellbeing/checks", { json: { learner_id: learnerId, mood: f.mood, wants_to_talk: f.wants_to_talk, note: f.note || null } }),
    () => {
      setF({ mood: 0, wants_to_talk: false, note: "" });
      done();
    },
  );
  if (!s.can("wellbeing:record")) return null;
  return (
    <form
      className="panel stack"
      onSubmit={(e) => {
        e.preventDefault();
        void act.run();
      }}
    >
      <h2>Wellbeing check</h2>
      <MoodPicker name="staff-mood" value={f.mood} onChange={(mood) => setF({ ...f, mood })} />
      <label className="check">
        <input type="checkbox" checked={f.wants_to_talk} onChange={(e) => setF({ ...f, wants_to_talk: e.target.checked })} /> Would like to talk to someone
      </label>
      <Field label="Note" hint="Optional. A worry about the child's safety goes to Report a concern instead.">
        {(id) => <input id={id} value={f.note} maxLength={500} onChange={(e) => setF({ ...f, note: e.target.value })} />}
      </Field>
      <ErrorNote error={act.error} />
      <div className="row">
        <Button busy={act.busy} disabled={!f.mood}>
          Record check
        </Button>
      </div>
    </form>
  );
}

// --------------------------------------------------------------------------- wellbeing and interventions

export function WellbeingPage() {
  const s = useSession();
  const scope = s.me?.active_scope_id;
  const follow = s.can("wellbeing:follow_up");
  const manage = s.can("intervention:manage");
  const [all, setAll] = useState(false);
  const checks = useLoad(() => (follow ? api<Items<Check>>("/v1/wellbeing/checks") : Promise.resolve(null)), [scope, follow]);
  const plans = useLoad(() => (manage ? api<Items<InterventionRow>>("/v1/interventions", { query: { status: all ? "all" : "open" } }) : Promise.resolve(null)), [scope, manage, all]);
  return (
    <div className="page">
      <PageHead eyebrow="Wellbeing" title="Wellbeing and interventions">
        <Link className="btn btn-secondary" to="/behaviour">
          Behaviour
        </Link>
      </PageHead>
      {follow && (
        <section className="panel stack">
          <h2>Checks to follow up</h2>
          {checks.loading && !checks.data && <Loading />}
          <ErrorNote error={checks.error} />
          {checks.data && checks.data.items.length === 0 && <Empty title="Nobody waiting" />}
          <ul className="list">
            {checks.data?.items.map((c) => (
              <FollowUp key={c.id} c={c} done={checks.reload} />
            ))}
          </ul>
        </section>
      )}
      {manage && (
        <section className="panel stack">
          <div className="row">
            <h2>Interventions</h2>
            <label className="check small">
              <input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} /> Include closed
            </label>
          </div>
          {plans.loading && !plans.data && <Loading />}
          <ErrorNote error={plans.error} />
          {plans.data && plans.data.items.length === 0 && <Empty title="No interventions">Start one from a learner's behaviour page.</Empty>}
          {plans.data && plans.data.items.length > 0 && <InterventionTable items={plans.data.items} showName />}
        </section>
      )}
    </div>
  );
}

function FollowUp({ c, done }: { c: Check; done: () => void }) {
  const [note, setNote] = useState("");
  const act = useAction(() => api(`/v1/wellbeing/checks/${c.id}/follow-up`, { json: { note } }), done);
  return (
    <li className="stack">
      <div>
        <Link to={`/behaviour/learners/${c.learner_id}`}>{c.learner_name}</Link> · {date(c.checked_on)} · <strong>{MOODS[c.mood]}</strong>
        {c.wants_to_talk && <span className="status tone-warn"> Wants to talk</span>}
        <span className="small muted"> · {c.given_by === "learner" ? "said by the learner" : `recorded by ${c.recorded_by_name}`}</span>
        {c.note && <div className="small">{c.note}</div>}
      </div>
      <form
        className="row"
        onSubmit={(e) => {
          e.preventDefault();
          void act.run();
        }}
      >
        <label className="sr" htmlFor={`f-${c.id}`}>
          What you did
        </label>
        <input id={`f-${c.id}`} placeholder="What you did" value={note} minLength={5} maxLength={500} onChange={(e) => setNote(e.target.value)} required />
        <Button kind="secondary" busy={act.busy}>
          Followed up
        </Button>
        <Link className="small" to="/report-concern">
          Report a concern
        </Link>
      </form>
      <ErrorNote error={act.error} />
    </li>
  );
}

function InterventionTable({ items, showName }: { items: InterventionRow[]; showName?: boolean }) {
  return (
    <div className="table-wrap">
      <table className="table">
        <thead>
          <tr>
            {showName && <th>Learner</th>}
            <th>Area</th>
            <th>Lead</th>
            <th>Started</th>
            <th>Baseline</th>
            <th>Target</th>
            <th>Review</th>
          </tr>
        </thead>
        <tbody>
          {items.map((r) => (
            <tr key={r.id}>
              {showName && <td>{r.learner_name}</td>}
              <td>
                <Link to={`/interventions/${r.id}`}>{AREA[r.area] ?? r.area}</Link>
              </td>
              <td className="small">{r.owner_name ?? "—"}</td>
              <td>{date(r.started_on)}</td>
              <td>{measureText(r.measure, r.baseline)}</td>
              <td>{measureText(r.measure, r.target)}</td>
              <td>
                {r.status === "closed" ? (
                  <span className="status tone-muted">Closed · {OUTCOME[r.outcome ?? ""] ?? r.outcome}</span>
                ) : r.overdue ? (
                  <span className="status tone-bad">Overdue since {date(r.review_due)}</span>
                ) : (
                  date(r.review_due)
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function StartIntervention({ learnerId }: { learnerId: string }) {
  const [open, setOpen] = useState(false);
  const [owner, setOwner] = useState<{ id: string; display_name: string; login: string } | null>(null);
  const [f, setF] = useState({ area: "behaviour", reason: "", plan: "", measure: "negative_points" as Measure, target: "" });
  const [made, setMade] = useState<InterventionView | null>(null);
  const act = useAction(
    () =>
      api<InterventionView>("/v1/interventions", {
        json: {
          learner_id: learnerId,
          area: f.area,
          reason: f.reason,
          plan: f.plan,
          measure: f.measure,
          target: f.measure === "none" || f.target === "" ? null : f.measure === "attendance_rate" ? Number(f.target) / 100 : Number(f.target),
          owner_id: owner?.id ?? null,
        },
      }),
    setMade,
  );
  if (made)
    return (
      <p role="status">
        Intervention started. <Link to={`/interventions/${made.intervention.id}`}>Open it</Link>
      </p>
    );
  if (!open)
    return (
      <div className="row">
        <Button kind="secondary" onClick={() => setOpen(true)}>
          Start an intervention
        </Button>
      </div>
    );
  return (
    <form
      className="stack"
      onSubmit={(e) => {
        e.preventDefault();
        void act.run();
      }}
    >
      <div className="grid-3">
        <Field label="Area">
          {(id) => (
            <select id={id} value={f.area} onChange={(e) => setF({ ...f, area: e.target.value })}>
              {Object.entries(AREA).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label="Measured by">
          {(id) => (
            <select id={id} value={f.measure} onChange={(e) => setF({ ...f, measure: e.target.value as Measure })}>
              {Object.entries(MEASURE).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
          )}
        </Field>
        {f.measure !== "none" && (
          <Field label="Aim for" hint={f.measure === "attendance_rate" ? "A percentage, e.g. 95" : f.measure === "wellbeing_mood" ? "1 to 5" : "Points or fewer"}>
            {(id) => <input id={id} type="number" step="any" value={f.target} onChange={(e) => setF({ ...f, target: e.target.value })} required />}
          </Field>
        )}
      </div>
      <Field label="Why">
        {(id) => <input id={id} value={f.reason} minLength={5} maxLength={500} onChange={(e) => setF({ ...f, reason: e.target.value })} required />}
      </Field>
      <Field label="The plan" hint="What will be done, by whom and how often.">
        {(id) => <textarea id={id} rows={3} value={f.plan} minLength={10} maxLength={2000} onChange={(e) => setF({ ...f, plan: e.target.value })} required />}
      </Field>
      <Field label="Lead" hint="You, unless you choose someone else who runs interventions.">
        {(id) => <UserPicker id={id} value={owner} onChange={setOwner} />}
      </Field>
      <ErrorNote error={act.error} />
      <div className="row">
        <Button busy={act.busy}>Start</Button>
      </div>
    </form>
  );
}

export function InterventionPage() {
  const { id = "" } = useParams();
  const v = useLoad(() => api<InterventionView>(`/v1/interventions/${id}`), [id]);
  const [d, setD] = useState<InterventionView | null>(null);
  const view = d ?? v.data;
  if (v.loading && !view) return <Loading />;
  if (!view) return <ErrorNote error={v.error} />;
  const r = view.intervention;
  return (
    <div className="page">
      <PageHead eyebrow={`Intervention · ${AREA[r.area] ?? r.area}`} title={r.learner_name}>
        <Link className="btn btn-secondary" to={`/behaviour/learners/${r.learner_id}`}>
          Behaviour record
        </Link>
      </PageHead>
      <section className="panel stack">
        <Dl
          rows={[
            ["Why", r.reason],
            ["Lead", r.owner_name ?? "—"],
            ["Started", date(r.started_on)],
            ["Measured by", MEASURE[r.measure]],
            ["At the start", measureText(r.measure, r.baseline)],
            ["Aim", measureText(r.measure, r.target)],
            [r.status === "open" ? "Now" : "At the close", measureText(r.measure, view.current)],
            [
              "Next review",
              r.status === "closed" ? "—" : r.overdue ? <span className="status tone-bad">Overdue since {date(r.review_due)}</span> : date(r.review_due),
            ],
            ...(r.status === "closed" ? ([["Outcome", `${OUTCOME[r.outcome ?? ""]} on ${date(view.closed_on)}: ${view.outcome_note}`]] as [string, string][]) : []),
          ]}
        />
        <h2>The plan</h2>
        <p className="prewrap">{view.plan}</p>
      </section>
      {r.status === "open" && <AddNote id={r.id} done={setD} />}
      <section className="panel stack">
        <h2>Sessions and reviews</h2>
        {view.notes.length === 0 && <Empty title="Nothing yet" />}
        <ul className="list">
          {view.notes.map((n) => (
            <li key={n.id}>
              {date(n.on_date)} · <strong>{n.kind === "review" ? "Review" : n.kind === "session" ? "Session" : "Note"}</strong>
              {n.kind === "review" && ` (${measureText(r.measure, n.value)})`} · {n.text}
              <span className="small muted"> · {n.recorded_by_name}</span>
            </li>
          ))}
        </ul>
      </section>
      {r.status === "open" && <CloseIntervention id={r.id} done={setD} />}
    </div>
  );
}

function AddNote({ id, done }: { id: string; done: (v: InterventionView) => void }) {
  const [f, setF] = useState({ kind: "session", text: "", on_date: "" });
  const act = useAction(
    () => api<InterventionView>(`/v1/interventions/${id}/notes`, { json: { kind: f.kind, text: f.text, on_date: f.on_date || null } }),
    (v) => {
      setF({ ...f, text: "" });
      done(v);
    },
  );
  return (
    <form
      className="panel stack"
      onSubmit={(e) => {
        e.preventDefault();
        void act.run();
      }}
    >
      <h2>Add to it</h2>
      <div className="grid-3">
        <Field label="What">
          {(fid) => (
            <select id={fid} value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>
              <option value="session">A session delivered</option>
              <option value="review">A review (the measure is taken)</option>
              <option value="note">A note</option>
            </select>
          )}
        </Field>
        <Field label="On" hint="Today if left empty.">
          {(fid) => <input id={fid} type="date" value={f.on_date} onChange={(e) => setF({ ...f, on_date: e.target.value })} />}
        </Field>
      </div>
      <Field label="Notes">
        {(fid) => <textarea id={fid} rows={2} value={f.text} minLength={2} maxLength={2000} onChange={(e) => setF({ ...f, text: e.target.value })} required />}
      </Field>
      <ErrorNote error={act.error} />
      <div className="row">
        <Button busy={act.busy}>Add</Button>
      </div>
    </form>
  );
}

function CloseIntervention({ id, done }: { id: string; done: (v: InterventionView) => void }) {
  const [f, setF] = useState({ outcome: "", note: "" });
  const act = useAction(() => api<InterventionView>(`/v1/interventions/${id}/close`, { json: f }), done);
  return (
    <form
      className="panel stack"
      onSubmit={(e) => {
        e.preventDefault();
        void act.run();
      }}
    >
      <h2>Close</h2>
      <p className="small muted">The measure is taken again today and kept with the outcome.</p>
      <Field label="Outcome">
        {(fid) => (
          <select id={fid} value={f.outcome} onChange={(e) => setF({ ...f, outcome: e.target.value })} required>
            <option value="">Choose…</option>
            {Object.entries(OUTCOME).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        )}
      </Field>
      <Field label="What came of it">
        {(fid) => <textarea id={fid} rows={2} value={f.note} minLength={5} maxLength={1000} onChange={(e) => setF({ ...f, note: e.target.value })} required />}
      </Field>
      <ErrorNote error={act.error} />
      <div className="row">
        <Button kind="secondary" busy={act.busy}>
          Close the intervention
        </Button>
      </div>
    </form>
  );
}

// --------------------------------------------------------------------------- parents and learners

export function MyBehaviourPage() {
  const s = useSession();
  const student = (s.me?.grants ?? []).some((g) => g.role === "STU");
  const v = useLoad(() => api<Items<Family>>("/v1/my/behaviour"), []);
  return (
    <div className="page">
      <PageHead eyebrow={student ? "Me" : "My children"} title="Behaviour" />
      {student && <CheckIn />}
      {v.loading && !v.data && <Loading />}
      <ErrorNote error={v.error} />
      {v.data && v.data.items.length === 0 && <Empty title="Nothing to show" />}
      {v.data?.items.map((c) => (
        <section key={c.learner_id} className="panel stack">
          <h2>{c.learner_name}</h2>
          <Dl
            rows={[
              ["Reward points", `${c.totals.positive} (${c.totals.positive_30_days} this month)`],
              ["Points against", `${c.totals.negative} (${c.totals.negative_30_days} this month)`],
            ]}
          />
          {c.sanctions.length > 0 && (
            <>
              <h3>Sanctions</h3>
              <ul className="list">
                {c.sanctions.map((x) => (
                  <li key={x.id}>
                    <strong>{sanctionText(x)}</strong> · {x.reason}
                    {x.status !== "set" && <span className="muted"> · {x.status}</span>}
                  </li>
                ))}
              </ul>
            </>
          )}
          <h3>Recent</h3>
          {c.events.length === 0 && <Empty title="Nothing recorded yet" />}
          <ul className="list">
            {c.events.map((e) => (
              <li key={e.id}>
                <Points e={e} /> {categoryName(e)} · {date(e.occurred_at)}
                {e.note && <span className="muted"> · {e.note}</span>}
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

function CheckIn() {
  const mine = useLoad(() => api<Items<Check>>("/v1/my/wellbeing"), []);
  const [f, setF] = useState({ mood: 0, wants_to_talk: false, note: "" });
  const act = useAction(() => api<Check>("/v1/wellbeing/checks", { json: { mood: f.mood, wants_to_talk: f.wants_to_talk, note: f.note || null } }), mine.reload);
  const today = new Date().toISOString().slice(0, 10);
  const done = mine.data?.items.find((c) => c.checked_on === today);
  if (done)
    return (
      <section className="panel stack" role="status">
        <h2>How are you today?</h2>
        <p>
          You said <strong>{(MOODS[done.mood] ?? "").toLowerCase()}</strong>.
          {done.flagged ? " Someone from the pastoral team will find you today." : " Thank you for checking in."}
        </p>
      </section>
    );
  return (
    <form
      className="panel stack"
      onSubmit={(e) => {
        e.preventDefault();
        void act.run();
      }}
    >
      <h2>How are you today?</h2>
      <fieldset className="mood">
        <legend className="sr">Your mood</legend>
        {[1, 2, 3, 4, 5].map((n) => (
          <label key={n} className="check">
            <input type="radio" name="my-mood" checked={f.mood === n} onChange={() => setF({ ...f, mood: n })} /> {MOODS[n]}
          </label>
        ))}
      </fieldset>
      <label className="check">
        <input type="checkbox" checked={f.wants_to_talk} onChange={(e) => setF({ ...f, wants_to_talk: e.target.checked })} /> I would like to talk to someone
      </label>
      <Field label="Anything you want to add" hint="Optional. Only the pastoral team reads this.">
        {(id) => <input id={id} value={f.note} maxLength={500} onChange={(e) => setF({ ...f, note: e.target.value })} />}
      </Field>
      <ErrorNote error={act.error} />
      <div className="row">
        <Button busy={act.busy} disabled={!f.mood}>
          Check in
        </Button>
      </div>
    </form>
  );
}
