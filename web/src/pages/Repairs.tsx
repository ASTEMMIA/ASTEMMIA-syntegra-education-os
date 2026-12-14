/**
 * Building repairs at government schools (ADR-056). The school reports a building in need of
 * repair with a video (name, time and description of what is wrong); the works department over
 * the school is told at once, schedules the work, and closes it with a video of the finished
 * repair; the school confirms it or sends it back.
 */
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { api } from "../api";
import { useLoad, useSession } from "../session";
import { Button, Dl, Empty, ErrorNote, Field, Loading, PageHead, Status, useAction } from "../components/ui";
import { VideoForm, VideoList, type VideoItem } from "../components/Video";
import { date, dateTime, words } from "../format";
import { localToday } from "./Attendance";
import type { SiteRow } from "./Infrastructure";
import type { Items } from "../types";

export const CATEGORIES: [string, string][] = [
  ["roof", "Roof"],
  ["walls", "Walls"],
  ["floor", "Floor"],
  ["doors_windows", "Doors and windows"],
  ["toilets", "Toilets"],
  ["water", "Water supply"],
  ["electrical", "Electrical"],
  ["furniture", "Furniture"],
  ["fence", "Fence and gate"],
  ["other", "Other"],
];
const URGENCY: Record<string, string> = { routine: "Routine", urgent: "Urgent", emergency: "Emergency: danger to people" };
const STEP: Record<string, string> = {
  reported: "Reported",
  scheduled: "Scheduled",
  video_added: "Video added",
  started: "Work started",
  completed: "Completed",
  sent_back: "Sent back by the school",
  verified: "Confirmed by the school",
  declined: "Declined",
};

export interface RepairRow {
  id: string;
  reference: string;
  institution_id: string;
  institution_name: string;
  category: string;
  urgency: "routine" | "urgent" | "emergency";
  location: string;
  title: string;
  status: "reported" | "scheduled" | "in_progress" | "completed" | "verified" | "declined";
  observed_at: string;
  reported_at: string;
  assigned_to: string | null;
  target_date: string | null;
  overdue: boolean;
}
interface RepairView {
  row: RepairRow;
  description: string;
  completed_at: string | null;
  closed_at: string | null;
  history: { event: string; at: string; by: string; note?: string }[];
  videos: VideoItem[];
}

export function categoryLabel(code: string): string {
  return CATEGORIES.find(([c]) => c === code)?.[1] ?? words(code);
}

function urgencyTone(u: RepairRow["urgency"]): string {
  return u === "emergency" ? "tone-bad" : u === "urgent" ? "tone-warn" : "muted";
}

// --------------------------------------------------------------------------- the list

export function RepairsPage() {
  const s = useSession();
  const [all, setAll] = useState(false);
  const list = useLoad(() => api<Items<RepairRow>>("/v1/infrastructure/repairs", { query: { status: all ? "all" : "open" } }), [all, s.me?.active_scope_id]);
  const canReport = s.can("infrastructure:record");
  return (
    <div className="page">
      <PageHead eyebrow="Infrastructure" title="Building repairs">
        <Link to="/infrastructure">Sites</Link>
      </PageHead>
      <p className="muted">
        Government school buildings in need of repair, reported with video and sent to the works department over the school.
        {s.can("infrastructure:repair") ? " Emergencies are listed first." : ""}
      </p>
      <div className="row">
        <label className="row">
          <input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} /> Include closed reports
        </label>
      </div>
      {list.loading && !list.data ? (
        <Loading what="Loading repair reports" />
      ) : list.error ? (
        <ErrorNote error={list.error} />
      ) : list.data!.items.length === 0 ? (
        <Empty title="No repair reports">{canReport ? "Report a building that needs repair below." : "Nothing is waiting."}</Empty>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Reference</th>
                <th>School</th>
                <th>What</th>
                <th>Urgency</th>
                <th>Status</th>
                <th>Target</th>
              </tr>
            </thead>
            <tbody>
              {list.data!.items.map((r) => (
                <tr key={r.id}>
                  <td>
                    <Link to={`/infrastructure/repairs/${r.id}`} className="mono">
                      {r.reference}
                    </Link>
                  </td>
                  <td>{r.institution_name}</td>
                  <td>
                    <strong>{r.title}</strong>
                    <div className="small muted">
                      {categoryLabel(r.category)} · {r.location}
                    </div>
                  </td>
                  <td className={urgencyTone(r.urgency)}>{(URGENCY[r.urgency] ?? r.urgency).split(":")[0]}</td>
                  <td>
                    <Status value={r.status} />
                  </td>
                  <td>
                    {r.target_date ? date(r.target_date) : "—"}
                    {r.overdue && <div className="small tone-bad">Overdue</div>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {canReport && <ReportForm />}
    </div>
  );
}

function ReportForm() {
  const s = useSession();
  const nav = useNavigate();
  const sites = useLoad(() => api<Items<SiteRow>>("/v1/infrastructure/sites"), [s.me?.active_scope_id]);
  const [school, setSchool] = useState("");
  const [category, setCategory] = useState("roof");
  const [urgency, setUrgency] = useState("urgent");
  const [location, setLocation] = useState("");
  const options = sites.data?.items ?? [];
  const chosen = school || options[0]?.institution_id || "";
  return (
    <section className="panel stack" aria-label="Report a repair">
      {sites.error ? (
        <ErrorNote error={sites.error} />
      ) : (
        <VideoForm
          path={`/v1/infrastructure/sites/${chosen}/repairs`}
          heading="Report a building that needs repair"
          submit="Send report to the works department"
          extra={() => ({ category, urgency, location: location.trim() })}
          done={(r) => nav(`/infrastructure/repairs/${(r as RepairView).row.id}`)}
        >
          <p className="small muted">For government schools. Show the damage in the video; say where it is so the team can find it.</p>
          {options.length > 1 && (
            <Field label="School">
              {(id) => (
                <select id={id} value={chosen} onChange={(e) => setSchool(e.target.value)}>
                  {options.map((o) => (
                    <option key={o.institution_id} value={o.institution_id}>
                      {o.name} ({o.lga})
                    </option>
                  ))}
                </select>
              )}
            </Field>
          )}
          <div className="grid-2">
            <Field label="What needs repair">
              {(id) => (
                <select id={id} value={category} onChange={(e) => setCategory(e.target.value)}>
                  {CATEGORIES.map(([c, l]) => (
                    <option key={c} value={c}>
                      {l}
                    </option>
                  ))}
                </select>
              )}
            </Field>
            <Field label="How urgent">
              {(id) => (
                <select id={id} value={urgency} onChange={(e) => setUrgency(e.target.value)}>
                  {Object.entries(URGENCY).map(([c, l]) => (
                    <option key={c} value={c}>
                      {l}
                    </option>
                  ))}
                </select>
              )}
            </Field>
          </div>
          <Field label="Where" hint="Building and room, e.g. Block B, Primary 4 classroom">
            {(id) => <input id={id} value={location} onChange={(e) => setLocation(e.target.value)} minLength={3} maxLength={200} required />}
          </Field>
        </VideoForm>
      )}
    </section>
  );
}

// --------------------------------------------------------------------------- one report

export function RepairPage() {
  const { id = "" } = useParams();
  const s = useSession();
  const v = useLoad(() => api<RepairView>(`/v1/infrastructure/repairs/${id}`), [id]);
  if (v.loading && !v.data) return <Loading what="Loading the repair report" />;
  if (v.error) return <ErrorNote error={v.error} />;
  const d = v.data!;
  const r = d.row;
  const works = s.can("infrastructure:repair");
  const school = s.can("infrastructure:record");
  const open = ["reported", "scheduled", "in_progress", "completed"].includes(r.status);
  return (
    <div className="page">
      <PageHead eyebrow={`Repair ${r.reference}`} title={r.title}>
        <Status value={r.status} />
      </PageHead>
      <p>
        <Link to="/infrastructure/repairs">All repair reports</Link>
      </p>
      <section className="panel stack">
        <Dl
          rows={[
            ["School", r.institution_name],
            ["What", `${categoryLabel(r.category)} · ${r.location}`],
            ["Urgency", <span className={urgencyTone(r.urgency)}>{URGENCY[r.urgency]}</span>],
            ["Seen", dateTime(r.observed_at)],
            ["Reported", dateTime(r.reported_at)],
            ["Assigned to", r.assigned_to ?? "Not yet"],
            ["Target date", r.target_date ? `${date(r.target_date)}${r.overdue ? " (overdue)" : ""}` : "Not yet"],
          ]}
        />
        <p>{d.description}</p>
      </section>
      <section className="panel stack">
        <h2>Videos</h2>
        <VideoList items={d.videos} href={(vid) => `/v1/infrastructure/repairs/${r.id}/videos/${vid}`} />
      </section>
      {works && <WorksPanel d={d} done={v.reload} />}
      {school && r.status === "completed" && <ConfirmPanel d={d} done={v.reload} />}
      {open && (school || works) && (
        <section className="panel stack">
          <VideoForm path={`/v1/infrastructure/repairs/${r.id}/videos`} heading="Add another video" submit="Send video" done={v.reload} />
        </section>
      )}
      <section className="panel stack">
        <h2>History</h2>
        <ol className="list">
          {d.history.map((h, n) => (
            <li key={n}>
              <strong>{STEP[h.event] ?? words(h.event)}</strong> <span className="small muted">{dateTime(h.at)}</span>
              {h.note && <div className="small">{h.note}</div>}
            </li>
          ))}
        </ol>
      </section>
    </div>
  );
}

function WorksPanel({ d, done }: { d: RepairView; done: () => void }) {
  const r = d.row;
  const [team, setTeam] = useState(r.assigned_to ?? "");
  const [target, setTarget] = useState(r.target_date ?? localToday());
  const [note, setNote] = useState("");
  const [reason, setReason] = useState("");
  const schedule = useAction(() => api(`/v1/infrastructure/repairs/${r.id}/schedule`, { json: { assigned_to: team, target_date: target, note: note || null } }), done);
  const start = useAction(() => api(`/v1/infrastructure/repairs/${r.id}/start`, { method: "POST" }), done);
  const decline = useAction(() => api(`/v1/infrastructure/repairs/${r.id}/decline`, { json: { reason } }), done);
  return (
    <section className="panel stack" aria-label="Works department">
      <h2>Works department</h2>
      {(r.status === "reported" || r.status === "scheduled") && (
        <form
          className="stack"
          onSubmit={(e) => {
            e.preventDefault();
            void schedule.run();
          }}
        >
          <h3>{r.status === "reported" ? "Schedule the repair" : "Change the schedule"}</h3>
          <div className="grid-2">
            <Field label="Team or contractor">{(id) => <input id={id} value={team} onChange={(e) => setTeam(e.target.value)} minLength={2} maxLength={120} required />}</Field>
            <Field label="Target date">{(id) => <input id={id} type="date" value={target} min={localToday()} onChange={(e) => setTarget(e.target.value)} required />}</Field>
          </div>
          <Field label="Note (optional)">{(id) => <input id={id} value={note} onChange={(e) => setNote(e.target.value)} maxLength={300} />}</Field>
          <ErrorNote error={schedule.error} />
          <div className="row">
            <Button busy={schedule.busy}>Save schedule</Button>
          </div>
        </form>
      )}
      {r.status === "scheduled" && (
        <div className="row">
          <Button kind="quiet" busy={start.busy} onClick={() => void start.run()}>
            Work has started
          </Button>
          <ErrorNote error={start.error} />
        </div>
      )}
      {(r.status === "scheduled" || r.status === "in_progress") && (
        <VideoForm path={`/v1/infrastructure/repairs/${r.id}/complete`} heading="Finish: video of the repaired building" submit="Mark as completed" done={done} />
      )}
      {(r.status === "reported" || r.status === "scheduled") && (
        <form
          className="stack"
          onSubmit={(e) => {
            e.preventDefault();
            void decline.run();
          }}
        >
          <h3>Decline the report</h3>
          <Field label="Reason" hint="E.g. reported twice, or not the department's responsibility.">
            {(id) => <input id={id} value={reason} onChange={(e) => setReason(e.target.value)} minLength={5} maxLength={500} required />}
          </Field>
          <ErrorNote error={decline.error} />
          <div className="row">
            <Button kind="quiet" busy={decline.busy}>
              Decline
            </Button>
          </div>
        </form>
      )}
      {r.status === "completed" && <p className="muted">Waiting for the school to confirm the repair.</p>}
      {(r.status === "verified" || r.status === "declined") && <p className="muted">Closed {r.status === "verified" ? "and confirmed by the school" : ""}.</p>}
    </section>
  );
}

function ConfirmPanel({ d, done }: { d: RepairView; done: () => void }) {
  const [note, setNote] = useState("");
  const confirm = useAction((accepted: boolean) => api(`/v1/infrastructure/repairs/${d.row.id}/confirm`, { json: { accepted, note: note || null } }), done);
  return (
    <section className="panel stack" aria-label="Confirm the repair">
      <h2>Is the repair done?</h2>
      <p className="muted">Watch the video of the finished work and check the building. If something is still wrong, say what and send it back.</p>
      <Field label="Note">{(id) => <input id={id} value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} />}</Field>
      <ErrorNote error={confirm.error} />
      <div className="row">
        <Button busy={confirm.busy} onClick={() => void confirm.run(true)}>
          Confirm the repair
        </Button>
        <Button kind="quiet" busy={confirm.busy} onClick={() => void confirm.run(false)}>
          Send back
        </Button>
      </div>
    </section>
  );
}
