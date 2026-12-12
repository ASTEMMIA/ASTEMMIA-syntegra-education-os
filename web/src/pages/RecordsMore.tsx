/**
 * Records, complete (ADR-053): whole-box scans split at separator sheets, printable sheets, the
 * OCR queue, prints and share links, digitisation billing, integrity incidents, and paper going
 * to the Abia State Archives.
 */
import { useState } from "react";
import { Link, useParams } from "react-router";
import { api, download, saveBlob } from "../api";
import { useLoad, useNames, useSession } from "../session";
import { Button, DemoBadge, Dl, Empty, ErrorNote, Field, Loading, PageHead, Status, useAction } from "../components/ui";
import { NeedInstitution } from "../App";
import {
  DOC_TYPES,
  type Contract,
  type DisclosureEntry,
  type DocType,
  type DueFile,
  type Incident,
  type Items,
  type OcrRun,
  type PaperFile,
  type Scan,
  type ScanPart,
  type Share,
  type Statement,
  type ArchiveTransfer,
} from "../types";
import { date, dateTime, words } from "../format";
import { naira, pageSpan, splitProblems, toKobo } from "../records";

async function saveFrom(path: string, query?: Record<string, string | number>) {
  const f = await download(path, query);
  saveBlob(f.blob, f.name);
}

// --------------------------------------------------------------------------- sheets

/** Separator sheets for a batch: one per document type, optionally for one paper file. */
export function SeparatorSheets({ batchId, institutionId }: { batchId: string; institutionId: string }) {
  const s = useSession();
  const [types, setTypes] = useState<string[]>([]);
  const [fileId, setFileId] = useState("");
  const [copies, setCopies] = useState("1");
  const files = useLoad(
    () => (s.can("file:manage", "records:admin") ? api<Items<PaperFile>>(`/v1/institutions/${institutionId}/files`, { query: { status: "open" } }) : Promise.resolve({ items: [] })),
    [institutionId],
  );
  const print = useAction(async () => {
    const q = new URLSearchParams();
    types.forEach((t) => q.append("doc_type", t));
    if (fileId) q.set("file_id", fileId);
    q.set("copies", copies || "1");
    const f = await download(`/v1/batches/${batchId}/separator-sheets.pdf?${q.toString()}`);
    saveBlob(f.blob, f.name);
  });
  return (
    <section className="panel">
      <h2>Separator sheets</h2>
      <p className="muted small">
        Put a sheet in front of each document before scanning. The scan is cut into documents at each sheet, and each document is
        filed to the paper file printed on it.
      </p>
      <div className="form-grid">
        <Field label="Document types" hint="One sheet for each type chosen; none chosen prints a plain separator.">
          {(id) => (
            <select id={id} multiple size={5} value={types} onChange={(e) => setTypes(Array.from(e.target.selectedOptions, (o) => o.value))}>
              {DOC_TYPES.map((t) => (
                <option key={t} value={t}>
                  {words(t)}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label="For paper file" hint="Optional: the documents behind the sheet are filed there.">
          {(id) => (
            <select id={id} value={fileId} onChange={(e) => setFileId(e.target.value)}>
              <option value="">As before (or not filed)</option>
              {files.data?.items.map((f) => (
                <option key={f.id} value={f.id}>
                  {f.file_number} · {f.title}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label="Copies of each">{(id) => <input id={id} type="number" min={1} max={200} value={copies} onChange={(e) => setCopies(e.target.value)} />}</Field>
      </div>
      <ErrorNote error={print.error} />
      <Button kind="secondary" busy={print.busy} onClick={() => void print.run()}>
        Print separator sheets
      </Button>
    </section>
  );
}

export function CoverSheetButton({ fileId }: { fileId: string }) {
  const get = useAction(() => saveFrom(`/v1/files/${fileId}/cover-sheet.pdf`));
  return (
    <>
      <Button kind="secondary" busy={get.busy} onClick={() => void get.run()}>
        Print the file cover
      </Button>
      <ErrorNote error={get.error} />
    </>
  );
}

// --------------------------------------------------------------------------- whole-box scans

type Draft = Pick<ScanPart, "first" | "last" | "title" | "doc_type" | "file_id">;

function ScanReview({ scan, reload }: { scan: Scan; reload: () => void }) {
  const [parts, setParts] = useState<Draft[]>(scan.parts.map(({ first, last, title, doc_type, file_id }) => ({ first, last, title, doc_type, file_id })));
  const problems = splitProblems(scan.pages, parts);
  const set = (i: number, p: Partial<Draft>) => setParts(parts.map((x, j) => (j === i ? { ...x, ...p } : x)));
  const save = useAction(() => api(`/v1/scans/${scan.id}/parts`, { json: { parts } }), reload);
  const file = useAction(async () => {
    await api(`/v1/scans/${scan.id}/parts`, { json: { parts } });
    return api(`/v1/scans/${scan.id}/file`, { method: "POST" });
  }, reload);
  if (scan.status === "filed") {
    return (
      <p>
        <strong>{scan.original_name ?? "Scan"}</strong>: filed as {scan.filed_documents} documents.
      </p>
    );
  }
  return (
    <div className="panel">
      <h3>
        Check the split of {scan.original_name ?? "the scan"} ({scan.pages} pages)
      </h3>
      <p className="muted small">The separator and cover sheets were found and left out. Correct any document before filing.</p>
      <div className="table-wrap">
        <table className="table">
          <caption className="sr">Documents found in the scan</caption>
          <thead>
            <tr>
              <th>From page</th>
              <th>To page</th>
              <th>Title</th>
              <th>Type</th>
              <th>Paper file</th>
            </tr>
          </thead>
          <tbody>
            {parts.map((p, i) => (
              <tr key={i}>
                <td>
                  <input aria-label={`First page of document ${i + 1}`} type="number" min={1} max={scan.pages} value={p.first} onChange={(e) => set(i, { first: Number(e.target.value) })} />
                </td>
                <td>
                  <input aria-label={`Last page of document ${i + 1}`} type="number" min={1} max={scan.pages} value={p.last} onChange={(e) => set(i, { last: Number(e.target.value) })} />
                </td>
                <td>
                  <input aria-label={`Title of document ${i + 1}`} value={p.title} maxLength={255} onChange={(e) => set(i, { title: e.target.value })} />
                  {scan.parts[i]?.note && <div className="muted small">{scan.parts[i].note}</div>}
                </td>
                <td>
                  <select aria-label={`Type of document ${i + 1}`} value={p.doc_type ?? ""} onChange={(e) => set(i, { doc_type: (e.target.value || null) as DocType | null })}>
                    <option value="">Not set</option>
                    {DOC_TYPES.map((t) => (
                      <option key={t} value={t}>
                        {words(t)}
                      </option>
                    ))}
                  </select>
                </td>
                <td>
                  {p.file_id ? (scan.parts.find((x) => x.file_id === p.file_id)?.file_reference ?? "Filed") : "Not filed"}{" "}
                  {p.file_id && (
                    <button className="link" onClick={() => set(i, { file_id: null })}>
                      Do not file
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {problems.length > 0 && (
        <ul className="note-warn">
          {problems.map((p) => (
            <li key={p}>{p}</li>
          ))}
        </ul>
      )}
      <ErrorNote error={save.error ?? file.error} />
      <div className="row wrap">
        <Button kind="secondary" disabled={problems.length > 0} busy={save.busy} onClick={() => void save.run()}>
          Save the split
        </Button>
        <Button disabled={problems.length > 0} busy={file.busy} onClick={() => void file.run()}>
          File {parts.length} documents
        </Button>
      </div>
      <p className="muted small">{parts.map((p) => `${p.title} (${pageSpan(p)})`).join(" · ")}</p>
    </div>
  );
}

/** The operator sends a whole box as one scan with separator sheets between the documents. */
export function BoxScan({ batchId, onFiled }: { batchId: string; onFiled: () => void }) {
  const scans = useLoad(() => api<Items<Scan>>(`/v1/batches/${batchId}/scans`), [batchId]);
  const send = useAction(async (f: File) => {
    const form = new FormData();
    form.append("file", f, f.name);
    return api<Scan>(`/v1/batches/${batchId}/scans`, { form });
  }, scans.reload);
  return (
    <section className="panel">
      <h2>A whole box in one scan</h2>
      <p className="muted small">Scan the box with a separator sheet before each document (and a file cover before each file), as one PDF or TIFF.</p>
      <Field label="Multi-document scan">
        {(id) => <input id={id} type="file" accept="application/pdf,image/tiff" onChange={(e) => e.target.files?.[0] && void send.run(e.target.files[0])} />}
      </Field>
      {send.busy && <Loading what="Finding the separator sheets" />}
      <ErrorNote error={send.error ?? scans.error} />
      {scans.data?.items.map((sc) => (
        <ScanReview
          key={sc.id + sc.status}
          scan={sc}
          reload={() => {
            scans.reload();
            onFiled();
          }}
        />
      ))}
    </section>
  );
}

// --------------------------------------------------------------------------- OCR, print and share on a document

export function OcrPanel({ docId, onRead }: { docId: string; onRead: () => void }) {
  const runs = useLoad(() => api<Items<OcrRun>>(`/v1/documents/${docId}/ocr`), [docId]);
  const again = useAction(() => api(`/v1/documents/${docId}/ocr`, { method: "POST" }), () => {
    runs.reload();
    onRead();
  });
  const last = runs.data?.items[0];
  return (
    <section className="panel">
      <h2>Text read from the scan</h2>
      <ErrorNote error={runs.error ?? again.error} />
      {last ? (
        <p>
          <Status value={last.status} /> Version {last.version}
          {last.confidence !== null ? `, ${last.confidence}% confidence` : ""}
          {last.status === "failed" && last.last_error ? `: ${last.last_error}` : ""}
          {last.status === "queued" && last.attempts > 0 ? `, tried ${last.attempts} times, next at ${dateTime(last.next_attempt_at)}` : ""}
        </p>
      ) : (
        <p className="muted">The capture station sent its own text, or nothing has been read yet.</p>
      )}
      <Button kind="secondary" busy={again.busy} onClick={() => void again.run()}>
        Read the scan again
      </Button>
    </section>
  );
}

export function PrintButton({ docId, purpose }: { docId: string; purpose?: string }) {
  const print = useAction(async () => {
    const f = await download(`/v1/documents/${docId}/print`, purpose ? { purpose } : undefined);
    window.open(URL.createObjectURL(f.blob), "_blank", "noopener");
  });
  return (
    <>
      <Button kind="secondary" busy={print.busy} onClick={() => void print.run()}>
        Print
      </Button>
      <ErrorNote error={print.error} />
    </>
  );
}

export function SharePanel({ docId }: { docId: string }) {
  const list = useLoad(() => api<Items<Share> & { disclosures: DisclosureEntry[] }>(`/v1/documents/${docId}/shares`), [docId]);
  const name = useNames(list.data?.disclosures.map((d) => d.user_id) ?? []);
  const [recipient, setRecipient] = useState("");
  const [reason, setReason] = useState("");
  const [days, setDays] = useState("7");
  const [made, setMade] = useState<string | null>(null);
  const create = useAction(
    () => api<{ url: string }>(`/v1/documents/${docId}/shares`, { json: { recipient: recipient.trim(), reason: reason.trim(), days: Number(days) } }),
    (r) => {
      setMade(r.url);
      setRecipient("");
      setReason("");
      list.reload();
    },
  );
  const revoke = useAction((id: string) => api(`/v1/shares/${id}/revoke`, { method: "POST" }), list.reload);
  return (
    <section className="panel">
      <h2>Share with an outside party</h2>
      <p className="muted small">A link for one body (an examination body, a court) that expires. Each opening is logged as a disclosure.</p>
      <form
        className="form-grid"
        onSubmit={(e) => {
          e.preventDefault();
          void create.run();
        }}
      >
        <Field label="Shared with">{(id) => <input id={id} value={recipient} onChange={(e) => setRecipient(e.target.value)} maxLength={200} required />}</Field>
        <Field label="Reason">{(id) => <input id={id} value={reason} onChange={(e) => setReason(e.target.value)} maxLength={255} required />}</Field>
        <Field label="Days the link lasts" hint="1 to 30">
          {(id) => <input id={id} type="number" min={1} max={30} value={days} onChange={(e) => setDays(e.target.value)} />}
        </Field>
        <div>
          <Button busy={create.busy}>Make the link</Button>
        </div>
      </form>
      <ErrorNote error={create.error ?? revoke.error ?? list.error} />
      {made && (
        <p className="note-info" role="status">
          Send this link (it is shown only now): <code className="break">{made}</code>
        </p>
      )}
      {list.data && list.data.items.length > 0 && (
        <div className="table-wrap">
          <table className="table">
            <caption>Links</caption>
            <thead>
              <tr>
                <th>With</th>
                <th>Reason</th>
                <th>Until</th>
                <th>Opened</th>
                <th>Status</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {list.data.items.map((x) => (
                <tr key={x.id}>
                  <td>{x.recipient}</td>
                  <td>{x.reason}</td>
                  <td className="nowrap">{dateTime(x.expires_at)}</td>
                  <td>{x.opened}</td>
                  <td>
                    <Status value={x.status} />
                  </td>
                  <td>
                    {x.status === "active" && (
                      <Button kind="danger" busy={revoke.busy} onClick={() => void revoke.run(x.id)}>
                        Revoke
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {list.data && list.data.disclosures.length > 0 && (
        <>
          <h3>Disclosure log</h3>
          <ul className="plain">
            {list.data.disclosures.map((d, i) => (
              <li key={i}>
                {dateTime(d.at)}: {d.action} — {d.recipient}
                {d.user_id ? ` (by ${name(d.user_id)})` : ""}
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}

// --------------------------------------------------------------------------- billing

export function StatementPanel({ batchId }: { batchId: string }) {
  const s = useSession();
  const list = useLoad(() => api<Items<Statement>>("/v1/billing-statements", { query: { batch_id: batchId } }), [batchId]);
  const [note, setNote] = useState("");
  const decide = useAction(
    (id: string, approve: boolean) => api(`/v1/billing-statements/${id}/decision`, { json: { approve, note: note.trim() || null } }),
    list.reload,
  );
  const st = list.data?.items[0];
  if (!st) return null;
  return (
    <section className="panel">
      <h2>
        Billing statement {st.statement_number} <DemoBadge demo={st.demo} />
      </h2>
      <Dl
        rows={[
          ["Contract", `${st.contract_reference}, ${st.contractor_name}`],
          ["Pages", `${st.pages} at ${naira(st.rate_per_page)}`],
          ["Documents", `${st.documents} at ${naira(st.rate_per_document)}`],
          ["Amount", <strong key="a">{naira(st.amount)}</strong>],
          ["Status", <Status key="s" value={st.status} />],
          ["Note", st.decision_note ?? "—"],
        ]}
      />
      {st.status === "draft" && s.can("records:admin") && (
        <>
          <Field label="Note on the statement" hint="Needed to reject it.">
            {(id) => <input id={id} value={note} onChange={(e) => setNote(e.target.value)} maxLength={255} />}
          </Field>
          <ErrorNote error={decide.error} />
          <div className="row wrap">
            <Button busy={decide.busy} onClick={() => void decide.run(st.id, true)}>
              Approve the statement
            </Button>
            <Button kind="danger" busy={decide.busy} onClick={() => void decide.run(st.id, false)}>
              Reject it
            </Button>
          </div>
        </>
      )}
    </section>
  );
}

export function BillingPage() {
  const s = useSession();
  const contracts = useLoad(() => api<Items<Contract>>("/v1/digitisation-contracts"), []);
  const statements = useLoad(() => api<Items<Statement>>("/v1/billing-statements"), []);
  const [ref, setRef] = useState("");
  const [firm, setFirm] = useState("");
  const [perPage, setPerPage] = useState("");
  const [perDoc, setPerDoc] = useState("");
  const [starts, setStarts] = useState("");
  const add = useAction(
    () =>
      api("/v1/digitisation-contracts", {
        json: { contract_reference: ref.trim(), contractor_name: firm.trim(), rate_per_page: toKobo(perPage), rate_per_document: toKobo(perDoc), starts_on: starts },
      }),
    contracts.reload,
  );
  return (
    <div className="page">
      <PageHead eyebrow="Digitisation" title="Scanning contracts and billing" />
      <ErrorNote error={contracts.error ?? statements.error} />
      {contracts.data?.items.length === 0 && <Empty title="No scanning contracts yet">Contracts with scanning firms set the rates each batch is billed at.</Empty>}
      {contracts.data && contracts.data.items.length > 0 && (
        <div className="table-wrap">
          <table className="table">
            <caption>Contracts</caption>
            <thead>
              <tr>
                <th>Contract</th>
                <th>Firm</th>
                <th>Per page</th>
                <th>Per document</th>
                <th>Approved</th>
                <th>Awaiting approval</th>
              </tr>
            </thead>
            <tbody>
              {contracts.data.items.map((c) => (
                <tr key={c.id}>
                  <td className="mono">
                    {c.contract_reference} <DemoBadge demo={c.demo} />
                  </td>
                  <td>{c.contractor_name}</td>
                  <td>{naira(c.rate_per_page)}</td>
                  <td>{naira(c.rate_per_document)}</td>
                  <td>{naira(c.approved_amount)}</td>
                  <td>{naira(c.draft_amount)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {statements.data && statements.data.items.length > 0 && (
        <div className="table-wrap">
          <table className="table">
            <caption>Statements</caption>
            <thead>
              <tr>
                <th>Statement</th>
                <th>Batch</th>
                <th>Pages</th>
                <th>Documents</th>
                <th>Amount</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {statements.data.items.map((st) => (
                <tr key={st.id}>
                  <td className="mono">{st.statement_number}</td>
                  <td>
                    <Link to={`/batches/${st.batch_id}`}>{st.batch_number}</Link>
                  </td>
                  <td>{st.pages}</td>
                  <td>{st.documents}</td>
                  <td>{naira(st.amount)}</td>
                  <td>
                    <Status value={st.status} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {s.can("records:admin") && (
        <section className="panel">
          <h2>Register a contract</h2>
          <form
            className="form-grid"
            onSubmit={(e) => {
              e.preventDefault();
              void add.run();
            }}
          >
            <Field label="Contract reference">{(id) => <input id={id} value={ref} onChange={(e) => setRef(e.target.value)} required />}</Field>
            <Field label="Scanning firm">{(id) => <input id={id} value={firm} onChange={(e) => setFirm(e.target.value)} required />}</Field>
            <Field label="Rate per page (₦)">{(id) => <input id={id} inputMode="decimal" value={perPage} onChange={(e) => setPerPage(e.target.value)} required />}</Field>
            <Field label="Rate per document (₦)">{(id) => <input id={id} inputMode="decimal" value={perDoc} onChange={(e) => setPerDoc(e.target.value)} required />}</Field>
            <Field label="Starts on">{(id) => <input id={id} type="date" value={starts} onChange={(e) => setStarts(e.target.value)} required />}</Field>
            <div>
              <Button busy={add.busy} disabled={toKobo(perPage) === null || toKobo(perDoc) === null}>
                Register the contract
              </Button>
            </div>
          </form>
          <ErrorNote error={add.error} />
        </section>
      )}
    </div>
  );
}

// --------------------------------------------------------------------------- OCR queue and integrity

export function OcrQueuePage() {
  const [status, setStatus] = useState("");
  const runs = useLoad(() => api<Items<OcrRun>>("/v1/ocr-runs", { query: { status } }), [status]);
  const retry = useAction((id: string) => api(`/v1/ocr-runs/${id}/retry`, { method: "POST" }), runs.reload);
  const incidents = useLoad(() => api<Items<Incident> & { sweep: { checked: number; passes: number; last_run_at: string | null } | null }>("/v1/integrity-incidents"), []);
  const [fix, setFix] = useState("");
  const resolve = useAction((id: string) => api(`/v1/integrity-incidents/${id}/resolve`, { json: { note: fix.trim() } }), incidents.reload);
  return (
    <div className="page">
      <PageHead eyebrow="Digitisation" title="Reading the scans" />
      <Field label="Show">
        {(id) => (
          <select id={id} value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">Everything</option>
            <option value="queued">Waiting</option>
            <option value="running">Being read</option>
            <option value="failed">Failed</option>
            <option value="done">Done</option>
          </select>
        )}
      </Field>
      <ErrorNote error={runs.error ?? retry.error} />
      {runs.data?.items.length === 0 && <Empty title="Nothing here">Scans that arrive without text from the capture station are read here.</Empty>}
      {runs.data && runs.data.items.length > 0 && (
        <div className="table-wrap">
          <table className="table">
            <caption className="sr">OCR runs</caption>
            <thead>
              <tr>
                <th>Document</th>
                <th>Status</th>
                <th>Tries</th>
                <th>Confidence</th>
                <th>Problem</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {runs.data.items.map((r) => (
                <tr key={r.id}>
                  <td className="mono">
                    <Link to={`/documents/${r.document_id}`}>{r.document_number}</Link> v{r.version}
                  </td>
                  <td>
                    <Status value={r.status} />
                  </td>
                  <td>{r.attempts}</td>
                  <td>{r.confidence !== null ? `${r.confidence}%` : "—"}</td>
                  <td>{r.last_error ?? "—"}</td>
                  <td>
                    {r.status === "failed" && (
                      <Button kind="secondary" busy={retry.busy} onClick={() => void retry.run(r.id)}>
                        Try again
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <section className="panel">
        <h2>Stored files checked</h2>
        <ErrorNote error={incidents.error ?? resolve.error} />
        {incidents.data?.sweep && (
          <p className="muted small">
            {incidents.data.sweep.checked} checks, {incidents.data.sweep.passes} full sweeps, last {dateTime(incidents.data.sweep.last_run_at)}.
          </p>
        )}
        {incidents.data?.items.length === 0 && <p>Every stored file matches its checksum.</p>}
        {incidents.data?.items.map((i) => (
          <div key={i.id} className="row wrap">
            <span className="mono">{i.document_number}</span> {i.kind === "missing" ? "is missing" : "no longer matches its checksum"} ({dateTime(i.detected_at)}){" "}
            <Status value={i.status} />
            {i.status === "open" && (
              <>
                <input aria-label={`How ${i.document_number} was put right`} value={fix} onChange={(e) => setFix(e.target.value)} placeholder="Restored from the replica" />
                <Button kind="secondary" busy={resolve.busy} disabled={fix.trim().length < 3} onClick={() => void resolve.run(i.id)}>
                  Resolve
                </Button>
              </>
            )}
          </div>
        ))}
      </section>
    </div>
  );
}

// --------------------------------------------------------------------------- State Archives

export function ArchivesPage() {
  const s = useSession();
  const inst = s.institution;
  const isArchives = s.can("archives:receive");
  const due = useLoad(
    () => (inst && s.can("records:admin") ? api<Items<DueFile>>(`/v1/institutions/${inst.id}/archive-transfers/due`) : Promise.resolve({ items: [] })),
    [inst?.id],
  );
  const list = useLoad(() => api<Items<ArchiveTransfer>>("/v1/archive-transfers", { query: { institution_id: inst?.id } }), [inst?.id]);
  const [boxes, setBoxes] = useState<Record<string, string>>({});
  const chosen = Object.entries(boxes).filter(([, b]) => b.trim());
  const prepare = useAction(
    () => api<ArchiveTransfer>(`/v1/institutions/${inst?.id}/archive-transfers`, { json: { files: chosen.map(([file_id, box]) => ({ file_id, box: box.trim() })) } }),
    () => {
      setBoxes({});
      due.reload();
      list.reload();
    },
  );
  if (!inst && !isArchives) return <NeedInstitution />;
  return (
    <div className="page">
      <PageHead eyebrow={inst?.name ?? "All institutions"} title="Paper to the State Archives" />
      <p className="muted small">
        Once a paper file is digitised, its original goes to the Abia State Archives, which keep it under their own authority. Schools
        destroy nothing.
      </p>
      {s.can("records:admin") && inst && (
        <section className="panel">
          <h2>Digitised files due to go</h2>
          <ErrorNote error={due.error ?? prepare.error} />
          {due.data?.items.length === 0 && <p>No digitised files are waiting.</p>}
          {due.data && due.data.items.length > 0 && (
            <>
              <div className="table-wrap">
                <table className="table">
                  <caption className="sr">Files due for transfer</caption>
                  <thead>
                    <tr>
                      <th>File</th>
                      <th>Digitised</th>
                      <th>Box</th>
                    </tr>
                  </thead>
                  <tbody>
                    {due.data.items.map((d) => (
                      <tr key={d.file.id}>
                        <td>
                          <span className="mono">{d.file.reference}</span> {d.file.title}
                          {d.held && <div className="muted small">Under a legal hold: stays until released.</div>}
                          {d.out && <div className="muted small">Booked out: must be back first.</div>}
                        </td>
                        <td>
                          {d.documents} documents, {d.pages} pages
                        </td>
                        <td>
                          <input
                            aria-label={`Box for ${d.file.reference}`}
                            disabled={d.held || d.out}
                            maxLength={20}
                            value={boxes[d.file.id] ?? ""}
                            onChange={(e) => setBoxes({ ...boxes, [d.file.id]: e.target.value })}
                            placeholder="e.g. BOX 1"
                          />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <Button disabled={chosen.length === 0} busy={prepare.busy} onClick={() => void prepare.run()}>
                Prepare a consignment of {chosen.length} files
              </Button>
            </>
          )}
        </section>
      )}
      <section className="panel">
        <h2>Consignments</h2>
        <ErrorNote error={list.error} />
        {list.data?.items.length === 0 && <p>None yet.</p>}
        <ul className="plain">
          {list.data?.items.map((t) => (
            <li key={t.id}>
              <Link to={`/archives/${t.id}`} className="mono">
                {t.consignment_number}
              </Link>{" "}
              {t.institution_name}: {t.files} files in {t.boxes} boxes <Status value={t.status} />
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}

export function TransferPage() {
  const { id = "" } = useParams();
  const s = useSession();
  const t = useLoad(() => api<ArchiveTransfer>(`/v1/archive-transfers/${id}`), [id]);
  const name = useNames([t.data?.prepared_by, t.data?.approved_by, t.data?.received_by]);
  const [ref, setRef] = useState("");
  const [on, setOn] = useState(new Date().toISOString().slice(0, 10));
  const [note, setNote] = useState("");
  const step = useAction((st: string, json: unknown) => api(`/v1/archive-transfers/${id}/${st}`, { json }), t.reload);
  const csv = useAction(() => saveFrom(`/v1/archive-transfers/${id}/list.csv`));
  const pdf = useAction(() => saveFrom(`/v1/archive-transfers/${id}/list.pdf`));
  if (t.loading && !t.data) return <Loading />;
  if (!t.data) return <ErrorNote error={t.error} />;
  const c = t.data;
  return (
    <div className="page">
      <PageHead eyebrow={c.institution_name} title={`Consignment ${c.consignment_number}`} />
      <section className="panel">
        <Dl
          rows={[
            ["Status", <Status key="s" value={c.status} />],
            ["Files", `${c.files} in ${c.boxes} boxes: ${c.documents} documents, ${c.pages} pages digitised`],
            ["Prepared by", name(c.prepared_by)],
            ["Approved by", c.approved_by ? `${name(c.approved_by)}, ${dateTime(c.approved_at)}` : "—"],
            ["Handed over", c.handed_over_on ? `${date(c.handed_over_on)}, reference ${c.transfer_reference}` : "—"],
            ["Received by the State Archives", c.received_by ? `${name(c.received_by)}, ${dateTime(c.received_at)}` : "—"],
          ]}
        />
        <div className="row wrap">
          <Button kind="secondary" busy={csv.busy} onClick={() => void csv.run()}>
            Download the list (CSV)
          </Button>
          <Button kind="secondary" busy={pdf.busy} onClick={() => void pdf.run()}>
            Print the list (PDF)
          </Button>
        </div>
        <ErrorNote error={step.error ?? csv.error ?? pdf.error} />
        {c.status === "draft" && s.can("records:admin") && (
          <div className="row wrap">
            <Button busy={step.busy} onClick={() => void step.run("approve", {})}>
              Approve the consignment
            </Button>
            <Button kind="danger" busy={step.busy} onClick={() => void step.run("cancel", {})}>
              Cancel it
            </Button>
          </div>
        )}
        {c.status === "approved" && s.can("records:admin") && (
          <div className="form-grid">
            <Field label="ArchiveTransfer reference">{(fid) => <input id={fid} value={ref} onChange={(e) => setRef(e.target.value)} />}</Field>
            <Field label="Handed over on">{(fid) => <input id={fid} type="date" value={on} onChange={(e) => setOn(e.target.value)} />}</Field>
            <div>
              <Button busy={step.busy} disabled={ref.trim().length < 3} onClick={() => void step.run("hand-over", { reference: ref.trim(), on })}>
                Record the hand-over
              </Button>
            </div>
          </div>
        )}
        {c.status === "handed_over" && s.can("archives:receive") && (
          <div className="form-grid">
            <Field label="Receipt note">{(fid) => <input id={fid} value={note} onChange={(e) => setNote(e.target.value)} />}</Field>
            <div>
              <Button busy={step.busy} onClick={() => void step.run("receive", { note: note.trim() || null })}>
                Receive the consignment
              </Button>
            </div>
          </div>
        )}
      </section>
      <div className="table-wrap">
        <table className="table">
          <caption>Files in the consignment</caption>
          <thead>
            <tr>
              <th>Box</th>
              <th>File</th>
              <th>Documents</th>
              <th>Pages</th>
              <th>Batches</th>
            </tr>
          </thead>
          <tbody>
            {c.items.map((i) => (
              <tr key={i.file_id}>
                <td>{i.box}</td>
                <td>
                  <Link to={`/files/${i.file_id}`} className="mono">
                    {i.reference}
                  </Link>{" "}
                  {i.title}
                </td>
                <td>{i.documents}</td>
                <td>{i.pages}</td>
                <td className="mono small">{i.batches.join(", ")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
