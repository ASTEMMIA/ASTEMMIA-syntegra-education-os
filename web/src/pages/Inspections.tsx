/**
 * Inspection and quality assurance (CEDA §29.2, ADR-040). The State writes frameworks; an
 * inspector plans, conducts and publishes an inspection (evidence hashed when captured, a finding
 * per area); a published finding with a weakness becomes an improvement action the school answers
 * and an inspector verifies. Schools see published reports only, without the evidence.
 */
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { api } from "../api";
import { useLoad, useSession } from "../session";
import { Button, Dl, Empty, ErrorNote, Field, Loading, PageHead, Status, useAction } from "../components/ui";
import { date, dateTime } from "../format";
import { localToday } from "./Attendance";
import type { Items } from "../types";
import { VideoForm, VideoList, type VideoItem } from "../components/Video";

// --------------------------------------------------------------------------- types

interface Area {
  code: string;
  name: string;
}
interface Grade {
  code: string;
  label: string;
}
export interface Framework {
  id: string;
  code: string;
  name: string;
  authority: string;
  version: number;
  status: "draft" | "published" | "retired";
  areas: Area[];
  grades: Grade[];
  published_at: string | null;
}

export interface InspectionRow {
  id: string;
  institution_id: string;
  institution_name: string;
  framework: string;
  kind: "full" | "focused" | "follow_up";
  planned_start: string;
  planned_end: string;
  lead: string | null;
  lead_user_id: string;
  status: "planned" | "in_progress" | "submitted" | "published" | "cancelled";
  overall_grade: string | null;
  overall_label: string | null;
  published_at: string | null;
}

interface Evidence {
  id: string;
  area_code: string;
  note: string;
  latitude: number | null;
  longitude: number | null;
  captured_at: string;
  content_sha256: string;
  intact: boolean;
  recorded_by: string | null;
}

interface Finding {
  id: string;
  area_code: string;
  area: string;
  judgement: string;
  judgement_label: string;
  note: string;
  severity: Severity;
  required_action: string | null;
  due_on: string | null;
}

export interface Action {
  id: string;
  inspection_id: string;
  institution_id: string;
  institution_name: string;
  area_code: string;
  severity: Severity;
  required_action: string;
  due_on: string;
  overdue: boolean;
  owner: string | null;
  status: "open" | "done" | "verified";
  response: string | null;
  done_at: string | null;
  verified_at: string | null;
  verify_note: string | null;
}

interface InspectionView {
  row: InspectionRow;
  framework: Framework;
  follows_id: string | null;
  summary: string | null;
  cancelled_reason: string | null;
  evidence: Evidence[];
  findings: Finding[];
  actions: Action[];
  videos: VideoItem[];
}

type Severity = "none" | "minor" | "major" | "critical";

// --------------------------------------------------------------------------- helpers

export const KIND: Record<InspectionRow["kind"], string> = { full: "Full", focused: "Focused", follow_up: "Follow-up" };
export const SEVERITY: Record<Severity, string> = { none: "No weakness", minor: "Minor", major: "Major", critical: "Critical" };

/** Turn "CODE Name" lines into pairs, for writing a framework's areas or grades. */
export function parsePairs(text: string): { code: string; name: string }[] {
  return text
    .split("\n")
    .map((l) => l.trim())
    .filter(Boolean)
    .map((l) => {
      const [code, ...rest] = l.split(/\s+/);
      return { code: (code ?? "").toUpperCase(), name: rest.join(" ") };
    });
}

/** Areas of the framework with no finding yet (a full inspection judges every one). */
export function unjudged(fw: Framework, findings: Finding[]): Area[] {
  const done = new Set(findings.map((f) => f.area_code));
  return fw.areas.filter((a) => !done.has(a.code));
}

/** How an improvement action stands, in words. */
export function actionState(a: Action): string {
  if (a.status === "verified") return `Verified ${date(a.verified_at)}`;
  if (a.status === "done") return "Done, waiting for an inspector";
  if (a.overdue) return `Overdue since ${date(a.due_on)}`;
  return a.verify_note ? "Sent back by the inspector" : `Due ${date(a.due_on)}`;
}

// --------------------------------------------------------------------------- list

export function InspectionsPage() {
  const s = useSession();
  const scope = s.me?.active_scope_id;
  const list = useLoad(() => api<Items<InspectionRow>>("/v1/inspections"), [scope]);
  const acts = useLoad(() => api<Items<Action>>("/v1/inspection/actions"), [scope]);
  const fws = useLoad(() => api<Items<Framework>>("/v1/inspection/frameworks"), [scope]);
  const conduct = s.can("inspection:conduct");
  return (
    <div className="page">
      <PageHead eyebrow="Quality assurance" title="Inspections" />
      {conduct && fws.data && <PlanForm frameworks={fws.data.items.filter((f) => f.status === "published")} />}
      <section className="panel stack">
        <h2>{conduct ? "Inspections" : "Published reports"}</h2>
        {list.loading && !list.data && <Loading />}
        <ErrorNote error={list.error} />
        {list.data && list.data.items.length === 0 && <Empty title="No inspections yet" />}
        {list.data && list.data.items.length > 0 && (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Institution</th>
                  <th>Kind</th>
                  <th>Dates</th>
                  <th>Lead</th>
                  <th>Status</th>
                  <th>Overall</th>
                </tr>
              </thead>
              <tbody>
                {list.data.items.map((r) => (
                  <tr key={r.id}>
                    <td>
                      <Link to={`/inspections/${r.id}`}>{r.institution_name}</Link>
                      <div className="small muted">{r.framework}</div>
                    </td>
                    <td>{KIND[r.kind]}</td>
                    <td>
                      {date(r.planned_start)}
                      {r.planned_end !== r.planned_start ? ` to ${date(r.planned_end)}` : ""}
                    </td>
                    <td>{r.lead ?? "—"}</td>
                    <td>
                      <Status value={r.status} />
                    </td>
                    <td>{r.overall_label ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      <section className="panel stack">
        <h2>Improvement actions</h2>
        {acts.data && acts.data.items.length === 0 && <Empty title="No open improvement actions" />}
        {acts.data && acts.data.items.length > 0 && (
          <ul className="list">
            {acts.data.items.map((a) => (
              <li key={a.id}>
                <Link to={`/inspections/${a.inspection_id}`}>{a.institution_name}</Link> · {a.area_code} · {SEVERITY[a.severity]}: {a.required_action}{" "}
                <span className={`small ${a.overdue ? "tone-bad" : "muted"}`}>{actionState(a)}</span>
              </li>
            ))}
          </ul>
        )}
      </section>
      {(s.can("inspection:configure") || (fws.data?.items.length ?? 0) > 0) && fws.data && (
        <Frameworks items={fws.data.items} canConfigure={s.can("inspection:configure")} done={fws.reload} />
      )}
    </div>
  );
}

function PlanForm({ frameworks }: { frameworks: Framework[] }) {
  const s = useSession();
  const nav = useNavigate();
  const [open, setOpen] = useState(false);
  const [f, setF] = useState({ institution_id: "", framework_id: "", kind: "full", planned_start: localToday(), planned_end: localToday() });
  const act = useAction(
    () => api<InspectionRow>("/v1/inspections", { json: f }),
    (r) => nav(`/inspections/${r.id}`),
  );
  if (!open)
    return (
      <div className="row">
        <Button onClick={() => setOpen(true)} disabled={!frameworks.length}>
          Plan an inspection
        </Button>
        {!frameworks.length && <span className="small muted">The State has not published a framework yet.</span>}
      </div>
    );
  return (
    <form
      className="panel stack"
      onSubmit={(e) => {
        e.preventDefault();
        void act.run();
      }}
    >
      <h2>Plan an inspection</h2>
      <p className="small muted">You will lead it. A follow-up is planned from the published report it follows.</p>
      <div className="grid-2">
        <Field label="Institution to inspect">
          {(id) => (
            <select id={id} value={f.institution_id} onChange={(e) => setF({ ...f, institution_id: e.target.value })} required>
              <option value="">Choose…</option>
              {s.institutions.map((i) => (
                <option key={i.id} value={i.id}>
                  {i.name} · {i.lga}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label="Framework">
          {(id) => (
            <select id={id} value={f.framework_id} onChange={(e) => setF({ ...f, framework_id: e.target.value })} required>
              <option value="">Choose…</option>
              {frameworks.map((x) => (
                <option key={x.id} value={x.id}>
                  {x.name} (v{x.version})
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label="Kind">
          {(id) => (
            <select id={id} value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>
              <option value="full">Full: every area judged</option>
              <option value="focused">Focused: some areas</option>
            </select>
          )}
        </Field>
        <Field label="From">{(id) => <input id={id} type="date" value={f.planned_start} onChange={(e) => setF({ ...f, planned_start: e.target.value })} required />}</Field>
        <Field label="To">{(id) => <input id={id} type="date" value={f.planned_end} onChange={(e) => setF({ ...f, planned_end: e.target.value })} required />}</Field>
      </div>
      <ErrorNote error={act.error} />
      <div className="row">
        <Button busy={act.busy}>Plan it</Button>
        <Button type="button" kind="quiet" onClick={() => setOpen(false)}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

function Frameworks({ items, canConfigure, done }: { items: Framework[]; canConfigure: boolean; done: () => void }) {
  const [f, setF] = useState({ code: "", name: "", authority: "", areas: "", grades: "" });
  const create = useAction(
    () =>
      api("/v1/inspection/frameworks", {
        json: { code: f.code, name: f.name, authority: f.authority, areas: parsePairs(f.areas), grades: parsePairs(f.grades) },
      }),
    () => {
      setF({ code: "", name: "", authority: "", areas: "", grades: "" });
      done();
    },
  );
  const publish = useAction((id: string) => api(`/v1/inspection/frameworks/${id}/publish`, { json: {} }), done);
  return (
    <section className="panel stack">
      <h2>Frameworks</h2>
      {items.length === 0 && <Empty title="No frameworks yet" />}
      <ul className="list">
        {items.map((x) => (
          <li key={x.id} className="stack">
            <span>
              <strong>{x.name}</strong> <span className="mono small">{x.code} v{x.version}</span> · {x.authority} · <Status value={x.status} />
            </span>
            <span className="small muted">
              Areas: {x.areas.map((a) => a.name).join(", ")}. Grades, best first: {x.grades.map((g) => g.label).join(", ")}.
            </span>
            {canConfigure && x.status === "draft" && (
              <Button kind="secondary" busy={publish.busy} onClick={() => void publish.run(x.id)}>
                Publish v{x.version}
              </Button>
            )}
          </li>
        ))}
      </ul>
      <ErrorNote error={publish.error} />
      {canConfigure && (
        <form
          className="stack"
          onSubmit={(e) => {
            e.preventDefault();
            void create.run();
          }}
        >
          <h3>Write a framework, or the next version of one</h3>
          <div className="grid-2">
            <Field label="Code">{(id) => <input id={id} value={f.code} maxLength={16} onChange={(e) => setF({ ...f, code: e.target.value })} required />}</Field>
            <Field label="Name">{(id) => <input id={id} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} required />}</Field>
            <Field label="Issued by">{(id) => <input id={id} value={f.authority} onChange={(e) => setF({ ...f, authority: e.target.value })} required />}</Field>
          </div>
          <Field label="Areas judged" hint="One per line: a code, then the name. E.g. LEAD Leadership and management">
            {(id) => <textarea id={id} rows={4} value={f.areas} onChange={(e) => setF({ ...f, areas: e.target.value })} required />}
          </Field>
          <Field label="Grades, best first" hint="One per line: a code, then the label. E.g. GOOD Good">
            {(id) => <textarea id={id} rows={4} value={f.grades} onChange={(e) => setF({ ...f, grades: e.target.value })} required />}
          </Field>
          <ErrorNote error={create.error} />
          <Button busy={create.busy}>Save draft</Button>
        </form>
      )}
    </section>
  );
}

// --------------------------------------------------------------------------- one inspection

export function InspectionPage() {
  const { id } = useParams();
  const s = useSession();
  const v = useLoad(() => api<InspectionView>(`/v1/inspections/${id}`), [id]);
  if (v.loading && !v.data) return <Loading what="Loading the inspection" />;
  if (v.error) return <ErrorNote error={v.error} />;
  const d = v.data!;
  const r = d.row;
  const lead = s.me?.user_id === r.lead_user_id;
  const running = lead && r.status === "in_progress";
  return (
    <div className="page">
      <PageHead eyebrow={`${KIND[r.kind]} inspection · ${r.framework}`} title={r.institution_name}>
        <Link to="/inspections">All inspections</Link>
      </PageHead>
      <section className="panel stack">
        <Dl
          rows={[
            ["Status", <Status key="s" value={r.status} />],
            ["Dates", `${date(r.planned_start)} to ${date(r.planned_end)}`],
            ["Lead inspector", r.lead ?? "—"],
            ["Overall", r.overall_label ?? "—"],
            ["Published", r.published_at ? dateTime(r.published_at) : "—"],
            ...(d.follows_id ? ([["Follows", <Link key="f" to={`/inspections/${d.follows_id}`}>the earlier report</Link>]] as [string, React.ReactNode][]) : []),
            ...(d.cancelled_reason ? ([["Cancelled", d.cancelled_reason]] as [string, string][]) : []),
          ]}
        />
        {d.summary && <p className="report-summary">{d.summary}</p>}
        {lead && <LeadActions view={d} done={v.reload} />}
      </section>
      <section className="panel stack">
        <h2>Findings</h2>
        {d.findings.length === 0 && <Empty title="No findings recorded" />}
        {d.findings.map((f) => (
          <article key={f.id} className="finding">
            <h3>
              {f.area} <span className="small muted">· {f.judgement_label}</span>
            </h3>
            <p>{f.note}</p>
            {f.severity !== "none" && (
              <p className="small">
                <strong>{SEVERITY[f.severity]} weakness.</strong> {f.required_action} (by {date(f.due_on)})
              </p>
            )}
          </article>
        ))}
        {running && <FindingForm view={d} done={v.reload} />}
      </section>
      {(d.evidence.length > 0 || running) && (
        <section className="panel stack">
          <h2>Evidence</h2>
          <ul className="list">
            {d.evidence.map((e) => (
              <li key={e.id}>
                <span className="mono small">{e.area_code}</span> {e.note}{" "}
                <span className="small muted">
                  {dateTime(e.captured_at)}
                  {e.latitude !== null ? ` · ${e.latitude.toFixed(4)}, ${e.longitude!.toFixed(4)}` : ""} · {e.recorded_by}
                </span>{" "}
                {e.intact ? (
                  <span className="small tone-good" title={`SHA-256 ${e.content_sha256}`}>
                    Unchanged since captured
                  </span>
                ) : (
                  <span className="small tone-bad">Changed since captured</span>
                )}
              </li>
            ))}
          </ul>
          {running && <EvidenceForm view={d} done={v.reload} />}
        </section>
      )}
      {(d.videos.length > 0 || running) && (
        <section className="panel stack">
          <h2>Video evidence</h2>
          {d.videos.length === 0 && <p className="small muted">No videos yet.</p>}
          <VideoList items={d.videos} href={(id) => `/v1/inspections/${d.row.id}/videos/${id}`} />
          {running && <InspectionVideoForm view={d} done={v.reload} />}
        </section>
      )}
      {d.actions.length > 0 && (
        <section className="panel stack">
          <h2>Improvement actions</h2>
          {d.actions.map((a) => (
            <ActionCard key={a.id} a={a} done={v.reload} />
          ))}
        </section>
      )}
    </div>
  );
}

function LeadActions({ view, done }: { view: InspectionView; done: () => void }) {
  const r = view.row;
  const id = r.id;
  const [grade, setGrade] = useState(view.framework.grades[0]?.code ?? "");
  const [summary, setSummary] = useState("");
  const [reason, setReason] = useState("");
  const step = useAction((path: string, json: unknown = {}) => api(`/v1/inspections/${id}/${path}`, { json }), done);
  const missing = unjudged(view.framework, view.findings);
  return (
    <div className="stack">
      {r.status === "planned" && (
        <Button busy={step.busy} onClick={() => void step.run("start")}>
          Start the inspection
        </Button>
      )}
      {r.status === "in_progress" && (
        <form
          className="stack"
          onSubmit={(e) => {
            e.preventDefault();
            void step.run("submit", { overall_grade: grade, summary });
          }}
        >
          <h3>Submit the report</h3>
          {r.kind === "full" && missing.length > 0 && <p className="small muted">Still to judge: {missing.map((a) => a.name).join(", ")}.</p>}
          <Field label="Overall grade">
            {(fid) => (
              <select id={fid} value={grade} onChange={(e) => setGrade(e.target.value)}>
                {view.framework.grades.map((g) => (
                  <option key={g.code} value={g.code}>
                    {g.label}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Field label="Summary">{(fid) => <textarea id={fid} rows={4} minLength={20} maxLength={4000} value={summary} onChange={(e) => setSummary(e.target.value)} required />}</Field>
          <Button busy={step.busy}>Submit</Button>
        </form>
      )}
      {r.status === "submitted" && (
        <Button busy={step.busy} onClick={() => void step.run("publish")}>
          Publish to the school
        </Button>
      )}
      {(r.status === "planned" || r.status === "in_progress") && (
        <form
          className="row"
          onSubmit={(e) => {
            e.preventDefault();
            void step.run("cancel", { reason });
          }}
        >
          <Field label="Reason to cancel">{(fid) => <input id={fid} value={reason} minLength={5} maxLength={500} onChange={(e) => setReason(e.target.value)} required />}</Field>
          <Button kind="danger" busy={step.busy}>
            Cancel the inspection
          </Button>
        </form>
      )}
      <ErrorNote error={step.error} />
    </div>
  );
}

function FindingForm({ view, done }: { view: InspectionView; done: () => void }) {
  const fw = view.framework;
  const first = unjudged(fw, view.findings)[0] ?? fw.areas[0];
  const [f, setF] = useState({ area_code: first?.code ?? "", judgement: fw.grades[0]?.code ?? "", note: "", severity: "none" as Severity, required_action: "", due_on: "" });
  const act = useAction(
    () =>
      api(`/v1/inspections/${view.row.id}/findings`, {
        json: { ...f, required_action: f.severity === "none" ? null : f.required_action, due_on: f.severity === "none" ? null : f.due_on },
      }),
    () => {
      setF({ ...f, note: "", severity: "none", required_action: "", due_on: "" });
      done();
    },
  );
  return (
    <form
      className="stack"
      onSubmit={(e) => {
        e.preventDefault();
        void act.run();
      }}
    >
      <h3>Record a finding</h3>
      <div className="grid-2">
        <Field label="Area judged">
          {(id) => (
            <select id={id} value={f.area_code} onChange={(e) => setF({ ...f, area_code: e.target.value })}>
              {fw.areas.map((a) => (
                <option key={a.code} value={a.code}>
                  {a.name}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label="Judgement">
          {(id) => (
            <select id={id} value={f.judgement} onChange={(e) => setF({ ...f, judgement: e.target.value })}>
              {fw.grades.map((g) => (
                <option key={g.code} value={g.code}>
                  {g.label}
                </option>
              ))}
            </select>
          )}
        </Field>
      </div>
      <Field label="What you found">{(id) => <textarea id={id} rows={3} minLength={10} maxLength={2000} value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} required />}</Field>
      <Field label="Weakness">
        {(id) => (
          <select id={id} value={f.severity} onChange={(e) => setF({ ...f, severity: e.target.value as Severity })}>
            {(Object.keys(SEVERITY) as Severity[]).map((k) => (
              <option key={k} value={k}>
                {SEVERITY[k]}
              </option>
            ))}
          </select>
        )}
      </Field>
      {f.severity !== "none" && (
        <div className="grid-2">
          <Field label="What the school must do">{(id) => <input id={id} value={f.required_action} minLength={10} maxLength={1000} onChange={(e) => setF({ ...f, required_action: e.target.value })} required />}</Field>
          <Field label="By">{(id) => <input id={id} type="date" value={f.due_on} onChange={(e) => setF({ ...f, due_on: e.target.value })} required />}</Field>
        </div>
      )}
      <ErrorNote error={act.error} />
      <Button busy={act.busy}>Save finding</Button>
    </form>
  );
}

function EvidenceForm({ view, done }: { view: InspectionView; done: () => void }) {
  const [area, setArea] = useState(view.framework.areas[0]?.code ?? "");
  const [note, setNote] = useState("");
  const [where, setWhere] = useState<{ latitude: number; longitude: number } | null>(null);
  const act = useAction(
    () => api(`/v1/inspections/${view.row.id}/evidence`, { json: { area_code: area, note, captured_at: new Date().toISOString(), ...(where ?? {}) } }),
    () => {
      setNote("");
      done();
    },
  );
  return (
    <form
      className="stack"
      onSubmit={(e) => {
        e.preventDefault();
        void act.run();
      }}
    >
      <h3>Add evidence</h3>
      <p className="small muted">Saved with the time and a fingerprint (SHA-256); it cannot be edited afterwards.</p>
      <Field label="Evidence for">
        {(id) => (
          <select id={id} value={area} onChange={(e) => setArea(e.target.value)}>
            {view.framework.areas.map((a) => (
              <option key={a.code} value={a.code}>
                {a.name}
              </option>
            ))}
          </select>
        )}
      </Field>
      <Field label="What you saw or were shown">{(id) => <textarea id={id} rows={3} minLength={3} maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} required />}</Field>
      <div className="row">
        {"geolocation" in navigator && (
          <Button
            type="button"
            kind="quiet"
            onClick={() => navigator.geolocation.getCurrentPosition((p) => setWhere({ latitude: p.coords.latitude, longitude: p.coords.longitude }))}
          >
            {where ? `Location added (${where.latitude.toFixed(4)}, ${where.longitude.toFixed(4)})` : "Add my location"}
          </Button>
        )}
        <Button busy={act.busy}>Save evidence</Button>
      </div>
      <ErrorNote error={act.error} />
    </form>
  );
}

function InspectionVideoForm({ view, done }: { view: InspectionView; done: () => void }) {
  const [area, setArea] = useState(view.framework.areas[0]?.code ?? "");
  return (
    <VideoForm path={`/v1/inspections/${view.row.id}/videos`} heading="Add a video" submit="Send video" extra={() => ({ area_code: area })} done={done}>
      <Field label="Video evidence for">
        {(id) => (
          <select id={id} value={area} onChange={(e) => setArea(e.target.value)}>
            {view.framework.areas.map((a) => (
              <option key={a.code} value={a.code}>
                {a.name}
              </option>
            ))}
          </select>
        )}
      </Field>
    </VideoForm>
  );
}

function ActionCard({ a, done }: { a: Action; done: () => void }) {
  const s = useSession();
  const [owner, setOwner] = useState(a.owner ?? "");
  const [response, setResponse] = useState(a.response ?? "");
  const [note, setNote] = useState("");
  const respond = useAction((isDone: boolean) => api(`/v1/inspection/actions/${a.id}/respond`, { json: { owner: owner || null, response: response || null, done: isDone } }), done);
  const verify = useAction((accepted: boolean) => api(`/v1/inspection/actions/${a.id}/verify`, { json: { accepted, note: note || null } }), done);
  return (
    <article className="finding stack">
      <h3>
        {a.area_code} · {SEVERITY[a.severity]} <span className={`small ${a.overdue ? "tone-bad" : "muted"}`}>{actionState(a)}</span>
      </h3>
      <p>{a.required_action}</p>
      {a.verify_note && <p className="small">Inspector: {a.verify_note}</p>}
      {a.status !== "open" && (
        <p className="small">
          {a.owner && <>Led by {a.owner}. </>}
          {a.response}
        </p>
      )}
      {a.status === "open" && s.can("inspection:respond") && (
        <div className="stack">
          <Field label="Who leads it">{(id) => <input id={id} value={owner} maxLength={120} onChange={(e) => setOwner(e.target.value)} />}</Field>
          <Field label="What the school has done">{(id) => <textarea id={id} rows={3} maxLength={2000} value={response} onChange={(e) => setResponse(e.target.value)} />}</Field>
          <div className="row">
            <Button kind="secondary" busy={respond.busy} onClick={() => void respond.run(false)}>
              Save
            </Button>
            <Button busy={respond.busy} onClick={() => void respond.run(true)}>
              Mark done
            </Button>
          </div>
          <ErrorNote error={respond.error} />
        </div>
      )}
      {a.status === "done" && s.can("inspection:conduct") && (
        <div className="stack">
          <Field label="Note to the school" hint="Needed to send it back.">
            {(id) => <input id={id} value={note} maxLength={1000} onChange={(e) => setNote(e.target.value)} />}
          </Field>
          <div className="row">
            <Button busy={verify.busy} onClick={() => void verify.run(true)}>
              Verify
            </Button>
            <Button kind="secondary" busy={verify.busy} onClick={() => void verify.run(false)}>
              Send back
            </Button>
          </div>
          <ErrorNote error={verify.error} />
        </div>
      )}
    </article>
  );
}
