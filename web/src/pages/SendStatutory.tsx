/**
 * SEND open items (ADR-044). The State SEND officer decides statutory assessments: whether to
 * assess, the professionals' advice, and the statutory plan, which replaces the school's plan.
 * Every reading of the profile is logged. The SENCO sends the exam boards (WAEC, NECO, NABTEB)
 * the access arrangements for each series and records each board's decision.
 */
import { useState } from "react";
import { Link, useParams } from "react-router";
import { api, download, saveBlob } from "../api";
import { useLoad } from "../session";
import { Button, Dl, Empty, ErrorNote, Field, Loading, PageHead, useAction } from "../components/ui";
import { date, dateTime } from "../format";
import type { Items } from "../types";
import {
  AGENCY,
  APPLICATION,
  ARRANGEMENT,
  NEED,
  PLAN_KIND,
  STAGE,
  STATUTORY,
  arrangementText,
  type Profile,
  type StatutoryRow,
} from "./Send";

interface Advice {
  id: string;
  agency: string;
  professional: string;
  received_on: string;
  summary: string;
  recorded_by: string | null;
}

interface StatutoryView {
  request: StatutoryRow;
  reason: string;
  advice: Advice[];
  profile: Profile;
  can_decide: boolean;
  can_issue: boolean;
}

interface BoardApplication {
  id: string;
  learner_name: string;
  candidate_number: string;
  kind: string;
  extra_time_percent: number | null;
  evidence: string;
  status: string;
  applied_at: string;
  body_reference: string | null;
  decided_on: string | null;
  note: string | null;
}

interface SeriesArrangements {
  series_id: string;
  series_name: string;
  school: string;
  centre_number: string | null;
  status: string;
  applications: BoardApplication[];
}

/** When the State's next step is due, in words. */
export function dueText(r: Pick<StatutoryRow, "status" | "decide_by" | "issue_by" | "overdue">): string {
  if (r.status === "requested") return `Decide by ${date(r.decide_by)}${r.overdue ? " (overdue)" : ""}`;
  if (r.status === "assessing") return `Issue the plan by ${date(r.issue_by)}${r.overdue ? " (overdue)" : ""}`;
  return STATUTORY[r.status] ?? r.status;
}

// --------------------------------------------------------------------------- the State's queue

export function StatutoryQueuePage() {
  const [all, setAll] = useState(false);
  const v = useLoad(() => api<Items<StatutoryRow>>(`/v1/send/statutory${all ? "?include_closed=true" : ""}`), [all]);
  return (
    <div className="page">
      <PageHead eyebrow="SEND · State" title="Statutory assessments" />
      <p className="small muted">
        Schools ask for an assessment when school support is not enough. Decide within six weeks and issue the plan within twenty (until the State confirms its own timescales). Every reading of a profile is logged.
      </p>
      <label className="row small">
        <input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} /> Show decided requests too
      </label>
      {v.loading && !v.data && <Loading />}
      <ErrorNote error={v.error} />
      {v.data && v.data.items.length === 0 && <Empty title="No requests waiting" />}
      {v.data && v.data.items.length > 0 && (
        <table className="table">
          <thead>
            <tr>
              <th>Learner</th>
              <th>School</th>
              <th>Asked</th>
              <th>Status</th>
              <th>Next</th>
            </tr>
          </thead>
          <tbody>
            {v.data.items.map((r) => (
              <tr key={r.id}>
                <td>
                  <Link to={`/send/statutory/${r.id}`}>{r.learner_name}</Link>
                </td>
                <td>{r.school}</td>
                <td>{date(r.requested_at)}</td>
                <td>{STATUTORY[r.status] ?? r.status}</td>
                <td className={r.overdue ? "tone-bad" : undefined}>{dueText(r)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

export function StatutoryPage() {
  const { id } = useParams();
  const v = useLoad(() => api<StatutoryView>(`/v1/send/statutory/${id}`), [id]);
  if (v.loading && !v.data) return <Loading />;
  if (v.error) return <ErrorNote error={v.error} />;
  const { request: r, reason, advice, profile: p } = v.data!;
  const plan = p.plans.find((x) => x.status === "active");
  return (
    <div className="page">
      <PageHead eyebrow="Statutory assessment" title={p.learner_name}>
        <Link className="btn btn-quiet" to="/send/statutory">
          All requests
        </Link>
      </PageHead>
      <p className="note-info" role="note">
        You are reading this profile for a statutory assessment. The reading is logged.
      </p>
      <section className="panel stack" aria-label="The request">
        <h2>The school's request</h2>
        <Dl
          rows={[
            ["School", `${r.school}${p.class_name ? ` · ${p.class_name}` : ""}`],
            ["Asked by", `${r.requested_by ?? "—"} · ${dateTime(r.requested_at)}`],
            ["Parents' consent", date(r.parent_consent_on)],
            ["Status", STATUTORY[r.status] ?? r.status],
            ...(["requested", "assessing"].includes(r.status) ? ([["Next", dueText(r)]] as [string, string][]) : []),
            ...(r.decision_note ? ([["Decision note", r.decision_note]] as [string, string][]) : []),
          ]}
        />
        <h3>Why</h3>
        <p className="prewrap">{reason}</p>
        <h3>Evidence</h3>
        <ul className="list">
          {r.evidence.map((x) => (
            <li key={x}>{x}</li>
          ))}
        </ul>
      </section>

      <section className="panel stack" aria-label="The learner's needs">
        <h2>Needs and support so far</h2>
        <Dl
          rows={[
            ["Main need", NEED[p.primary_need] ?? p.primary_need],
            ["Other needs", p.other_needs.length ? p.other_needs.map((x) => NEED[x] ?? x).join(", ") : "None"],
            ["Stage", STAGE[p.stage] ?? p.stage],
            ["Current plan", plan ? `${PLAN_KIND[plan.kind] ?? plan.kind}, version ${plan.version}, review due ${date(plan.review_due)}` : "None"],
            ["Exam arrangements", p.arrangements.filter((x) => !x.ended).map(arrangementText).join(", ") || "None"],
          ]}
        />
        {p.background && <p className="prewrap">{p.background}</p>}
        {plan && (
          <>
            <h3>Outcomes</h3>
            <ol>
              {plan.outcomes.map((o) => (
                <li key={o}>{o}</li>
              ))}
            </ol>
            {plan.reviews[0] && <p className="small muted">Last review {date(plan.reviews[0].held_on)}</p>}
          </>
        )}
      </section>

      {v.data!.can_decide && <Decide id={r.id} done={v.reload} />}

      {(r.status === "assessing" || advice.length > 0) && (
        <section className="panel stack" aria-label="Advice">
          <h2>Advice from professionals</h2>
          {advice.length === 0 && <Empty title="No advice recorded yet" />}
          {advice.map((a) => (
            <article key={a.id} className="card stack small">
              <strong>
                {AGENCY[a.agency] ?? a.agency} · {a.professional} · {date(a.received_on)}
              </strong>
              <p className="prewrap">{a.summary}</p>
              {a.recorded_by && <span className="muted">Recorded by {a.recorded_by}</span>}
            </article>
          ))}
          {r.status === "assessing" && <AddAdvice id={r.id} done={v.reload} />}
        </section>
      )}

      {v.data!.can_issue && <IssuePlan id={r.id} done={v.reload} />}
      {r.status === "issued" && (
        <p className="note-info" role="status">
          The statutory plan was issued. It replaced the school's plan, and the school and the parents were told.
        </p>
      )}
    </div>
  );
}

function Decide({ id, done }: { id: string; done: () => void }) {
  const [note, setNote] = useState("");
  const decide = useAction((assess: boolean) => api(`/v1/send/statutory/${id}/decide`, { json: { assess, note: note.trim() || null } }), done);
  return (
    <section className="panel stack" aria-label="Decide">
      <h2>Decide whether to assess</h2>
      <Field label="Note" hint="Required when you decline: the school and the parents are told why.">
        {(fid) => <textarea id={fid} rows={2} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />}
      </Field>
      <ErrorNote error={decide.error} />
      <div className="row">
        <Button busy={decide.busy} onClick={() => decide.run(true)}>
          Assess the learner's needs
        </Button>
        <Button kind="secondary" busy={decide.busy} onClick={() => decide.run(false)}>
          Decline
        </Button>
      </div>
    </section>
  );
}

function AddAdvice({ id, done }: { id: string; done: () => void }) {
  const [agency, setAgency] = useState("educational_psychologist");
  const [who, setWho] = useState("");
  const [on, setOn] = useState("");
  const [summary, setSummary] = useState("");
  const add = useAction(
    () => api(`/v1/send/statutory/${id}/advice`, { json: { agency, professional: who.trim(), summary: summary.trim(), received_on: on || null } }),
    () => {
      setWho("");
      setSummary("");
      done();
    },
  );
  return (
    <form
      className="stack"
      aria-label="Record advice"
      onSubmit={(e) => {
        e.preventDefault();
        void add.run();
      }}
    >
      <div className="grid-2">
        <Field label="From">
          {(fid) => (
            <select id={fid} value={agency} onChange={(e) => setAgency(e.target.value)}>
              {Object.entries(AGENCY).map(([k, t]) => (
                <option key={k} value={k}>
                  {t}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label="Professional">{(fid) => <input id={fid} maxLength={200} value={who} onChange={(e) => setWho(e.target.value)} />}</Field>
        <Field label="Received on">{(fid) => <input id={fid} type="date" value={on} onChange={(e) => setOn(e.target.value)} />}</Field>
      </div>
      <Field label="Summary of the advice">
        {(fid) => <textarea id={fid} rows={3} maxLength={4000} value={summary} onChange={(e) => setSummary(e.target.value)} />}
      </Field>
      <ErrorNote error={add.error} />
      <div className="row">
        <Button type="submit" kind="secondary" busy={add.busy}>
          Record the advice
        </Button>
      </div>
    </form>
  );
}

function IssuePlan({ id, done }: { id: string; done: () => void }) {
  const [outcomes, setOutcomes] = useState("");
  const [provision, setProvision] = useState("");
  const [review, setReview] = useState("");
  const issue = useAction(
    () =>
      api(`/v1/send/statutory/${id}/issue`, {
        json: {
          outcomes: outcomes.split("\n").map((x) => x.trim()).filter(Boolean),
          provision: provision.trim(),
          review_due: review || null,
        },
      }),
    done,
  );
  return (
    <section className="panel stack" aria-label="Issue the statutory plan">
      <h2>Issue the statutory plan</h2>
      <Field label="Outcomes" hint="One per line, up to eight.">
        {(fid) => <textarea id={fid} rows={4} value={outcomes} onChange={(e) => setOutcomes(e.target.value)} />}
      </Field>
      <Field label="Provision" hint="What the learner will receive, from whom and how often.">
        {(fid) => <textarea id={fid} rows={4} maxLength={2000} value={provision} onChange={(e) => setProvision(e.target.value)} />}
      </Field>
      <Field label="Review due" hint="Within a year. Left empty, in twelve weeks.">
        {(fid) => <input id={fid} type="date" value={review} onChange={(e) => setReview(e.target.value)} />}
      </Field>
      <ErrorNote error={issue.error} />
      <div className="row">
        <Button busy={issue.busy} onClick={() => issue.run()}>
          Issue the plan
        </Button>
      </div>
    </section>
  );
}

// --------------------------------------------------------------------------- exam boards

export function ExamArrangementsPage() {
  const v = useLoad(() => api<Items<SeriesArrangements>>("/v1/send/exam-arrangements"), []);
  return (
    <div className="page">
      <PageHead eyebrow="SEND" title="Exam access arrangements">
        <Link className="btn btn-quiet" to="/send">
          Register
        </Link>
      </PageHead>
      <p className="small muted">
        Apply for a learner's arrangement from their profile. Download the list for the board, then record what the board decided.
      </p>
      {v.loading && !v.data && <Loading />}
      <ErrorNote error={v.error} />
      {v.data && v.data.items.length === 0 && <Empty title="No exam series open" />}
      {v.data?.items.map((x) => (
        <SeriesPanel key={x.series_id} x={x} done={v.reload} />
      ))}
    </div>
  );
}

function SeriesPanel({ x, done }: { x: SeriesArrangements; done: () => void }) {
  const list = useAction(async () => {
    const f = await download(`/v1/send/exam-arrangements/${x.series_id}/arrangements.csv`);
    saveBlob(f.blob, f.name);
  });
  return (
    <section className="panel stack" aria-label={x.series_name}>
      <div className="row">
        <h2>{x.series_name}</h2>
        <span className="muted">
          {x.school}
          {x.centre_number && ` · centre ${x.centre_number}`}
        </span>
      </div>
      {x.applications.length === 0 && <Empty title="No applications" />}
      {x.applications.length > 0 && (
        <>
          <table className="table">
            <thead>
              <tr>
                <th>Candidate</th>
                <th>Arrangement</th>
                <th>Evidence</th>
                <th>Status</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {x.applications.map((a) => (
                <tr key={a.id}>
                  <td>
                    {a.learner_name}
                    <div className="small muted">{a.candidate_number}</div>
                  </td>
                  <td>{a.kind === "extra_time" ? arrangementText(a) : (ARRANGEMENT[a.kind] ?? a.kind)}</td>
                  <td className="small">{a.evidence}</td>
                  <td>
                    {APPLICATION[a.status] ?? a.status}
                    {a.body_reference && <div className="small muted">{a.body_reference}</div>}
                    {a.decided_on && <div className="small muted">{date(a.decided_on)}</div>}
                    {a.note && <div className="small muted">{a.note}</div>}
                  </td>
                  <td>{a.status === "applied" && <BoardDecision id={a.id} done={done} />}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="row">
            <Button kind="secondary" busy={list.busy} onClick={() => list.run()}>
              Download the list for the board
            </Button>
          </div>
          <ErrorNote error={list.error} />
        </>
      )}
    </section>
  );
}

function BoardDecision({ id, done }: { id: string; done: () => void }) {
  const [open, setOpen] = useState(false);
  const [ref, setRef] = useState("");
  const [note, setNote] = useState("");
  const record = useAction(
    (approved: boolean) => api(`/v1/send/applications/${id}/decision`, { json: { approved, body_reference: ref.trim() || null, note: note.trim() || null } }),
    done,
  );
  if (!open)
    return (
      <button type="button" className="link" onClick={() => setOpen(true)}>
        Record the board's decision
      </button>
    );
  return (
    <div className="stack small" aria-label="The board's decision">
      <Field label="Board's reference">{(fid) => <input id={fid} maxLength={60} value={ref} onChange={(e) => setRef(e.target.value)} />}</Field>
      <Field label="Note" hint="Required if refused.">
        {(fid) => <input id={fid} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />}
      </Field>
      <ErrorNote error={record.error} />
      <div className="row">
        <Button busy={record.busy} onClick={() => record.run(true)}>
          Approved
        </Button>
        <Button kind="secondary" busy={record.busy} onClick={() => record.run(false)}>
          Refused
        </Button>
      </div>
    </div>
  );
}
