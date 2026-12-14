/**
 * Infrastructure register (CEDA §28, ADR-040): what each site has (site surveys), the State's
 * broadband link and solar system there, its status from hourly telemetry, and outages. Status is
 * worked out on the server from the latest hour; nothing here is estimated.
 */
import { useState } from "react";
import { Link, useParams } from "react-router";
import { api } from "../api";
import { useLoad, useSession } from "../session";
import { Button, Dl, Empty, ErrorNote, Field, Loading, PageHead, useAction } from "../components/ui";
import { date, dateTime, words } from "../format";
import { localToday } from "./Attendance";
import type { Items } from "../types";

// --------------------------------------------------------------------------- types

export interface SiteRow {
  institution_id: string;
  name: string;
  code: string;
  lga: string;
  surveyed_on: string | null;
  classrooms: number | null;
  usable_classrooms: number | null;
  learner_devices: number | null;
  staff_devices: number | null;
  electricity: string | null;
  internet: string | null;
  bandwidth_mbps: number | null;
  access_points: number | null;
  pv_watts: number | null;
  network: string;
  network_label: string;
  power: string;
  power_label: string;
  last_hour: string | null;
  uptime_30d: number | null;
  hours_30d: number;
  open_incidents: number;
}

interface Survey {
  id: string;
  surveyed_on: string;
  classrooms: number;
  usable_classrooms: number;
  learner_devices: number;
  staff_devices: number;
  electricity: string;
  internet: string;
  note: string | null;
}

interface Asset {
  id: string;
  installed_on: string;
  retired_on: string | null;
}
interface LinkAsset extends Asset {
  backhaul: string;
  bandwidth_mbps: number;
  access_points: number;
}
interface PowerAsset extends Asset {
  pv_watts: number;
  battery_wh: number;
  inverter_va: number;
}

export interface Hour {
  hour: string;
  link_up_minutes: number;
  latency_ms: number | null;
  grid_minutes: number;
  solar_minutes: number;
  battery_minutes: number;
  battery_soc_min: number | null;
}

interface Incident {
  id: string;
  institution_id: string;
  institution_name: string;
  kind: "network" | "power";
  source: "reported" | "telemetry";
  summary: string;
  opened_at: string;
  resolved_at: string | null;
  resolution: string | null;
}

interface SiteView {
  row: SiteRow;
  survey: Survey | null;
  surveys: Survey[];
  link: LinkAsset | null;
  power: PowerAsset | null;
  last_24h: Hour[];
  incidents: Incident[];
}

// --------------------------------------------------------------------------- helpers

const TONE: Record<string, string> = {
  connected: "good",
  degraded: "warn",
  offline: "bad",
  solar: "good",
  battery: "info",
  grid: "info",
  none: "bad",
};

/** The colour of a network or power status. */
export function tone(status: string): string {
  return TONE[status] ?? "muted";
}

/** "92.5% over 640 hours", or that nothing has been reported. */
export function uptimeText(rate: number | null, hours: number): string {
  if (rate === null || hours === 0) return "No hours reported";
  return `${Math.round(rate * 1000) / 10}% over ${hours.toLocaleString("en-NG")} hour${hours === 1 ? "" : "s"}`;
}

/** Learners per working learner device, or a dash when there are none. */
export function learnersPerDevice(learners: number, devices: number | null): string {
  if (!devices) return "—";
  return (Math.round((learners / devices) * 10) / 10).toString();
}

/** Each hour as the share of it the link was up and the source that powered most of it. */
export function hourBars(hours: Hour[]): { hour: string; up: number; source: string }[] {
  return hours.map((h) => {
    const mins: [string, number][] = [
      ["grid", h.grid_minutes],
      ["solar", h.solar_minutes],
      ["battery", h.battery_minutes],
    ];
    const best = mins.reduce((a, b) => (b[1] > a[1] ? b : a));
    return { hour: h.hour, up: h.link_up_minutes / 60, source: best[1] > 0 ? best[0] : "none" };
  });
}

function StatusBadge({ status, label }: { status: string; label: string }) {
  return <span className={`status tone-${tone(status)}`}>{label}</span>;
}

// --------------------------------------------------------------------------- list

export function InfrastructurePage() {
  const s = useSession();
  const sites = useLoad(() => api<Items<SiteRow>>("/v1/infrastructure/sites"), [s.me?.active_scope_id]);
  const inc = useLoad(() => api<Items<Incident>>("/v1/infrastructure/incidents"), [s.me?.active_scope_id]);
  if (sites.loading && !sites.data) return <Loading what="Loading sites" />;
  if (sites.error) return <ErrorNote error={sites.error} />;
  const rows = sites.data!.items;
  const surveyed = rows.filter((r) => r.surveyed_on).length;
  return (
    <div className="page">
      <PageHead eyebrow="Infrastructure" title="Sites">
        <Link to="/infrastructure/repairs">Building repairs</Link>
        <span className="small muted">
          {surveyed} of {rows.length} surveyed
        </span>
      </PageHead>
      {inc.data && inc.data.items.length > 0 && (
        <section className="panel stack" aria-label="Open outages">
          <h2>Open outages</h2>
          <ul className="list">
            {inc.data.items.map((x) => (
              <li key={x.id}>
                <Link to={`/infrastructure/${x.institution_id}`}>{x.institution_name}</Link> · {words(x.kind)}: {x.summary}{" "}
                <span className="small muted">
                  since {dateTime(x.opened_at)}
                  {x.source === "telemetry" ? " · from telemetry" : ""}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}
      {rows.length === 0 ? (
        <Empty title="No sites in this scope" />
      ) : (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Site</th>
                <th>LGA</th>
                <th>Surveyed</th>
                <th className="num">Classrooms usable</th>
                <th className="num">Learner devices</th>
                <th>Broadband</th>
                <th>Power</th>
                <th>Uptime, 30 days</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.institution_id}>
                  <td>
                    <Link to={`/infrastructure/${r.institution_id}`}>{r.name}</Link>
                    <div className="small muted mono">{r.code}</div>
                  </td>
                  <td>{r.lga}</td>
                  <td>{date(r.surveyed_on)}</td>
                  <td className="num">{r.classrooms === null ? "—" : `${r.usable_classrooms} of ${r.classrooms}`}</td>
                  <td className="num">{r.learner_devices ?? "—"}</td>
                  <td>
                    <StatusBadge status={r.network} label={r.network_label} />
                  </td>
                  <td>
                    <StatusBadge status={r.power} label={r.power_label} />
                  </td>
                  <td className="small">{uptimeText(r.uptime_30d, r.hours_30d)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

// --------------------------------------------------------------------------- one site

export function SitePage() {
  const { id } = useParams();
  const s = useSession();
  const v = useLoad(() => api<SiteView>(`/v1/infrastructure/sites/${id}`), [id]);
  if (v.loading && !v.data) return <Loading what="Loading the site" />;
  if (v.error) return <ErrorNote error={v.error} />;
  const d = v.data!;
  const r = d.row;
  return (
    <div className="page">
      <PageHead eyebrow={`${r.lga} · ${r.code}`} title={r.name}>
        <Link to="/infrastructure">All sites</Link>
      </PageHead>
      <section className="tiles" aria-label="Status">
        <div className="tile">
          <span className="tile-label">Broadband</span>
          <span className="tile-value">
            <StatusBadge status={r.network} label={r.network_label} />
          </span>
          <span className="tile-note">{r.last_hour ? `Last hour reported ${dateTime(r.last_hour)}` : "No telemetry yet"}</span>
        </div>
        <div className="tile">
          <span className="tile-label">Power</span>
          <span className="tile-value">
            <StatusBadge status={r.power} label={r.power_label} />
          </span>
        </div>
        <div className="tile">
          <span className="tile-label">Uptime, 30 days</span>
          <span className="tile-value">{uptimeText(r.uptime_30d, r.hours_30d)}</span>
        </div>
        <div className="tile">
          <span className="tile-label">Open outages</span>
          <span className="tile-value">{r.open_incidents}</span>
        </div>
      </section>
      {d.last_24h.length > 0 && <Hours hours={d.last_24h} />}
      <div className="grid-2">
        <section className="panel stack">
          <h2>Site survey</h2>
          {d.survey ? (
            <Dl
              rows={[
                ["Surveyed on", date(d.survey.surveyed_on)],
                ["Classrooms", `${d.survey.usable_classrooms} usable of ${d.survey.classrooms}`],
                ["Working devices", `${d.survey.learner_devices} for learners · ${d.survey.staff_devices} for staff`],
                ["Electricity", words(d.survey.electricity)],
                ["Internet", words(d.survey.internet)],
                ["Note", d.survey.note ?? "—"],
              ]}
            />
          ) : (
            <Empty title="Not surveyed yet" />
          )}
          {d.surveys.length > 1 && (
            <p className="small muted">
              {d.surveys.length - 1} earlier survey{d.surveys.length > 2 ? "s" : ""}, the first on {date(d.surveys[d.surveys.length - 1]?.surveyed_on)}.
            </p>
          )}
          {s.can("infrastructure:record") && <SurveyForm site={r.institution_id} last={d.survey} done={v.reload} />}
        </section>
        <section className="panel stack">
          <h2>Installations</h2>
          <Dl
            rows={[
              [
                "Broadband link",
                d.link
                  ? `${words(d.link.backhaul)}, ${d.link.bandwidth_mbps} Mbps, ${d.link.access_points} Wi-Fi access points, since ${date(d.link.installed_on)}`
                  : "None",
              ],
              [
                "Solar system",
                d.power
                  ? `${d.power.pv_watts.toLocaleString("en-NG")} W panels, ${d.power.battery_wh.toLocaleString("en-NG")} Wh battery, ${d.power.inverter_va.toLocaleString("en-NG")} VA inverter, since ${date(d.power.installed_on)}`
                  : "None",
              ],
            ]}
          />
          {s.can("infrastructure:install") && <InstallForms site={r.institution_id} link={d.link} power={d.power} done={v.reload} />}
        </section>
      </div>
      <Incidents site={r.institution_id} items={d.incidents} canRecord={s.can("infrastructure:record")} done={v.reload} />
    </div>
  );
}

function Hours({ hours }: { hours: Hour[] }) {
  const bars = hourBars(hours);
  return (
    <section className="panel stack">
      <h2>Last 24 hours</h2>
      <ol className="hours" aria-label="Broadband uptime by hour">
        {bars.map((b) => (
          <li key={b.hour} title={`${dateTime(b.hour)}: link up ${Math.round(b.up * 60)} minutes, mostly ${b.source}`}>
            <span className={`hour-bar src-${b.source}`} style={{ height: `${Math.max(4, b.up * 100)}%` }} />
          </li>
        ))}
      </ol>
      <p className="small muted">Bar height: minutes the link was up. Colour: what powered most of the hour (grid, solar, battery, none).</p>
    </section>
  );
}

const ELECTRICITY = ["none", "grid", "generator", "solar", "grid_and_solar"];
const INTERNET = ["none", "mobile", "broadband"];

function SurveyForm({ site, last, done }: { site: string; last: Survey | null; done: () => void }) {
  const [open, setOpen] = useState(false);
  const [f, setF] = useState({
    surveyed_on: localToday(),
    classrooms: String(last?.classrooms ?? ""),
    usable_classrooms: String(last?.usable_classrooms ?? ""),
    learner_devices: String(last?.learner_devices ?? ""),
    staff_devices: String(last?.staff_devices ?? ""),
    electricity: last?.electricity ?? "grid",
    internet: last?.internet ?? "none",
    note: "",
  });
  const act = useAction(
    () =>
      api(`/v1/infrastructure/sites/${site}/surveys`, {
        json: {
          ...f,
          classrooms: Number(f.classrooms),
          usable_classrooms: Number(f.usable_classrooms),
          learner_devices: Number(f.learner_devices),
          staff_devices: Number(f.staff_devices),
          note: f.note || null,
        },
      }),
    () => {
      setOpen(false);
      done();
    },
  );
  if (!open)
    return (
      <Button kind="secondary" onClick={() => setOpen(true)}>
        Record a survey
      </Button>
    );
  const num = (k: keyof typeof f, label: string) => (
    <Field label={label}>
      {(id) => <input id={id} type="number" min={0} value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} required />}
    </Field>
  );
  return (
    <form
      className="stack"
      onSubmit={(e) => {
        e.preventDefault();
        void act.run();
      }}
    >
      <Field label="Surveyed on">{(id) => <input id={id} type="date" value={f.surveyed_on} onChange={(e) => setF({ ...f, surveyed_on: e.target.value })} required />}</Field>
      <div className="grid-2">
        {num("classrooms", "Classrooms")}
        {num("usable_classrooms", "Usable classrooms")}
        {num("learner_devices", "Working learner devices")}
        {num("staff_devices", "Working staff devices")}
      </div>
      <Field label="Electricity">
        {(id) => (
          <select id={id} value={f.electricity} onChange={(e) => setF({ ...f, electricity: e.target.value })}>
            {ELECTRICITY.map((x) => (
              <option key={x} value={x}>
                {words(x)}
              </option>
            ))}
          </select>
        )}
      </Field>
      <Field label="Internet">
        {(id) => (
          <select id={id} value={f.internet} onChange={(e) => setF({ ...f, internet: e.target.value })}>
            {INTERNET.map((x) => (
              <option key={x} value={x}>
                {words(x)}
              </option>
            ))}
          </select>
        )}
      </Field>
      <Field label="Note">{(id) => <textarea id={id} maxLength={1000} value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} />}</Field>
      <ErrorNote error={act.error} />
      <div className="row">
        <Button busy={act.busy}>Save survey</Button>
        <Button type="button" kind="quiet" onClick={() => setOpen(false)}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

function InstallForms({ site, link, power, done }: { site: string; link: LinkAsset | null; power: PowerAsset | null; done: () => void }) {
  const [form, setForm] = useState<"link" | "power" | null>(null);
  const [f, setF] = useState({ backhaul: "fibre", bandwidth_mbps: "", access_points: "", pv_watts: "", battery_wh: "", inverter_va: "", installed_on: localToday() });
  const act = useAction(
    () =>
      form === "link"
        ? api(`/v1/infrastructure/sites/${site}/link`, {
            json: { backhaul: f.backhaul, bandwidth_mbps: Number(f.bandwidth_mbps), access_points: Number(f.access_points), installed_on: f.installed_on },
          })
        : api(`/v1/infrastructure/sites/${site}/power`, {
            json: { pv_watts: Number(f.pv_watts), battery_wh: Number(f.battery_wh), inverter_va: Number(f.inverter_va), installed_on: f.installed_on },
          }),
    () => {
      setForm(null);
      done();
    },
  );
  const retire = useAction((kind: "link" | "power", id: string) => api(`/v1/infrastructure/${kind}/${id}/retire`, { json: { on: localToday() } }), done);
  const num = (k: keyof typeof f, label: string) => (
    <Field label={label}>
      {(id) => <input id={id} type="number" min={0} value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} required />}
    </Field>
  );
  if (!form)
    return (
      <div className="row">
        <Button kind="secondary" onClick={() => setForm("link")}>
          {link ? "Replace the link" : "Install a link"}
        </Button>
        <Button kind="secondary" onClick={() => setForm("power")}>
          {power ? "Replace the solar system" : "Install solar"}
        </Button>
        {link && (
          <Button kind="quiet" busy={retire.busy} onClick={() => void retire.run("link", link.id)}>
            Take the link out
          </Button>
        )}
        {power && (
          <Button kind="quiet" busy={retire.busy} onClick={() => void retire.run("power", power.id)}>
            Take the solar system out
          </Button>
        )}
        <ErrorNote error={retire.error} />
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
      <h3>{form === "link" ? "Broadband link" : "Solar system"}</h3>
      {form === "link" ? (
        <>
          <Field label="Backhaul">
            {(id) => (
              <select id={id} value={f.backhaul} onChange={(e) => setF({ ...f, backhaul: e.target.value })}>
                {["fibre", "microwave", "satellite", "mobile"].map((x) => (
                  <option key={x} value={x}>
                    {words(x)}
                  </option>
                ))}
              </select>
            )}
          </Field>
          {num("bandwidth_mbps", "Bandwidth (Mbps)")}
          {num("access_points", "Wi-Fi access points")}
        </>
      ) : (
        <>
          {num("pv_watts", "Panels (W)")}
          {num("battery_wh", "Battery (Wh)")}
          {num("inverter_va", "Inverter (VA)")}
        </>
      )}
      <Field label="Installed on" hint="Installing a new one takes the old one out of service on this date.">
        {(id) => <input id={id} type="date" value={f.installed_on} onChange={(e) => setF({ ...f, installed_on: e.target.value })} required />}
      </Field>
      <ErrorNote error={act.error} />
      <div className="row">
        <Button busy={act.busy}>Save installation</Button>
        <Button type="button" kind="quiet" onClick={() => setForm(null)}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

function Incidents({ site, items, canRecord, done }: { site: string; items: Incident[]; canRecord: boolean; done: () => void }) {
  const [kind, setKind] = useState<"network" | "power">("network");
  const [summary, setSummary] = useState("");
  const [fix, setFix] = useState<Record<string, string>>({});
  const report = useAction(
    () => api(`/v1/infrastructure/sites/${site}/incidents`, { json: { kind, summary } }),
    () => {
      setSummary("");
      done();
    },
  );
  const resolve = useAction((id: string) => api(`/v1/infrastructure/incidents/${id}/resolve`, { json: { resolution: fix[id] ?? "" } }), done);
  return (
    <section className="panel stack">
      <h2>Outages</h2>
      {items.length === 0 ? (
        <Empty title="No outages recorded" />
      ) : (
        <ul className="list">
          {items.map((x) => (
            <li key={x.id} className="stack">
              <span>
                <strong>{words(x.kind)}</strong>: {x.summary}{" "}
                <span className="small muted">
                  {dateTime(x.opened_at)}
                  {x.source === "telemetry" ? " · from telemetry" : " · reported"}
                  {x.resolved_at ? ` · resolved ${dateTime(x.resolved_at)}${x.resolution ? `: ${x.resolution}` : ""}` : ""}
                </span>
              </span>
              {!x.resolved_at && canRecord && (
                <div className="row">
                  <label className="sr" htmlFor={`fix-${x.id}`}>
                    What fixed it
                  </label>
                  <input id={`fix-${x.id}`} placeholder="What fixed it" value={fix[x.id] ?? ""} onChange={(e) => setFix({ ...fix, [x.id]: e.target.value })} />
                  <Button kind="secondary" busy={resolve.busy} onClick={() => void resolve.run(x.id)}>
                    Mark resolved
                  </Button>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
      <ErrorNote error={resolve.error} />
      {canRecord && (
        <form
          className="row"
          onSubmit={(e) => {
            e.preventDefault();
            void report.run();
          }}
        >
          <label className="sr" htmlFor="out-kind">
            Outage kind
          </label>
          <select id="out-kind" value={kind} onChange={(e) => setKind(e.target.value as "network" | "power")}>
            <option value="network">Network</option>
            <option value="power">Power</option>
          </select>
          <label className="sr" htmlFor="out-summary">
            What is wrong
          </label>
          <input id="out-summary" placeholder="What is wrong" value={summary} onChange={(e) => setSummary(e.target.value)} minLength={5} maxLength={500} required />
          <Button busy={report.busy}>Report an outage</Button>
        </form>
      )}
      <ErrorNote error={report.error} />
    </section>
  );
}
