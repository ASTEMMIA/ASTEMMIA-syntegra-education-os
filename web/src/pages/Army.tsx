/**
 * Army education (ADR-049): the Nigerian Army's education estate. The Education Corps, the
 * Directorate of Command Schools Services with its formations, Training and Doctrine Command
 * with its training and medical schools, and the Ministry of Defence's Education Services
 * Department; every school with its military profile and whether its record is confirmed or
 * still to confirm; and one school's classes, from Creche to the last primary arm.
 */
import { useState } from "react";
import { Link, useParams } from "react-router";
import { api } from "../api";
import { useLoad, useSession } from "../session";
import { Dl, ErrorNote, Field, Loading, PageHead } from "../components/ui";
import { Emblem } from "../components/Emblem";

export interface ArmySchool {
  institution_id: string;
  institution_code: string;
  name: string;
  school_type: string;
  school_type_name: string;
  body: string;
  provider: string;
  formation: string;
  barracks: string | null;
  state: string;
  lga: string;
  address: string;
  levels: string[];
  boarding: string;
  gender: string;
  emphasis: string;
  model_school: boolean;
  classes: number;
  learners: number;
  verification: "confirmed" | "to_confirm";
  verification_note: string | null;
  sources: string[];
}

interface Formation {
  scope_node_id: string;
  name: string;
  schools: number;
  by_type: Record<string, number>;
}

interface Body {
  code: string;
  name: string;
  scope_node_id: string;
  schools: number;
  formations: Formation[];
}

export interface ArmyOverview {
  service: string;
  bodies: Body[];
  schools: ArmySchool[];
  by_type: Record<string, number>;
  by_state: Record<string, number>;
  by_verification: Record<string, number>;
  classes: number;
  learners: number;
}

interface ClassRow {
  id: string;
  name: string;
  year_code: string;
  year_name: string;
  level: string;
  arm: string;
  capacity: number;
  size: number;
  session_name: string;
}

const BODY_ROLE: Record<string, string> = {
  NAEC: "Runs the Army's education: its colleges, university and education centres",
  DCSS: "Runs the Command Schools in every formation",
  TRADOC: "Runs the Army's training schools, corps schools, depots and medical schools",
  "MOD-ESD": "Monitors the tri-service schools and oversees the defence academies",
};
const BOARDING: Record<string, string> = { day: "Day", boarding: "Boarding", day_and_boarding: "Day and boarding" };
const n = (v: number) => v.toLocaleString();

export function Verified({ v }: { v: ArmySchool["verification"] }) {
  return v === "confirmed" ? (
    <span className="status tone-good">Confirmed</span>
  ) : (
    <span className="status tone-warn">To confirm</span>
  );
}

function Tile({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="tile">
      <span className="tile-label">{label}</span>
      <span className="tile-value">{value}</span>
      {note && <span className="tile-note">{note}</span>}
    </div>
  );
}

export function ArmyPage() {
  const s = useSession();
  const o = useLoad(() => api<ArmyOverview>("/v1/defence/overview"), []);
  const [body, setBody] = useState("");
  const [kind, setKind] = useState("");
  const [check, setCheck] = useState("");
  const [q, setQ] = useState("");
  if (o.loading && !o.data) return <Loading what="Loading the Army's schools" />;
  if (o.error && !o.data) return <ErrorNote error={o.error} />;
  const d = o.data!;
  const formations = d.bodies.reduce((a, b) => a + b.formations.length, 0);
  const types = [...new Map(d.schools.map((x) => [x.school_type, x.school_type_name])).entries()].sort((a, b) =>
    a[1].localeCompare(b[1]),
  );
  const needle = q.trim().toLowerCase();
  const shown = d.schools.filter(
    (x) =>
      (!body || x.body === body) &&
      (!kind || x.school_type === kind) &&
      (!check || x.verification === check) &&
      (!needle || `${x.name} ${x.address} ${x.barracks ?? ""}`.toLowerCase().includes(needle)),
  );
  return (
    <div className="page">
      <div className="army-head">
        <Emblem code={s.me?.tenant_code} size={96} className="army-emblem" />
        <PageHead eyebrow={d.service} title="Army education">
          <span className="small muted">
            Nigerian Army Education Corps · Directorate of Command Schools Services · Training and Doctrine Command ·
            Ministry of Defence, Education Services Department ·{" "}
            <Link to="/army/performance">Performance dashboard</Link>
          </span>
        </PageHead>
      </div>
      <section className="tiles" aria-label="Headline figures">
        <Tile label="Schools and institutions" value={n(d.schools.length)} note={`${Object.keys(d.by_state).length} states`} />
        <Tile label="Formations" value={n(formations)} note="Divisions, garrison and TRADOC" />
        <Tile
          label="Records confirmed"
          value={n(d.by_verification.confirmed ?? 0)}
          note={`${n(d.by_verification.to_confirm ?? 0)} still to confirm`}
        />
        <Tile label="Classes open" value={n(d.classes)} />
        <Tile label="Learners enrolled" value={n(d.learners)} />
      </section>
      <section className="card" aria-label="Education bodies">
        <h2>Education bodies</h2>
        <table className="table">
          <thead>
            <tr>
              <th>Body</th>
              <th>Role</th>
              <th className="num">Schools</th>
            </tr>
          </thead>
          <tbody>
            {d.bodies.map((b) => (
              <tr key={b.code}>
                <td>
                  <strong>{b.name}</strong> <span className="muted small">({b.code})</span>
                </td>
                <td>{BODY_ROLE[b.code] ?? ""}</td>
                <td className="num">{n(b.schools)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
      {d.bodies
        .filter((b) => b.formations.length > 0)
        .map((b) => (
          <section className="card" aria-label={`${b.code} formations`} key={b.code}>
            <h2>{b.name}: formations</h2>
            <table className="table">
              <thead>
                <tr>
                  <th>Formation</th>
                  <th className="num">Schools</th>
                  <th>School types</th>
                </tr>
              </thead>
              <tbody>
                {b.formations.map((f) => (
                  <tr key={f.scope_node_id}>
                    <td>{f.name}</td>
                    <td className="num">{n(f.schools)}</td>
                    <td className="small">
                      {Object.entries(f.by_type)
                        .map(([t, c]) => `${t} ${c}`)
                        .join(", ") || <span className="muted">None registered yet</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        ))}
      <section className="card" aria-label="Schools and institutions">
        <h2>
          Schools and institutions{" "}
          <span className="muted small">
            ({n(shown.length)} of {n(d.schools.length)})
          </span>
        </h2>
        <p className="small muted">
          Confirmed: on an official roll or the Army's own record. To confirm: found in other public sources, or a
          detail such as the local government area is inferred. The Directorate, the Corps and TRADOC confirm each
          record before go-live.
        </p>
        <div className="filters">
          <Field label="Body">
            {(id) => (
              <select id={id} value={body} onChange={(e) => setBody(e.target.value)}>
                <option value="">All bodies</option>
                {d.bodies.map((b) => (
                  <option key={b.code} value={b.code}>
                    {b.name}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Field label="Type">
            {(id) => (
              <select id={id} value={kind} onChange={(e) => setKind(e.target.value)}>
                <option value="">All types</option>
                {types.map(([code, name]) => (
                  <option key={code} value={code}>
                    {name}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Field label="Record">
            {(id) => (
              <select id={id} value={check} onChange={(e) => setCheck(e.target.value)}>
                <option value="">Confirmed and to confirm</option>
                <option value="confirmed">Confirmed</option>
                <option value="to_confirm">To confirm</option>
              </select>
            )}
          </Field>
          <Field label="Search">
            {(id) => (
              <input id={id} type="search" value={q} placeholder="Name, town, LGA or barracks" onChange={(e) => setQ(e.target.value)} />
            )}
          </Field>
        </div>
        <table className="table">
          <thead>
            <tr>
              <th>Name</th>
              <th>Type</th>
              <th>Formation</th>
              <th>State</th>
              <th>Levels</th>
              <th>Record</th>
              <th className="num">Classes</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((x) => (
              <tr key={x.institution_id}>
                <td>
                  <Link to={`/army/schools/${x.institution_id}`}>{x.name}</Link>
                </td>
                <td className="small">{x.school_type_name}</td>
                <td>{x.formation}</td>
                <td>{x.state}</td>
                <td className="small">{x.levels.join(", ")}</td>
                <td>
                  <Verified v={x.verification} />
                </td>
                <td className="num">{n(x.classes)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}

export function ArmySchoolPage() {
  const { id } = useParams();
  const s = useSession();
  const school = useLoad(() => api<ArmySchool>(`/v1/defence/schools/${id}`), [id]);
  const classes = useLoad(() => api<{ items: ClassRow[] }>(`/v1/institutions/${id}/classes`), [id]);
  if (school.loading && !school.data) return <Loading />;
  if (school.error && !school.data) return <ErrorNote error={school.error} />;
  const x = school.data!;
  const rows = classes.data?.items ?? [];
  const years = rows.reduce<Record<string, ClassRow[]>>((a, c) => ((a[c.year_name] ??= []).push(c), a), {});
  return (
    <div className="page">
      <div className="army-head">
        <Emblem code={s.me?.tenant_code} size={72} className="army-emblem" />
        <PageHead eyebrow={`${x.formation} · ${x.school_type_name}`} title={x.name}>
          <Link to="/army">All Army schools</Link>
        </PageHead>
      </div>
      <section className="card" aria-label="Military school profile">
        <h2>Profile</h2>
        <Dl
          rows={[
            ["Institution ID", x.institution_code],
            ["School type", `${x.school_type_name} (${x.school_type})`],
            ["Registered by", x.body],
            ["Formation", x.formation],
            ["Barracks", x.barracks ?? "Not recorded"],
            ["Address", x.address],
            ["Local government area", `${x.lga}, ${x.state}`],
            ["Levels", x.levels.join(", ")],
            ["Day or boarding", BOARDING[x.boarding] ?? x.boarding],
            ["Learners", x.gender === "mixed" ? "Girls and boys" : x.gender === "boys" ? "Boys" : "Girls"],
          ]}
        />
      </section>
      <section className="card" aria-label="Record">
        <h2>
          Record <Verified v={x.verification} />
        </h2>
        {x.verification_note && <p>{x.verification_note}</p>}
        {x.sources.length > 0 ? (
          <>
            <h3 className="small muted">Sources</h3>
            <ul className="small">
              {x.sources.map((u) => (
                <li key={u}>
                  <a href={u} target="_blank" rel="noreferrer noopener">
                    {u}
                  </a>
                </li>
              ))}
            </ul>
          </>
        ) : (
          <p className="small muted">Supplied by the Army; no public source needed.</p>
        )}
      </section>
      <section className="card" aria-label="Classes">
        <h2>
          Classes{rows[0] ? ` · ${rows[0].session_name}` : ""} <span className="muted small">({rows.length} classes)</span>
        </h2>
        {classes.error && <ErrorNote error={classes.error} />}
        {rows.length === 0 && !classes.loading && <p className="muted">No classes open yet.</p>}
        {rows.length > 0 && (
          <table className="table">
            <thead>
              <tr>
                <th>Year</th>
                <th>Arms</th>
                <th className="num">Places</th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(years).map(([year, cs]) => (
                <tr key={year}>
                  <td>{year}</td>
                  <td>{cs.map((c) => c.name).join(", ")}</td>
                  <td className="num">{n(cs.reduce((a, c) => a + c.capacity, 0))}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}
