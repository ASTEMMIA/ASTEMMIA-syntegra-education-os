import { useState } from "react";
import { Link, useSearchParams } from "react-router";
import { api } from "../api";
import { useLoad, useSession } from "../session";
import { Chip, Empty, ErrorNote, Field, Loading, PageHead, Status } from "../components/ui";
import { CLASSIFICATIONS, DOC_TYPES, type SearchPage as Page } from "../types";
import { date, words } from "../format";
import { rangeLabel } from "../records";

const PER_PAGE = 20;

/** Search the repository. Results only ever include what the signed-in person may read here. */
export function SearchPage() {
  const s = useSession();
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "";
  const docType = params.get("type") ?? "";
  const status = params.get("status") ?? "";
  const level = params.get("level") ?? "";
  const from = params.get("from") ?? "";
  const to = params.get("to") ?? "";
  const offset = Number(params.get("at") ?? "0") || 0;
  const [text, setText] = useState(q);
  const inst = s.institution;

  const res = useLoad(
    () =>
      api<Page>("/v1/documents", {
        query: { q, doc_type: docType, status, classification: level, date_from: from, date_to: to, institution_id: inst?.id, limit: PER_PAGE, offset },
      }),
    [q, docType, status, level, from, to, offset, inst?.id],
  );

  const set = (k: string, v: string) => {
    const next = new URLSearchParams(params);
    if (v) next.set(k, v);
    else next.delete(k);
    if (k !== "at") next.delete("at");
    setParams(next, { replace: true });
  };

  return (
    <div className="page">
      <PageHead eyebrow={inst ? inst.name : "All institutions in scope"} title="Find a record" />
      <form
        className="search"
        role="search"
        onSubmit={(e) => {
          e.preventDefault();
          set("q", text.trim());
        }}
      >
        <label className="sr" htmlFor="q">
          Search words
        </label>
        <input
          id="q"
          type="search"
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="A pupil's name, a document number, words in the scan…"
        />
        <button className="btn btn-primary" type="submit">
          Search
        </button>
      </form>
      <div className="filters">
        <Field label="Type">
          {(id) => (
            <select id={id} value={docType} onChange={(e) => set("type", e.target.value)}>
              <option value="">Any type</option>
              {DOC_TYPES.map((t) => (
                <option key={t} value={t}>
                  {words(t)}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label="Status">
          {(id) => (
            <select id={id} value={status} onChange={(e) => set("status", e.target.value)}>
              <option value="">Any status</option>
              <option value="captured">Captured (waiting to be indexed)</option>
              <option value="indexed">Indexed (waiting to be verified)</option>
              <option value="verified">Verified</option>
            </select>
          )}
        </Field>
        <Field label="Classification">
          {(id) => (
            <select id={id} value={level} onChange={(e) => set("level", e.target.value)}>
              <option value="">Any you may read</option>
              {CLASSIFICATIONS.map((c) => (
                <option key={c} value={c}>
                  {words(c)}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label="Dated from">{(id) => <input id={id} type="date" value={from} onChange={(e) => set("from", e.target.value)} />}</Field>
        <Field label="Dated to">{(id) => <input id={id} type="date" value={to} onChange={(e) => set("to", e.target.value)} />}</Field>
      </div>
      <p className="muted small">
        You see only the records your role may open here. Restricted and safeguarding records ask why you need them before
        they open, and every opening is logged.
      </p>
      {res.loading && <Loading what="Searching" />}
      <ErrorNote error={res.error} />
      {res.data && res.data.items.length === 0 && (
        <Empty title={q ? `Nothing found for “${q}”` : "No records yet"}>
          {q ? "Try fewer words, or a document number such as DOC-NG-AB-2026-000012." : "Scanned and uploaded records appear here once captured."}
        </Empty>
      )}
      {res.data && res.data.items.length > 0 && (
        <>
          <p className="muted small" role="status">
            {rangeLabel(res.data.offset, res.data.items.length, res.data.total)} records{q ? ", best matches first" : ""}
          </p>
          <ol className="results">
            {res.data.items.map((d) => (
              <li key={d.id} className="result">
                <Link to={`/documents/${d.id}`} className="strong">
                  {d.title}
                </Link>{" "}
                <Chip level={d.classification} /> <Status value={d.status} />
                <div className="mono muted small">
                  {d.document_number} · {words(d.doc_type)} · {date(d.document_date)}
                </div>
                {d.snippet.length > 0 && (
                  <p className="snippet">
                    {d.snippet.map((seg, i) => (seg.hit ? <mark key={i}>{seg.text}</mark> : <span key={i}>{seg.text}</span>))}
                  </p>
                )}
              </li>
            ))}
          </ol>
          <nav className="row wrap" aria-label="Pages of results">
            <button className="btn btn-quiet" disabled={offset === 0} onClick={() => set("at", String(Math.max(0, offset - PER_PAGE)))}>
              Previous
            </button>
            <button className="btn btn-quiet" disabled={offset + PER_PAGE >= res.data.total} onClick={() => set("at", String(offset + PER_PAGE))}>
              Next
            </button>
          </nav>
        </>
      )}
    </div>
  );
}
