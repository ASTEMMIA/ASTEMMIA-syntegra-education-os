/**
 * External examinations (ADR-036): WAEC, NECO, NABTEB, NBAIS, JAMB, Cambridge, Pearson, the IB
 * and the other bodies in the catalogues.
 * - A series is one sitting of one examination at the school. For an examination the school
 *   enters candidates for, it must be the body's exam centre (Education bodies).
 * - Candidates are entered with their subjects while the series is open; closing the entries
 *   freezes them and the entry list goes to the body.
 * - Results come back as the body's results file, or from its exchange where one is connected.
 */
import { useMemo, useState } from "react";
import { Link, useParams } from "react-router";
import { api, download, saveBlob } from "../api";
import { useAcademicSession, useClasses } from "../academic";
import { useLoad, useSession } from "../session";
import { Button, DemoBadge, Dl, Empty, ErrorNote, Field, Loading, PageHead, Status, useAction } from "../components/ui";
import type { Items } from "../types";
import { NeedInstitution } from "../App";

// --------------------------------------------------------------------------- shapes

export interface ExamOption {
  body_code: string;
  body_name: string;
  exam_code: string;
  exam_name: string;
  category: string | null;
  entry: "centre" | "individual";
  grading_label: string | null;
  scored: boolean;
  centre_number: string | null;
  years: string[];
  subjects: { code: string; name: string }[];
  min_subjects: number;
  max_subjects: number;
  required_subjects: string[];
}

interface Series extends Omit<ExamOption, "category"> {
  id: string;
  institution_name: string;
  category: string | null;
  year: number;
  sitting: string;
  entries_close: string | null;
  status: "open" | "closed" | "results";
  grades: string[];
  entered: number;
  withdrawn: number;
  released: number;
  withheld: number;
  closed_at: string | null;
  note: string | null;
}

export interface SubjectResult {
  code: string;
  name: string;
  grade: string | null;
  score: string | null;
  standing: string | null;
  taught?: boolean | null; // ADR-037: null when the school has no such subject
  untaught_reason?: string | null;
}

interface Entry {
  id: string;
  learner_id: string;
  name: string;
  learner_number: string;
  year_code: string | null;
  candidate_number: string;
  status: "entered" | "withdrawn";
  result_status: "pending" | "released" | "withheld" | "cancelled";
  subjects: SubjectResult[];
  summary: string | null;
  demo: boolean;
}

interface ImportRow {
  id: string;
  source: string;
  rows: number;
  released: number;
  withheld: number;
  changed: number;
  at: string;
}

interface Detail {
  series: Series;
  entries: Entry[];
  imports: ImportRow[];
}

interface Member {
  learner_id: string;
  surname: string;
  first_name: string;
  demo: boolean;
}

export interface LearnerExam {
  series_id: string;
  body_code: string;
  body_name: string;
  exam_name: string;
  year: number;
  sitting: string;
  institution_name: string;
  candidate_number: string;
  result_status: string;
  subjects: SubjectResult[];
  summary: string | null;
}

// --------------------------------------------------------------------------- helpers

/** "WAEC · WASSCE for School Candidates (centre 4123456)" */
export function examLabel(o: Pick<ExamOption, "body_code" | "exam_name" | "entry" | "centre_number">): string {
  const where = o.entry === "centre" ? ` (centre ${o.centre_number})` : " (candidates register themselves)";
  return `${o.body_code} · ${o.exam_name}${where}`;
}

/** One subject's result as shown: "B3", "72", "Withheld" or "awaited". */
export function resultText(x: SubjectResult, status: string): string {
  if (status === "withheld") return "withheld";
  if (status !== "released") return "awaited";
  if (x.grade && x.score) return `${x.grade} (${Number(x.score)})`;
  if (x.grade) return x.grade;
  return x.score !== null ? String(Number(x.score)) : "–";
}

/** Subject names typed one per line or separated by commas, without blanks or repeats. */
export function subjectsFromText(text: string): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const raw of text.split(/[\n,;]/)) {
    const name = raw.trim().replace(/\s+/g, " ");
    if (name && !seen.has(name.toLowerCase())) {
      seen.add(name.toLowerCase());
      out.push(name);
    }
  }
  return out;
}

/** How many more subjects are needed, or too many: a hint under the subject list. */
export function subjectHint(chosen: number, min: number, max: number): string {
  if (chosen < min) return `Choose at least ${min} (${chosen} chosen).`;
  if (chosen > max) return `At most ${max} (${chosen} chosen).`;
  return `${chosen} chosen.`;
}

const STATUS_LABEL: Record<Series["status"], string> = { open: "Entries open", closed: "Entries closed", results: "Results in" };

// --------------------------------------------------------------------------- the list

export function ExternalExamsPage() {
  const s = useSession();
  const inst = s.institution?.id;
  const list = useLoad(
    () => (inst ? api<Series[]>("/v1/exam-series", { query: { institution_id: inst } }) : Promise.resolve([] as Series[])),
    [inst],
  );
  if (!inst) return <NeedInstitution />;
  return (
    <div className="page">
      <PageHead eyebrow="Examinations" title="External examinations" />
      <p className="small muted">
        WAEC, NECO, NABTEB, NBAIS, JAMB and international examinations. Open a series for each sitting, enter your candidates, send the entry list to the body
        and bring the results back.
      </p>
      <NewSeries institutionId={inst} onDone={list.reload} />
      {list.loading && !list.data && <Loading />}
      <ErrorNote error={list.error} />
      {list.data && !list.data.length && <Empty title="No examination series yet">Open one above.</Empty>}
      {!!list.data?.length && (
        <table className="table">
          <caption className="sr-only">Examination series</caption>
          <thead>
            <tr>
              <th>Examination</th>
              <th>Sitting</th>
              <th>Candidates</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {list.data.map((x) => (
              <tr key={x.id}>
                <td>
                  <Link to={`/external-exams/${x.id}`}>
                    {x.body_code} · {x.exam_name}
                  </Link>
                </td>
                <td>
                  {x.sitting} {x.year}
                </td>
                <td>{x.entered}</td>
                <td>
                  <span className={`status tone-${x.status === "results" ? "good" : x.status === "open" ? "info" : "muted"}`}>{STATUS_LABEL[x.status]}</span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

function NewSeries({ institutionId, onDone }: { institutionId: string; onDone: () => void }) {
  const opts = useLoad(() => api<ExamOption[]>(`/v1/institutions/${institutionId}/exam-options`), [institutionId]);
  const [key, setKey] = useState("");
  const [year, setYear] = useState(new Date().getFullYear() + 1);
  const [sitting, setSitting] = useState("May/June");
  const [close, setClose] = useState("");
  const [open, setOpen] = useState(false);
  const items = opts.data ?? [];
  const chosen = items.find((o) => `${o.body_code}/${o.exam_code}` === key) ?? null;
  const centre = items.filter((o) => o.entry === "centre");
  const own = items.filter((o) => o.entry === "individual");
  const save = useAction(
    () =>
      api<Series>("/v1/exam-series", {
        json: {
          institution_id: institutionId,
          body_code: chosen!.body_code,
          exam_code: chosen!.exam_code,
          year,
          sitting,
          entries_close: close || null,
        },
      }),
    () => {
      setOpen(false);
      setKey("");
      onDone();
    },
  );
  if (!open)
    return (
      <div className="row">
        <Button onClick={() => setOpen(true)}>Open a series</Button>
      </div>
    );
  return (
    <form
      className="panel stack"
      aria-label="New examination series"
      onSubmit={(e) => {
        e.preventDefault();
        void save.run();
      }}
    >
      <h2>Open a series</h2>
      <ErrorNote error={opts.error} />
      {opts.data && !centre.length && (
        <p className="note-info">
          The school is not an exam centre for any examination yet. Record its centre numbers under Education bodies to enter candidates for WAEC, NECO and others.
        </p>
      )}
      <Field label="Examination">
        {(id) => (
          <select id={id} value={key} onChange={(e) => setKey(e.target.value)} required>
            <option value="">Choose…</option>
            {!!centre.length && (
              <optgroup label="The school enters candidates">
                {centre.map((o) => (
                  <option key={`${o.body_code}/${o.exam_code}`} value={`${o.body_code}/${o.exam_code}`}>
                    {examLabel(o)}
                  </option>
                ))}
              </optgroup>
            )}
            {!!own.length && (
              <optgroup label="Candidates register themselves">
                {own.map((o) => (
                  <option key={`${o.body_code}/${o.exam_code}`} value={`${o.body_code}/${o.exam_code}`}>
                    {o.body_code} · {o.exam_name}
                  </option>
                ))}
              </optgroup>
            )}
          </select>
        )}
      </Field>
      {chosen && (
        <p className="small muted">
          {chosen.body_name}. {chosen.grading_label && `Results: ${chosen.grading_label}. `}
          {chosen.subjects.length > 0 && `${chosen.min_subjects === chosen.max_subjects ? chosen.min_subjects : `${chosen.min_subjects} to ${chosen.max_subjects}`} subjects. `}
          {chosen.years.length > 0 && `For ${chosen.years.join(" or ")}.`}
        </p>
      )}
      <div className="filters">
        <Field label="Year">{(id) => <input id={id} type="number" value={year} onChange={(e) => setYear(Number(e.target.value))} required />}</Field>
        <Field label="Sitting" hint="As the body names it, e.g. May/June">
          {(id) => <input id={id} value={sitting} onChange={(e) => setSitting(e.target.value)} required minLength={2} maxLength={40} />}
        </Field>
        <Field label="Entries close">{(id) => <input id={id} type="date" value={close} onChange={(e) => setClose(e.target.value)} />}</Field>
      </div>
      <ErrorNote error={save.error} />
      <div className="row">
        <Button busy={save.busy} disabled={!chosen}>
          Open series
        </Button>
        <Button kind="quiet" type="button" onClick={() => setOpen(false)}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

// --------------------------------------------------------------------------- one series

export function ExamSeriesPage() {
  const { id } = useParams();
  const d = useLoad(() => api<Detail>(`/v1/exam-series/${id}`), [id]);
  const [said, setSaid] = useState<string | null>(null);
  const close = useAction(() => api<Series>(`/v1/exam-series/${id}/close`, { method: "POST" }), () => {
    setSaid("Entries closed. Download the entry list and send it to the body.");
    d.reload();
  });
  const fetchResults = useAction(() => api<ImportRow>(`/v1/exam-series/${id}/fetch-results`, { method: "POST" }), (r) => {
    setSaid(`Results fetched: ${r.released} released, ${r.withheld} withheld.`);
    d.reload();
  });
  const entryList = useAction(async () => {
    const f = await download(`/v1/exam-series/${id}/entries.csv`);
    saveBlob(f.blob, f.name);
  });
  if (d.loading && !d.data) return <Loading />;
  if (d.error) return <ErrorNote error={d.error} />;
  const { series: x, entries, imports } = d.data!;
  return (
    <div className="page">
      <PageHead eyebrow={`${x.body_code} · ${x.sitting} ${x.year}`} title={x.exam_name}>
        <span className={`status tone-${x.status === "results" ? "good" : x.status === "open" ? "info" : "muted"}`}>{STATUS_LABEL[x.status]}</span>
      </PageHead>
      <Dl
        rows={[
          ["Body", x.body_name],
          ["Centre number", x.centre_number ?? "Candidates register themselves"],
          ["Entries close", x.entries_close ?? "Not set"],
          ["Candidates", `${x.entered} entered${x.withdrawn ? `, ${x.withdrawn} withdrawn` : ""}`],
          ["Results", x.status === "results" ? `${x.released} released${x.withheld ? `, ${x.withheld} withheld` : ""}` : "Not in yet"],
        ]}
      />
      {said && (
        <p className="note-info" role="status">
          {said}
        </p>
      )}
      <div className="row wrap">
        {x.status === "open" && (
          <Button busy={close.busy} disabled={!x.entered} onClick={() => void close.run()}>
            Close entries
          </Button>
        )}
        <Button kind="secondary" busy={entryList.busy} disabled={!x.entered} onClick={() => void entryList.run()}>
          Download entry list
        </Button>
        {x.status !== "open" && (
          <Button kind="secondary" busy={fetchResults.busy} onClick={() => void fetchResults.run()}>
            Fetch results from {x.body_code}
          </Button>
        )}
      </div>
      <ErrorNote error={close.error ?? fetchResults.error ?? entryList.error} />
      {x.status === "open" && <EnterCandidates series={x} entered={entries} onDone={d.reload} />}
      {x.status !== "open" && (
        <ImportResults
          seriesId={x.id}
          onDone={(r) => {
            setSaid(`Results imported: ${r.released} released, ${r.withheld} withheld, ${r.changed} changed.`);
            d.reload();
          }}
        />
      )}
      <Candidates series={x} entries={entries} onChange={d.reload} />
      {!!imports.length && (
        <section className="stack">
          <h2>Results brought in</h2>
          <ul className="plain">
            {imports.map((i) => (
              <li key={i.id} className="small">
                {new Date(i.at).toLocaleString()}: {i.source === "file" ? "results file" : i.source.replace("exchange:", "exchange ")}, {i.rows} rows, {i.released}{" "}
                released, {i.withheld} withheld, {i.changed} changed
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

function Candidates({ series, entries, onChange }: { series: Series; entries: Entry[]; onChange: () => void }) {
  const withdraw = useAction((entryId: string) => api(`/v1/exam-entries/${entryId}/withdraw`, { method: "POST" }), onChange);
  if (!entries.length) return <Empty title="No candidates yet" />;
  return (
    <section className="stack">
      <h2>Candidates</h2>
      <ErrorNote error={withdraw.error} />
      <table className="table">
        <caption className="sr-only">Candidates</caption>
        <thead>
          <tr>
            <th>Candidate number</th>
            <th>Name</th>
            <th>Subjects and results</th>
            <th>Status</th>
            {series.status === "open" && <th />}
          </tr>
        </thead>
        <tbody>
          {entries.map((e) => (
            <tr key={e.id} className={e.status === "withdrawn" ? "muted" : undefined}>
              <td>{e.candidate_number}</td>
              <td>
                {e.name} <DemoBadge demo={e.demo} />
              </td>
              <td>
                <ul className="plain small" aria-label={`Subjects for ${e.name}`}>
                  {e.subjects.map((x) => (
                    <li key={x.code}>
                      {x.name}: <strong>{resultText(x, e.result_status)}</strong>
                      {x.taught === false && <span className="muted"> (not taught here: {x.untaught_reason})</span>}
                    </li>
                  ))}
                </ul>
                {e.summary && <p className="small">{e.summary}</p>}
              </td>
              <td>
                <Status value={e.status === "withdrawn" ? "withdrawn" : e.result_status === "pending" ? "entered" : e.result_status} />
              </td>
              {series.status === "open" && (
                <td>
                  {e.status === "entered" && (
                    <Button kind="quiet" busy={withdraw.busy} onClick={() => void withdraw.run(e.id)}>
                      Withdraw
                    </Button>
                  )}
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

function EnterCandidates({ series, entered, onDone }: { series: Series; entered: Entry[]; onDone: () => void }) {
  const s = useSession();
  const { session } = useAcademicSession();
  const classes = useClasses(s.institution?.id, session?.id);
  const eligible = (classes.data?.items ?? []).filter((c) => !series.years.length || series.years.includes(c.year_code));
  const [classId, setClassId] = useState("");
  const members = useLoad(
    () => (classId ? api<Items<Member>>(`/v1/classes/${classId}/learners`) : Promise.resolve({ items: [] as Member[] })),
    [classId],
  );
  const listed = series.subjects.length > 0;
  const [codes, setCodes] = useState<string[]>(series.required_subjects);
  const [names, setNames] = useState("");
  const [picked, setPicked] = useState<string[]>([]);
  const [number, setNumber] = useState("");
  const [done, setDone] = useState<string | null>(null);
  const [untaught, setUntaught] = useState("");
  const overseer = s.can("curriculum:oversee");
  const already = useMemo(() => new Set(entered.filter((e) => e.status === "entered").map((e) => e.learner_id)), [entered]);
  const reason = untaught.trim() || null;
  const subjects = (listed ? codes.map((code) => ({ code })) : subjectsFromText(names).map((name) => ({ name }))).map((x) => (reason ? { ...x, untaught_reason: reason } : x));
  const individual = series.entry === "individual";
  const enter = useAction(
    async () => {
      for (const learner_id of picked) {
        await api(`/v1/exam-series/${series.id}/entries`, {
          method: "PUT",
          json: { learner_id, subjects, candidate_number: individual ? number : null },
        });
      }
      return picked.length;
    },
    (n) => {
      setDone(`${n} candidate${n === 1 ? "" : "s"} entered.`);
      setPicked([]);
      setNumber("");
      onDone();
    },
  );
  const toggle = (list: string[], v: string) => (list.includes(v) ? list.filter((x) => x !== v) : [...list, v]);
  return (
    <form
      className="panel stack"
      aria-label="Enter candidates"
      onSubmit={(e) => {
        e.preventDefault();
        setDone(null);
        void enter.run();
      }}
    >
      <h2>Enter candidates</h2>
      <div className="filters">
        <Field label="Class">
          {(id) => (
            <select id={id} value={classId} onChange={(e) => setClassId(e.target.value)}>
              <option value="">Choose…</option>
              {eligible.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          )}
        </Field>
        {individual && (
          <Field label="Candidate number" hint={`The number ${series.body_code} gave the candidate`}>
            {(id) => <input id={id} value={number} onChange={(e) => setNumber(e.target.value)} required />}
          </Field>
        )}
      </div>
      {classId && (
        <fieldset>
          <legend>Learners</legend>
          {members.loading && !members.data && <Loading />}
          {(members.data?.items ?? []).map((m) => (
            <label key={m.learner_id} className="check">
              <input
                type={individual ? "radio" : "checkbox"}
                name="learner"
                checked={picked.includes(m.learner_id)}
                onChange={() => setPicked(individual ? [m.learner_id] : toggle(picked, m.learner_id))}
              />{" "}
              {m.surname}, {m.first_name} {already.has(m.learner_id) && <span className="small muted">(entered)</span>} <DemoBadge demo={m.demo} />
            </label>
          ))}
        </fieldset>
      )}
      {listed ? (
        <fieldset>
          <legend>Subjects</legend>
          <p className="small muted">{subjectHint(codes.length, series.min_subjects, series.max_subjects)}</p>
          <div className="columns">
            {series.subjects.map((x) => (
              <label key={x.code} className="check">
                <input
                  type="checkbox"
                  checked={codes.includes(x.code)}
                  disabled={series.required_subjects.includes(x.code)}
                  onChange={() => setCodes(toggle(codes, x.code))}
                />{" "}
                {x.name}
              </label>
            ))}
          </div>
        </fieldset>
      ) : (
        <Field label="Subjects" hint="One per line, as the body names them">
          {(id) => <textarea id={id} rows={3} value={names} onChange={(e) => setNames(e.target.value)} />}
        </Field>
      )}
      {overseer && (
        <Field label="Why were some subjects not taught here?" hint="Only if the school did not teach the learner a subject being entered. Kept with the entry and shown on curriculum oversight.">
          {(id) => <input id={id} value={untaught} onChange={(e) => setUntaught(e.target.value)} maxLength={200} />}
        </Field>
      )}
      <ErrorNote error={enter.error} />
      {done && (
        <p className="note-info" role="status">
          {done}
        </p>
      )}
      <div className="row">
        <Button busy={enter.busy} disabled={!picked.length || !subjects.length}>
          Enter {picked.length > 1 ? `${picked.length} candidates` : "candidate"}
        </Button>
      </div>
    </form>
  );
}

function ImportResults({ seriesId, onDone }: { seriesId: string; onDone: (r: ImportRow) => void }) {
  const [text, setText] = useState("");
  const save = useAction(() => api<ImportRow>(`/v1/exam-series/${seriesId}/results`, { json: { csv: text } }), (r) => {
    setText("");
    onDone(r);
  });
  return (
    <form
      className="panel stack"
      aria-label="Import results"
      onSubmit={(e) => {
        e.preventDefault();
        void save.run();
      }}
    >
      <h2>Import the results file</h2>
      <p className="small muted">
        Columns: candidate_number, subject (code or name), grade, score, status (withheld for a candidate whose results the body is holding). A file with any error
        changes nothing.
      </p>
      <Field label="Results (CSV)">
        {(id) => (
          <>
            <input
              type="file"
              accept=".csv,text/csv"
              aria-label="Choose a results file"
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) void f.text().then(setText);
              }}
            />
            <textarea id={id} rows={5} value={text} onChange={(e) => setText(e.target.value)} />
          </>
        )}
      </Field>
      <ErrorNote error={save.error} />
      <div className="row">
        <Button busy={save.busy} disabled={!text.trim()}>
          Import results
        </Button>
      </div>
    </form>
  );
}

// --------------------------------------------------------------------------- for parents

/** A child's external examinations on "My children". */
export function ChildExams({ learnerId, name }: { learnerId: string; name: string }) {
  const d = useLoad(() => api<LearnerExam[]>(`/v1/learners/${learnerId}/external-exams`), [learnerId]);
  if (!d.data?.length) return null;
  return (
    <section className="stack" aria-label={`External examinations for ${name}`}>
      <h3 className="small">External examinations</h3>
      {d.data.map((x) => (
        <div key={x.series_id} className="stack">
          <p>
            <strong>
              {x.body_code} {x.exam_name}, {x.sitting} {x.year}
            </strong>{" "}
            <span className="small muted">candidate {x.candidate_number}</span>
          </p>
          {x.result_status === "pending" && <p className="small muted">Results not out yet.</p>}
          {x.result_status === "withheld" && <p className="small">{x.body_code} is holding these results. The school will explain.</p>}
          {x.result_status === "released" && (
            <>
              <ul className="plain small">
                {x.subjects.map((s) => (
                  <li key={s.code}>
                    {s.name}: <strong>{resultText(s, x.result_status)}</strong>
                  </li>
                ))}
              </ul>
              {x.summary && <p className="small">{x.summary}</p>}
            </>
          )}
        </div>
      ))}
    </section>
  );
}
