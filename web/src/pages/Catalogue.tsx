/**
 * The curriculum catalogue (ADR-059): every year from Creche to doctorate and the framework that
 * covers it, the official sources and their licences, topic templates to fill in, and loading
 * topics into a curriculum version with the owner's permission reference where it is needed.
 */
import { useState } from "react";
import { api, download, saveBlob } from "../api";
import { useLoad, useSession } from "../session";
import { Button, Empty, ErrorNote, Field, Loading, PageHead, useAction } from "../components/ui";
import type { Items } from "../types";

interface FrameworkSummary {
  id: string;
  name: string;
  band: string;
  authority: string;
  years: string[];
  status: "listed" | "placeholder";
  content_status: string;
  note: string;
  subjects: number;
  programmes: number;
  courses: number;
  institutions: number;
}

interface Coverage {
  years: { year: string; name: string; level: string; frameworks: { id: string; status: string; content_status: string }[] }[];
  gaps: string[];
  frameworks: FrameworkSummary[];
  sources_by_licence: Record<string, number>;
}

interface Source {
  id: string;
  title: string;
  authority: string;
  url: string | null;
  licence: string;
  note: string;
}

interface ProgrammeHit {
  code: string;
  name: string;
  discipline: string;
  courses: number;
  to_check: number;
}

interface Load {
  id: string;
  source_id: string;
  licence: string;
  permission_ref: string | null;
  file_name: string;
  topics_added: number;
  topics_skipped: number;
  loaded_at: string;
}

interface Version {
  version_id: string;
  code: string;
  name: string;
  version: number;
  status: string;
}

export const CONTENT: Record<string, string> = {
  awaiting_permission: "Waiting for the owner's permission",
  source_not_obtained: "Source not yet obtained",
  structure_only: "Programmes and courses listed; topics by each university",
  restricted: "Restricted (military)",
};

export const LICENCE: Record<string, string> = {
  public: "Public",
  permission_required: "Needs permission",
  restricted: "Restricted",
  not_obtained: "Not obtained",
};

export function CataloguePage() {
  const s = useSession();
  const cov = useLoad(() => api<Coverage>("/v1/curriculum-catalogue/coverage"), []);
  const sources = useLoad(() => api<Items<Source>>("/v1/curriculum-catalogue/sources"), []);
  const loads = useLoad(() => api<{ loads: Load[] }>("/v1/curriculum-loads"), []);
  const names = Object.fromEntries((cov.data?.frameworks ?? []).map((f) => [f.id, f.name]));
  return (
    <div className="page">
      <PageHead eyebrow="Curriculum" title="Curriculum catalogue" />
      <p className="small muted">
        Every class year from Creche to doctorate, the curriculum that covers it and whether its content can be loaded.
        Content that is not public is loaded only with its owner's permission.
      </p>
      <ErrorNote error={cov.error ?? sources.error ?? loads.error} />
      {cov.loading && !cov.data && <Loading />}
      {cov.data && (
        <>
          {cov.data.gaps.length > 0 && <p className="note-warn">Years without a curriculum: {cov.data.gaps.join(", ")}</p>}
          <section className="panel stack" aria-label="Frameworks">
            <h2>Frameworks</h2>
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Framework</th>
                    <th>Authority</th>
                    <th>Years</th>
                    <th>Listed</th>
                    <th>Content</th>
                  </tr>
                </thead>
                <tbody>
                  {cov.data.frameworks.map((f) => (
                    <tr key={f.id}>
                      <td>
                        {f.name}
                        {f.status === "placeholder" && <span className="chip"> placeholder</span>}
                      </td>
                      <td>{f.authority}</td>
                      <td>{f.years.length > 6 ? `${f.years[0]} to ${f.years[f.years.length - 1]}` : f.years.join(", ")}</td>
                      <td>
                        {f.subjects ? `${f.subjects} subjects` : f.programmes ? `${f.programmes} programmes, ${f.courses.toLocaleString()} courses` : f.institutions ? `${f.institutions} institutions` : "—"}
                      </td>
                      <td>{CONTENT[f.content_status] ?? f.content_status}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
          <section className="panel stack" aria-label="Class years">
            <h2>Class years</h2>
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Year</th>
                    <th>Covered by</th>
                  </tr>
                </thead>
                <tbody>
                  {cov.data.years.map((y) => (
                    <tr key={y.year}>
                      <td>{y.name}</td>
                      <td>{y.frameworks.map((f) => names[f.id] ?? f.id).join("; ") || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
          <Template frameworks={cov.data.frameworks} />
        </>
      )}
      {s.can("scheme:manage") && sources.data && <LoadTopics sources={sources.data.items} onDone={loads.reload} />}
      <section className="panel stack" aria-label="Loads">
        <h2>Content loaded</h2>
        {loads.data && !loads.data.loads.length && <Empty title="Nothing loaded yet">Topics loaded from a template appear here with their source.</Empty>}
        {(loads.data?.loads.length ?? 0) > 0 && (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>When</th>
                  <th>File</th>
                  <th>Source</th>
                  <th>Permission</th>
                  <th>Added</th>
                  <th>Already there</th>
                </tr>
              </thead>
              <tbody>
                {loads.data!.loads.map((l) => (
                  <tr key={l.id}>
                    <td>{new Date(l.loaded_at).toLocaleString()}</td>
                    <td>{l.file_name}</td>
                    <td>
                      {l.source_id} ({LICENCE[l.licence] ?? l.licence})
                    </td>
                    <td>{l.permission_ref ?? "—"}</td>
                    <td>{l.topics_added}</td>
                    <td>{l.topics_skipped}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      {sources.data && (
        <section className="panel stack" aria-label="Sources">
          <h2>Sources</h2>
          <ul className="list">
            {sources.data.items.map((x) => (
              <li key={x.id}>
                <strong>{x.title}</strong> — {x.authority}. {LICENCE[x.licence] ?? x.licence}.{" "}
                {x.url && (
                  <a href={x.url} target="_blank" rel="noopener noreferrer">
                    Source
                  </a>
                )}
                <div className="small muted">{x.note}</div>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

function Template({ frameworks }: { frameworks: FrameworkSummary[] }) {
  const listed = frameworks.filter((f) => f.status === "listed" && (f.subjects || f.programmes));
  const [fw, setFw] = useState(listed[0]?.id ?? "");
  const [years, setYears] = useState("");
  const [q, setQ] = useState("");
  const [programme, setProgramme] = useState("");
  const current = listed.find((f) => f.id === fw);
  const hits = useLoad(
    () => (current?.programmes ? api<Items<ProgrammeHit>>(`/v1/curriculum-catalogue/${fw}/programmes`, { query: { q } }) : Promise.resolve({ items: [] as ProgrammeHit[] })),
    [fw, q],
  );
  const get = useAction(async () => {
    const f = await download(`/v1/curriculum-catalogue/${fw}/template`, { years, ...(programme ? { programme } : {}) });
    saveBlob(f.blob, f.name);
  });
  const needsProgramme = !!current?.programmes && !programme;
  return (
    <section className="panel stack" aria-label="Topic template">
      <h2>Topic template</h2>
      <p className="small muted">A spreadsheet with one row for each subject and year. Add a row for each topic with its term, week, title and learning outcomes, then load it below.</p>
      <div className="filters">
        <Field label="Framework">
          {(id) => (
            <select id={id} value={fw} onChange={(e) => (setFw(e.target.value), setProgramme(""))}>
              {listed.map((f) => (
                <option key={f.id} value={f.id}>
                  {f.name}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label="Years" hint="For example P4, P5; leave empty for all">
          {(id) => <input id={id} value={years} onChange={(e) => setYears(e.target.value)} maxLength={200} />}
        </Field>
      </div>
      {!!current?.programmes && (
        <div className="filters">
          <Field label="Find a programme">
            {(id) => <input id={id} value={q} onChange={(e) => setQ(e.target.value)} maxLength={100} placeholder="Computer science" />}
          </Field>
          <Field label="Programme">
            {(id) => (
              <select id={id} value={programme} onChange={(e) => setProgramme(e.target.value)}>
                <option value="">Choose…</option>
                {(hits.data?.items ?? []).map((p) => (
                  <option key={p.code} value={p.code}>
                    {p.name} ({p.discipline}, {p.courses} courses{p.to_check ? `, ${p.to_check} to check` : ""})
                  </option>
                ))}
              </select>
            )}
          </Field>
        </div>
      )}
      <ErrorNote error={get.error ?? hits.error} />
      <div>
        <Button kind="secondary" busy={get.busy} disabled={!fw || needsProgramme} onClick={() => get.run()}>
          Download template
        </Button>
      </div>
    </section>
  );
}

function LoadTopics({ sources, onDone }: { sources: Source[]; onDone: () => void }) {
  const versions = useLoad(() => api<Items<Version>>("/v1/curricula"), []);
  const usable = sources.filter((x) => x.licence !== "not_obtained");
  const [version, setVersion] = useState("");
  const [source, setSource] = useState("");
  const [ref, setRef] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [result, setResult] = useState<Load | null>(null);
  const v = version || versions.data?.items[0]?.version_id || "";
  const src = usable.find((x) => x.id === source);
  const needsRef = !!src && src.licence !== "public";
  const load = useAction(
    () => {
      setResult(null);
      const form = new FormData();
      form.append("file", file!);
      form.append("source_id", source);
      if (ref.trim()) form.append("permission_ref", ref.trim());
      return api<Load>(`/v1/curricula/${v}/topic-loads`, { form });
    },
    (r) => (setResult(r), setFile(null), onDone()),
  );
  return (
    <section className="panel stack" aria-label="Load topics">
      <h2>Load topics</h2>
      <p className="small muted">The whole file loads or none of it. Topics already in the same term and week are left as they are.</p>
      <div className="filters">
        <Field label="Curriculum">
          {(id) => (
            <select id={id} value={v} onChange={(e) => setVersion(e.target.value)}>
              {(versions.data?.items ?? []).map((x) => (
                <option key={x.version_id} value={x.version_id}>
                  {x.name} (version {x.version}, {x.status})
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label="Where the topics come from">
          {(id) => (
            <select id={id} value={source} onChange={(e) => setSource(e.target.value)}>
              <option value="">Choose…</option>
              {usable.map((x) => (
                <option key={x.id} value={x.id}>
                  {x.title} ({LICENCE[x.licence]})
                </option>
              ))}
            </select>
          )}
        </Field>
        {needsRef && (
          <Field label="Permission reference" hint={`The reference ${src!.authority} gave with its permission`}>
            {(id) => <input id={id} value={ref} onChange={(e) => setRef(e.target.value)} maxLength={200} required />}
          </Field>
        )}
        <Field label="Filled-in template (CSV)">
          {(id) => <input id={id} type="file" accept=".csv,text/csv" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />}
        </Field>
      </div>
      <ErrorNote error={load.error ?? versions.error} />
      {result && (
        <p className="note-info" role="status">
          Loaded {result.topics_added} topics from {result.file_name}; {result.topics_skipped} were already there.
        </p>
      )}
      <div>
        <Button busy={load.busy} disabled={!v || !source || !file || (needsRef && ref.trim().length < 3)} onClick={() => load.run()}>
          Load topics
        </Button>
      </div>
    </section>
  );
}
