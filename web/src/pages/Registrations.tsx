/**
 * The regulator's side of private school registration (ADR-014, ADR-054): the review queue,
 * one application with its documents and history, moving it on (a rejection needs a reason),
 * asking for more information (the clock stops until the answer), and the register of providers.
 * The API shows only applications within the officer's own scope.
 */
import { useState, type ReactNode } from "react";
import { Link, useParams } from "react-router";
import { api, download, saveBlob } from "../api";
import { Button, Dl, Empty, ErrorNote, Field, Loading, PageHead, Status, useAction } from "../components/ui";
import { DOC_KINDS, dueText, historyLabel, size, type Application, type ProviderInfo } from "../providers";
import { useLoad } from "../session";

const STEP: Record<string, string> = {
  under_review: "Start the review",
  site_inspection: "Send for site inspection",
  approved: "Approve and register the school",
  rejected: "Reject",
};

const FILTERS = [
  ["", "All"],
  ["submitted", "New"],
  ["under_review", "Under review"],
  ["site_inspection", "Site inspection"],
  ["approved", "Approved"],
  ["rejected", "Rejected"],
] as const;

export function RegistrationsPage() {
  const [status, setStatus] = useState("");
  const [unverified, setUnverified] = useState(false);
  const q = useLoad(
    () => api<{ items: Application[] }>("/v1/private-school-applications", { query: { status, include_unverified: unverified || undefined } }),
    [status, unverified],
  );
  return (
    <div className="page">
      <PageHead eyebrow="Private school registration" title="Applications to review">
        <Link className="btn btn-secondary" to="/registrations/providers">
          Register of providers
        </Link>
      </PageHead>
      <div className="row wrap">
        <label className="row small">
          Show
          <select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status">
            {FILTERS.map(([v, l]) => (
              <option key={v} value={v}>
                {l}
              </option>
            ))}
          </select>
        </label>
        <label className="row small">
          <input type="checkbox" checked={unverified} onChange={(e) => setUnverified(e.target.checked)} /> Include applications whose email is not confirmed
        </label>
      </div>
      {q.loading && !q.data && <Loading />}
      {q.error && <ErrorNote error={q.error} />}
      {q.data && q.data.items.length === 0 && <Empty title="Nothing to review">New applications appear here once the proprietor confirms their email.</Empty>}
      {q.data && q.data.items.length > 0 && (
        <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th>Reference</th>
              <th>School</th>
              <th>LGA</th>
              <th>Proprietor</th>
              <th>Status</th>
              <th>Due</th>
            </tr>
          </thead>
          <tbody>
            {q.data.items.map((a) => (
              <tr key={a.reference}>
                <td className="mono">
                  <Link to={`/registrations/${a.reference}`}>{a.reference}</Link>
                </td>
                <td>{a.school.name}</td>
                <td>{a.school.lga}</td>
                <td>
                  {a.proprietor.name}
                  {a.provider_id && <span className="small muted"> · provider account</span>}
                </td>
                <td>
                  <Status value={a.information_request ? "requested" : a.status} />
                </td>
                <td className="small">{a.information_request ? "Waiting for the proprietor" : dueText(a) ?? ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
        </div>
      )}
    </div>
  );
}

export function RegistrationPage() {
  const { ref = "" } = useParams();
  const a = useLoad(() => api<Application>(`/v1/private-school-applications/${encodeURIComponent(ref)}`), [ref]);
  if (a.loading && !a.data) return <Loading />;
  if (a.error || !a.data) return <ErrorNote error={a.error} />;
  const app = a.data;
  return (
    <div className="page">
      <PageHead eyebrow={app.reference} title={app.school.name}>
        <Status value={app.information_request ? "requested" : app.status} />
      </PageHead>
      <div className="two">
        <section className="panel stack" aria-label="School">
          <h2>School</h2>
          <Dl
            rows={[
              ["Type", app.school.type],
              ["Levels", app.school.levels.join(", ")],
              ["LGA", app.school.lga],
              ["Address", app.school.full_address],
            ]}
          />
        </section>
        <section className="panel stack" aria-label="Proprietor">
          <h2>Proprietor</h2>
          <Dl
            rows={[
              ["Name", app.proprietor.name],
              ["Email", `${app.proprietor.email}${app.email_verified ? " (confirmed)" : " (not confirmed)"}`],
              ["Phone", app.proprietor.phone],
              ["CAC number", app.proprietor.cac_number ?? "—"],
              ...(app.provider_id
                ? ([["Provider", <Link to={`/registrations/providers/${app.provider_id}`}>Provider's other schools</Link>]] as [string, ReactNode][])
                : []),
            ]}
          />
        </section>
      </div>
      {app.information_request && (
        <p className="note-info" role="status">
          Waiting for the proprietor's answer to: “{app.information_request.message}” The clock is stopped until they answer.
        </p>
      )}
      {!app.information_request && dueText(app) && <p className="small">This step: {dueText(app)}</p>}
      {app.fee && (
        <p className={app.fee.paid ? "note-info" : "note-error"} role="status">
          Registration fee: {app.fee.paid ? "paid" : "not paid yet; approval waits for it"}.
        </p>
      )}
      <Decide app={app} done={a.reload} />
      <RegulatorDocuments app={app} />
      <section className="panel stack" aria-label="History">
        <h2>History</h2>
        <ol className="timeline">
          {app.history.map((h, i) => (
            <li key={i}>
              <strong>{historyLabel(h)}</strong> <span className="small muted">{new Date(h.at.endsWith("Z") ? h.at : h.at + "Z").toLocaleString()}</span>
              {h.note && <div className="small">{h.note}</div>}
            </li>
          ))}
        </ol>
      </section>
    </div>
  );
}

function Decide({ app, done }: { app: Application; done: () => void }) {
  const [note, setNote] = useState("");
  const [ask, setAsk] = useState("");
  const move = useAction(async (to: string) => {
    await api(`/v1/private-school-applications/${encodeURIComponent(app.reference)}/transition`, { json: { to, note: note.trim() || null } });
    setNote("");
    done();
  });
  const request = useAction(async () => {
    await api(`/v1/private-school-applications/${encodeURIComponent(app.reference)}/information-request`, { json: { message: ask.trim() } });
    setAsk("");
    done();
  });
  const canAsk = !app.information_request && (app.status === "under_review" || app.status === "site_inspection");
  if (app.allowed_next.length === 0) return null;
  return (
    <section className="panel stack" aria-label="Decision">
      <h2>Next step</h2>
      <Field label="Note" hint="Shown in the history. A rejection needs the reason; the proprietor sees it.">
        {(id) => <textarea id={id} value={note} onChange={(e) => setNote(e.target.value)} maxLength={1000} rows={3} />}
      </Field>
      <div className="row wrap">
        {app.allowed_next.map((to) => (
          <Button
            key={to}
            kind={to === "rejected" ? "danger" : "primary"}
            busy={move.busy}
            disabled={(to === "rejected" && !note.trim()) || (!!app.information_request && to !== "rejected")}
            onClick={() => void move.run(to)}
          >
            {STEP[to] ?? to}
          </Button>
        ))}
      </div>
      <ErrorNote error={move.error} />
      {canAsk && (
        <form
          className="stack"
          onSubmit={(e) => {
            e.preventDefault();
            void request.run();
          }}
        >
          <Field label="Ask the proprietor for more information" hint="The clock stops until they answer. They are told by email.">
            {(id) => <textarea id={id} value={ask} onChange={(e) => setAsk(e.target.value)} minLength={10} maxLength={1000} rows={3} required />}
          </Field>
          <ErrorNote error={request.error} />
          <Button kind="secondary" busy={request.busy} type="submit">
            Ask for information
          </Button>
        </form>
      )}
    </section>
  );
}

function RegulatorDocuments({ app }: { app: Application }) {
  const get = useAction(async (id: string) => {
    const f = await download(`/v1/private-school-applications/${encodeURIComponent(app.reference)}/documents/${encodeURIComponent(id)}`);
    saveBlob(f.blob, f.name);
  });
  return (
    <section className="panel stack" aria-label="Supporting documents">
      <h2>Supporting documents</h2>
      {app.documents.length === 0 ? (
        <Empty title="No documents uploaded" />
      ) : (
        <ul className="list">
          {app.documents.map((d) => (
            <li key={d.id} className="row wrap">
              <strong>{DOC_KINDS.find((k) => k.value === d.kind)?.label ?? d.kind}</strong> <span>{d.filename}</span>{" "}
              <span className="small muted">{size(d.size)}</span> <Status value={d.scan_status === "clean" ? "verified" : d.scan_status} />
              {d.scan_status === "clean" ? (
                <button className="link" onClick={() => void get.run(d.id)}>
                  Download
                </button>
              ) : (
                <span className="small muted">{d.scan_status === "pending" ? "Being checked for malware" : "Malware found; closed"}</span>
              )}
            </li>
          ))}
        </ul>
      )}
      <ErrorNote error={get.error} />
    </section>
  );
}

interface Entry extends ProviderInfo {
  schools: number;
  applications: { reference: string; school_name: string; lga: string; status: string; institution_id: string | null; information_requested: boolean }[];
}

export function ProvidersRegisterPage() {
  const r = useLoad(() => api<{ items: Entry[] }>("/v1/private-providers"), []);
  return (
    <div className="page">
      <PageHead eyebrow="Private school registration" title="Register of providers" />
      {r.loading && !r.data && <Loading />}
      {r.error && <ErrorNote error={r.error} />}
      {r.data && r.data.items.length === 0 && <Empty title="No providers yet">Providers appear here once they apply for a school in your area.</Empty>}
      {r.data && r.data.items.length > 0 && (
        <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th>Provider</th>
              <th>Kind</th>
              <th>CAC number</th>
              <th>Approved schools</th>
              <th>Applications</th>
            </tr>
          </thead>
          <tbody>
            {r.data.items.map((p) => (
              <tr key={p.id}>
                <td>
                  <Link to={`/registrations/providers/${p.id}`}>{p.name}</Link>
                </td>
                <td>{p.kind}</td>
                <td className="mono">{p.cac_number ?? "—"}</td>
                <td>{p.schools}</td>
                <td>{p.applications.length}</td>
              </tr>
            ))}
          </tbody>
        </table>
        </div>
      )}
    </div>
  );
}

export function ProviderEntryPage() {
  const { id = "" } = useParams();
  const r = useLoad(() => api<Entry>(`/v1/private-providers/${encodeURIComponent(id)}`), [id]);
  if (r.loading && !r.data) return <Loading />;
  if (r.error || !r.data) return <ErrorNote error={r.error} />;
  const p = r.data;
  return (
    <div className="page">
      <PageHead eyebrow={p.reference} title={p.name} />
      <Dl
        rows={[
          ["Kind", p.kind],
          ["CAC number", p.cac_number ?? "—"],
          ["Contact", p.contact_name],
          ["Email", p.email],
          ["Phone", p.phone],
          ["Account", p.status],
        ]}
      />
      <section className="panel stack" aria-label="Schools and applications">
        <h2>Schools and applications</h2>
        <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th>Reference</th>
              <th>School</th>
              <th>LGA</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {p.applications.map((a) => (
              <tr key={a.reference}>
                <td className="mono">
                  <Link to={`/registrations/${a.reference}`}>{a.reference}</Link>
                </td>
                <td>{a.school_name}</td>
                <td>{a.lga}</td>
                <td>
                  <Status value={a.information_requested ? "requested" : a.status} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        </div>
      </section>
    </div>
  );
}
