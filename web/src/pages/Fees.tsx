/**
 * Fees (ADR-033). The bursary: invoices, termly billing runs (prepared by one person, approved by
 * another), payments and receipts, refunds and fee rules. Families: what is owed for each child
 * and paying online on the gateway's own page. Nothing here ever blocks a child's education.
 */
import { AccountTab, DepositsTab, FamilyPayOptions, ReconciliationTab } from "./PaymentChannels";
import { useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { api } from "../api";
import { useAcademicSession } from "../academic";
import { useLoad, useSession } from "../session";
import { Button, Empty, ErrorNote, Field, Loading, PageHead, Status, useAction } from "../components/ui";
import { date } from "../format";
import { NeedInstitution } from "../App";
import type { Items } from "../types";

export const naira = (minor: number) =>
  `₦${(minor / 100).toLocaleString("en-NG", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

/** "12,500" or "12500.50" (naira) as kobo; null when it is not an amount. */
export function toMinor(text: string): number | null {
  const t = text.replace(/[₦,\s]/g, "");
  if (!/^\d+(\.\d{1,2})?$/.test(t)) return null;
  return Math.round(Number(t) * 100);
}

interface Line {
  charge_code: string;
  description: string;
  gross_minor: number;
  discount_minor: number;
  funding: { source: string; amount: number }[];
  liability_minor: number;
}

interface Invoice {
  id: string;
  number: string;
  learner_id: string;
  learner_name: string;
  institution_name: string;
  period_name: string;
  gross_minor: number;
  discount_minor: number;
  funded_minor: number;
  liability_minor: number;
  paid_minor: number;
  credited_minor: number;
  balance_minor: number;
  issued_on: string;
  due_on: string;
  status: "open" | "paid" | "void";
  overdue: boolean;
  lines: Line[];
  payments: { receipt_number: string; amount_minor: number; at: string }[];
  credit_notes: { number: string; amount_minor: number; reason: string }[];
  credit_requests?: { id: string; amount_minor: number; reason: string; requested_at: string }[];
  instalments: { due_on: string; amount_minor: number }[] | null;
}

interface Payment {
  id: string;
  channel: string;
  gateway_ref: string;
  reference: string | null;
  amount_minor: number;
  payer_name: string | null;
  status: string;
  received_at: string;
  receipt_number: string | null;
  unallocated_minor: number;
  possible_duplicate: boolean;
}

interface Statement {
  learner_id: string;
  invoiced_minor: number;
  paid_minor: number;
  balance_minor: number;
  invoices: Invoice[];
  payments: Payment[];
}

interface Run {
  id: string;
  period_id: string;
  status: "preview" | "approved" | "issued" | "cancelled";
  due_on: string;
  totals: { learners: number; gross: number; discount: number; funded: number; liability: number; issued?: number };
  exceptions: { name: string; why: string }[];
  preview: { learner_id: string; name: string; year_code: string; gross: number; discount: number; funded: number; liability: number }[];
}

interface Rule {
  id: string;
  charge_code: string;
  charge: string;
  name: string;
  amount_minor: number;
  period: string;
  priority: number;
  levels: string[] | null;
  status: string;
  version: number;
  effective_from: string;
  set_here: boolean;
}

interface Summary {
  invoices: number;
  billed_minor: number;
  funded_minor: number;
  paid_minor: number;
  outstanding_minor: number;
  overdue_invoices: number;
  collection_rate: number | null;
  unallocated_minor: number;
}

// --------------------------------------------------------------------------- families

function PayButton({ invoice }: { invoice: Invoice }) {
  const pay = useAction(() =>
    api<{ authorization_url: string }>(`/v1/invoices/${invoice.id}/pay`, { json: {} }).then((r) => {
      window.location.assign(r.authorization_url); // the gateway's own page: no card details here
    }),
  );
  return (
    <>
      <Button busy={pay.busy} onClick={() => void pay.run()}>
        Pay {naira(invoice.balance_minor)}
      </Button>
      <ErrorNote error={pay.error} />
    </>
  );
}

export function FamilyFeesPage() {
  const [params] = useSearchParams();
  const d = useLoad(() => api<Items<Statement>>("/v1/me/fees"), []);
  if (d.loading && !d.data) return <Loading />;
  if (d.error) return <ErrorNote error={d.error} />;
  return (
    <div className="page">
      <PageHead title="School fees" />
      {params.get("paid") && (
        <p className="note-info" role="status">
          Thank you. Your receipt appears below once the bank confirms the payment.
        </p>
      )}
      {!d.data!.items.length && <Empty title="No children linked to your account" />}
      <div className="panels">
        {d.data!.items.map((st) => (
          <section key={st.learner_id} className="panel stack">
            <h2>{st.invoices[0]?.learner_name ?? "Your child"}</h2>
            {!st.invoices.length && <p className="small muted">No fees have been billed.</p>}
            {st.invoices.map((i) => (
              <div key={i.id} className="stack">
                <div className="row wrap">
                  <strong>
                    {i.period_name}, {i.institution_name}
                  </strong>
                  <Status value={i.status} />
                </div>
                <table className="table num">
                  <tbody>
                    {i.lines.map((l) => (
                      <tr key={l.charge_code}>
                        <td>{l.description}</td>
                        <td className="num">{naira(l.liability_minor)}</td>
                      </tr>
                    ))}
                    <tr>
                      <th>Paid</th>
                      <td className="num">{naira(i.paid_minor + i.credited_minor)}</td>
                    </tr>
                    <tr>
                      <th>Still to pay (by {date(i.due_on)})</th>
                      <td className="num">{naira(i.balance_minor)}</td>
                    </tr>
                  </tbody>
                </table>
                {i.status === "open" && <FamilyPayOptions invoiceId={i.id} balance={i.balance_minor} onCard={() => <PayButton invoice={i} />} />}
              </div>
            ))}
            {st.payments.length > 0 && (
              <>
                <h3 className="small">Receipts</h3>
                <ul className="plain small">
                  {st.payments.map((p) => (
                    <li key={p.id}>
                      {p.receipt_number} · {naira(p.amount_minor)} · {date(p.received_at)}
                    </li>
                  ))}
                </ul>
              </>
            )}
          </section>
        ))}
      </div>
      <p className="small muted">Unpaid fees never stop a child attending, being marked or receiving a report card.</p>
    </div>
  );
}

/** Development only: stands in for the gateway's hosted page. */
export function DevPayPage() {
  const { ref = "" } = useParams();
  const nav = useNavigate();
  const done = useAction(() => api(`/v1/payments/dev/${ref}/complete`, { method: "POST" }), () => nav(`/fees?paid=${ref}`));
  return (
    <div className="page">
      <PageHead eyebrow="Test payment" title="Development payment page" />
      <p>This stands in for the payment gateway outside production. No money moves.</p>
      <p className="mono">{ref}</p>
      <div className="row">
        <Button busy={done.busy} onClick={() => void done.run()}>
          Complete test payment
        </Button>
        <Link to="/fees">Cancel</Link>
      </div>
      <ErrorNote error={done.error} />
    </div>
  );
}

// --------------------------------------------------------------------------- the bursary

type Tab = "invoices" | "runs" | "payments" | "deposits" | "reconciliation" | "account" | "rules";

export function FeesPage() {
  const s = useSession();
  const parentOnly = !!s.me && s.me.grants.length > 0 && s.me.grants.every((g) => g.role === "PAR");
  const [tab, setTab] = useState<Tab>("invoices");
  if (parentOnly) return <FamilyFeesPage />;
  if (!s.institution) return <NeedInstitution />;
  const inst = s.institution;
  const tabs: [Tab, string, boolean][] = [
    ["invoices", "Invoices", true],
    ["runs", "Billing runs", s.can("payment:record", "fee_rules:publish")],
    ["payments", "Payments", s.can("payment:record")],
    ["deposits", "Deposits to authorise", s.can("payment:record")],
    ["reconciliation", "Reconciliation", s.can("payment:record")],
    ["account", "Payment account", s.can("payment:record", "fee_rules:publish", "finance:approve")],
    ["rules", "Fee rules", s.can("fee_rules:publish", "payment:record")],
  ];
  return (
    <div className="page">
      <PageHead eyebrow="Fees" title={inst.name} />
      <SummaryStats institutionId={inst.id} />
      <div className="tabs" role="tablist">
        {tabs
          .filter(([, , show]) => show)
          .map(([t, label]) => (
            <button key={t} role="tab" aria-selected={tab === t} onClick={() => setTab(t)}>
              {label}
            </button>
          ))}
      </div>
      {tab === "invoices" && <Invoices institutionId={inst.id} />}
      {tab === "runs" && <Runs institutionId={inst.id} />}
      {tab === "payments" && <Payments institutionId={inst.id} />}
      {tab === "deposits" && <DepositsTab institutionId={inst.id} />}
      {tab === "reconciliation" && <ReconciliationTab institutionId={inst.id} />}
      {tab === "account" && <AccountTab />}
      {tab === "rules" && <Rules />}
    </div>
  );
}

function SummaryStats({ institutionId }: { institutionId: string }) {
  const d = useLoad(() => api<Summary>(`/v1/institutions/${institutionId}/billing-summary`), [institutionId]);
  if (!d.data) return null;
  const x = d.data;
  return (
    <div className="stats" aria-label="Fees at a glance">
      <div className="stat"><b>{naira(x.billed_minor)}</b><span>billed to families</span></div>
      <div className="stat"><b>{naira(x.funded_minor)}</b><span>funded</span></div>
      <div className="stat"><b>{naira(x.paid_minor)}</b><span>collected</span></div>
      <div className="stat"><b>{naira(x.outstanding_minor)}</b><span>outstanding</span></div>
      <div className="stat"><b>{x.collection_rate === null ? "—" : `${Math.round(x.collection_rate * 100)}%`}</b><span>collection rate</span></div>
      <div className="stat"><b>{x.overdue_invoices}</b><span>overdue invoices</span></div>
    </div>
  );
}

function Invoices({ institutionId }: { institutionId: string }) {
  const [outstanding, setOutstanding] = useState(true);
  const [open, setOpen] = useState<string | null>(null);
  const d = useLoad(
    () => api<Items<Invoice>>(`/v1/institutions/${institutionId}/invoices`, { query: { outstanding } }),
    [institutionId, outstanding],
  );
  return (
    <section className="stack">
      <label className="row small">
        <input type="checkbox" checked={outstanding} onChange={(e) => setOutstanding(e.target.checked)} /> Outstanding only
      </label>
      <ErrorNote error={d.error} />
      {d.data && !d.data.items.length && <Empty title="No invoices" />}
      {!!d.data?.items.length && (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Invoice</th>
                <th>Learner</th>
                <th>Term</th>
                <th className="num">Billed</th>
                <th className="num">Balance</th>
                <th>Due</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {d.data.items.map((i) => (
                <tr key={i.id} aria-current={open === i.id}>
                  <td>
                    <button className="link mono" onClick={() => setOpen(open === i.id ? null : i.id)}>
                      {i.number}
                    </button>
                  </td>
                  <td>{i.learner_name}</td>
                  <td>{i.period_name}</td>
                  <td className="num">{naira(i.liability_minor)}</td>
                  <td className="num">{naira(i.balance_minor)}</td>
                  <td>{date(i.due_on)}</td>
                  <td>
                    <Status value={i.overdue ? "overdue" : i.status} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {open && <InvoiceDetail id={open} changed={d.reload} />}
    </section>
  );
}

function InvoiceDetail({ id, changed }: { id: string; changed: () => void }) {
  const s = useSession();
  const d = useLoad(() => api<Invoice>(`/v1/invoices/${id}`), [id]);
  const [amount, setAmount] = useState("");
  const [reason, setReason] = useState("");
  // A write-off waits for a second officer's approval (ADR-062).
  const credit = useAction(
    () => api(`/v1/invoices/${id}/credit-notes`, { json: { amount_minor: toMinor(amount), reason } }),
    () => {
      setAmount("");
      setReason("");
      d.reload();
      changed();
    },
  );
  const [note, setNote] = useState("");
  const decide = useAction(
    (requestId: string, approve: boolean) =>
      api(`/v1/credit-requests/${requestId}/decide`, { json: { approve, note: note.trim() || null } }),
    () => {
      setNote("");
      d.reload();
      changed();
    },
  );
  if (!d.data) return d.error ? <ErrorNote error={d.error} /> : <Loading />;
  const i = d.data;
  return (
    <section className="panel stack" aria-label={`Invoice ${i.number}`}>
      <h2>
        {i.number} · {i.learner_name}
      </h2>
      <table className="table num">
        <thead>
          <tr>
            <th>Charge</th>
            <th className="num">Fee</th>
            <th className="num">Discount</th>
            <th className="num">Funded</th>
            <th className="num">Family pays</th>
          </tr>
        </thead>
        <tbody>
          {i.lines.map((l) => (
            <tr key={l.charge_code}>
              <td>{l.description}</td>
              <td className="num">{naira(l.gross_minor)}</td>
              <td className="num">{naira(l.discount_minor)}</td>
              <td className="num">{naira(l.funding.reduce((a, f) => a + f.amount, 0))}</td>
              <td className="num">{naira(l.liability_minor)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="small">
        Paid {naira(i.paid_minor)} · credited {naira(i.credited_minor)} · balance <strong>{naira(i.balance_minor)}</strong>
      </p>
      {i.payments.length > 0 && (
        <p className="small muted">Receipts: {i.payments.map((p) => `${p.receipt_number} (${naira(p.amount_minor)})`).join(", ")}</p>
      )}
      {i.credit_notes.length > 0 && (
        <p className="small muted">Credit notes: {i.credit_notes.map((c) => `${c.number} (${naira(c.amount_minor)}): ${c.reason}`).join("; ")}</p>
      )}
      {(i.credit_requests ?? []).length > 0 && (
        <div className="stack" role="region" aria-label="Write-offs waiting for approval">
          <h3>Write-offs waiting for approval</h3>
          {(i.credit_requests ?? []).map((r) => (
            <div key={r.id} className="row wrap">
              <span>
                {naira(r.amount_minor)}: {r.reason}
              </span>
              {s.can("finance:approve") ? (
                <>
                  <Button busy={decide.busy} onClick={() => void decide.run(r.id, true)} aria-label={`Approve write-off of ${naira(r.amount_minor)}`}>
                    Approve
                  </Button>
                  <Button kind="danger" busy={decide.busy} disabled={note.trim().length < 5} onClick={() => void decide.run(r.id, false)} aria-label={`Reject write-off of ${naira(r.amount_minor)}`}>
                    Reject
                  </Button>
                </>
              ) : (
                <span className="small muted">waiting for the head</span>
              )}
            </div>
          ))}
          {s.can("finance:approve") && (
            <Field label="Note (needed to reject)">{(fid) => <input id={fid} value={note} onChange={(e) => setNote(e.target.value)} maxLength={300} />}</Field>
          )}
          <ErrorNote error={decide.error} />
        </div>
      )}
      {i.instalments && <p className="small muted">Plan: {i.instalments.map((x) => `${naira(x.amount_minor)} by ${date(x.due_on)}`).join(", ")}</p>}
      {s.can("payment:record") && i.status === "open" && (
        <form
          className="row wrap"
          onSubmit={(e) => {
            e.preventDefault();
            void credit.run();
          }}
        >
          <Field label="Credit note (₦)">{(fid) => <input id={fid} inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} />}</Field>
          <Field label="Reason">{(fid) => <input id={fid} value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
          <Button kind="secondary" busy={credit.busy} disabled={toMinor(amount) === null || reason.trim().length < 5}>
            Ask to reduce invoice
          </Button>
        </form>
      )}
      <ErrorNote error={credit.error} />
    </section>
  );
}

function Runs({ institutionId }: { institutionId: string }) {
  const s = useSession();
  const acad = useAcademicSession();
  const terms = acad.session?.parts ?? [];
  const [periodPick, setPeriod] = useState("");
  const [due, setDue] = useState("");
  const period = periodPick || (terms.find((t) => t.status === "current") ?? terms[0])?.id || "";
  const list = useLoad(() => api<Items<Run>>(`/v1/institutions/${institutionId}/billing-runs`), [institutionId]);
  const prepare = useAction(
    () => api<Run>(`/v1/institutions/${institutionId}/billing-runs`, { json: { period_id: period, due_on: due } }),
    list.reload,
  );
  const act = useAction((id: string, action: "approve" | "issue" | "cancel") => api<Run>(`/v1/billing-runs/${id}/${action}`, { method: "POST" }), list.reload);
  const termName = (id: string) => terms.find((t) => t.id === id)?.name ?? "Term";
  return (
    <section className="stack">
      {s.can("payment:record") && (
        <form
          className="filters"
          onSubmit={(e) => {
            e.preventDefault();
            void prepare.run();
          }}
        >
          <Field label="Term">
            {(id) => (
              <select id={id} value={period} onChange={(e) => setPeriod(e.target.value)}>
                {terms.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.name}, {acad.session?.name}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Field label="Pay by">{(id) => <input id={id} type="date" value={due} onChange={(e) => setDue(e.target.value)} />}</Field>
          <Button busy={prepare.busy} disabled={!period || !due}>
            Prepare billing run
          </Button>
        </form>
      )}
      <ErrorNote error={prepare.error ?? act.error} />
      {list.data && !list.data.items.length && <Empty title="No billing runs yet">Prepare one for the term: you see every invoice before anything is issued.</Empty>}
      {list.data?.items.map((r) => (
        <article key={r.id} className="panel stack">
          <div className="row wrap">
            <strong>{termName(r.period_id)}</strong>
            <Status value={r.status} />
            <span className="small muted">due {date(r.due_on)}</span>
          </div>
          <p className="small">
            {r.totals.learners} learners · fees {naira(r.totals.gross)} · discounts {naira(r.totals.discount)} · funded {naira(r.totals.funded)} ·
            families pay <strong>{naira(r.totals.liability)}</strong>
            {r.totals.issued !== undefined && ` · ${r.totals.issued} invoices issued`}
          </p>
          {r.exceptions.length > 0 && (
            <details>
              <summary className="small">{r.exceptions.length} not billed</summary>
              <ul className="plain small">
                {r.exceptions.map((x, n) => (
                  <li key={n}>
                    {x.name}: {x.why}
                  </li>
                ))}
              </ul>
            </details>
          )}
          {r.status === "preview" && r.preview.length > 0 && (
            <details>
              <summary className="small">Preview the invoices</summary>
              <table className="table num">
                <tbody>
                  {r.preview.map((p) => (
                    <tr key={p.learner_id}>
                      <td>{p.name}</td>
                      <td>{p.year_code}</td>
                      <td className="num">{naira(p.liability)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </details>
          )}
          <div className="row">
            {r.status === "preview" && s.can("fee_rules:publish", "payment:record") && (
              <Button busy={act.busy} onClick={() => void act.run(r.id, "approve")}>
                Approve
              </Button>
            )}
            {r.status === "approved" && s.can("payment:record") && (
              <Button busy={act.busy} onClick={() => void act.run(r.id, "issue")}>
                Issue invoices
              </Button>
            )}
            {(r.status === "preview" || r.status === "approved") && s.can("payment:record") && (
              <Button kind="quiet" busy={act.busy} onClick={() => void act.run(r.id, "cancel")}>
                Cancel
              </Button>
            )}
          </div>
        </article>
      ))}
    </section>
  );
}

const CHANNELS = [
  ["bank_transfer", "Bank transfer"],
  ["cash", "Cash"],
  ["pos", "POS"],
  ["cheque", "Cheque"],
] as const;

function Payments({ institutionId }: { institutionId: string }) {
  const s = useSession();
  const [channel, setChannel] = useState("bank_transfer");
  const [amount, setAmount] = useState("");
  const [ref, setRef] = useState("");
  const [invoice, setInvoice] = useState("");
  const [payer, setPayer] = useState("");
  const list = useLoad(() => api<Items<Payment>>(`/v1/institutions/${institutionId}/payments`), [institutionId]);
  const refunds = useLoad(() => api<Items<{ id: string; payment_id: string; amount_minor: number; reason: string }>>("/v1/refunds"), []);
  const [last, setLast] = useState<Payment | null>(null);
  const record = useAction(
    () =>
      api<Payment>(`/v1/institutions/${institutionId}/payments`, {
        json: { channel, amount_minor: toMinor(amount), gateway_ref: ref || null, reference: invoice || null, payer_name: payer || null },
      }),
    (p) => {
      setLast(p);
      setAmount("");
      setRef("");
      setInvoice("");
      list.reload();
    },
  );
  const decide = useAction((id: string, approve: boolean) => api(`/v1/refunds/${id}/decide`, { json: { approve } }), () => {
    refunds.reload();
    list.reload();
  });
  return (
    <section className="stack">
      <form
        className="panel stack"
        aria-label="Record a payment"
        onSubmit={(e) => {
          e.preventDefault();
          void record.run();
        }}
      >
        <h2>Record a payment</h2>
        <div className="filters">
          <Field label="How">
            {(id) => (
              <select id={id} value={channel} onChange={(e) => setChannel(e.target.value)}>
                {CHANNELS.map(([v, l]) => (
                  <option key={v} value={v}>
                    {l}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Field label="Amount (₦)">{(id) => <input id={id} inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} />}</Field>
          <Field label={channel === "cash" ? "Reference (optional)" : "Bank or teller reference"}>
            {(id) => <input id={id} value={ref} onChange={(e) => setRef(e.target.value)} />}
          </Field>
          <Field label="Invoice number" hint="The money goes to this invoice first.">
            {(id) => <input id={id} className="mono" value={invoice} onChange={(e) => setInvoice(e.target.value)} />}
          </Field>
          <Field label="Paid by">{(id) => <input id={id} value={payer} onChange={(e) => setPayer(e.target.value)} />}</Field>
        </div>
        <div>
          <Button busy={record.busy} disabled={toMinor(amount) === null || (channel !== "cash" && !ref.trim())}>
            Record and receipt
          </Button>
        </div>
        <ErrorNote error={record.error} />
        {last && (
          <p className="note-info" role="status">
            Receipt {last.receipt_number} for {naira(last.amount_minor)}
            {last.unallocated_minor > 0 && `; ${naira(last.unallocated_minor)} is not yet allocated to an invoice`}.
            {last.possible_duplicate && " This looks like a payment already recorded in the last ten minutes: check it."}
          </p>
        )}
      </form>
      {!!refunds.data?.items.length && (
        <section className="panel stack" aria-label="Refunds waiting">
          <h2>Refunds waiting for approval</h2>
          {refunds.data.items.map((r) => (
            <div key={r.id} className="row wrap">
              <span>
                {naira(r.amount_minor)}: {r.reason}
              </span>
              {s.can("fee_rules:publish") && (
                <>
                  <Button busy={decide.busy} onClick={() => void decide.run(r.id, true)}>
                    Approve
                  </Button>
                  <Button kind="quiet" busy={decide.busy} onClick={() => void decide.run(r.id, false)}>
                    Reject
                  </Button>
                </>
              )}
            </div>
          ))}
          <ErrorNote error={decide.error} />
        </section>
      )}
      {list.data && (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Receipt</th>
                <th>How</th>
                <th>Reference</th>
                <th className="num">Amount</th>
                <th className="num">Unallocated</th>
                <th>Received</th>
              </tr>
            </thead>
            <tbody>
              {list.data.items.map((p) => (
                <tr key={p.id}>
                  <td className="mono">
                    {p.receipt_number ?? <Status value={p.status} />}
                    {p.possible_duplicate && <span className="badge">check: duplicate?</span>}
                  </td>
                  <td>{p.channel.replace("_", " ")}</td>
                  <td className="mono">{p.reference ?? p.gateway_ref}</td>
                  <td className="num">{naira(p.amount_minor)}</td>
                  <td className="num">{p.unallocated_minor ? naira(p.unallocated_minor) : "—"}</td>
                  <td>{date(p.received_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function Rules() {
  const s = useSession();
  const charges = useLoad(() => api<Items<{ code: string; name: string }>>("/v1/fees/charges"), []);
  const list = useLoad(() => api<Items<Rule>>("/v1/fees/rules"), []);
  const [charge, setCharge] = useState("TUITION");
  const [name, setName] = useState("");
  const [amount, setAmount] = useState("");
  const [from, setFrom] = useState("");
  const [period, setPeriod] = useState("term");
  const create = useAction(
    () => api<Rule>("/v1/fees/rules", { json: { charge_code: charge, name, amount_minor: toMinor(amount), effective_from: from, period } }),
    () => {
      setName("");
      setAmount("");
      list.reload();
    },
  );
  const publish = useAction((id: string) => api(`/v1/fees/rules/${id}/publish`, { method: "POST" }), list.reload);
  const editable = s.can("fee_rules:publish");
  return (
    <section className="stack">
      {editable && (
        <form
          className="panel stack"
          aria-label="New fee"
          onSubmit={(e) => {
            e.preventDefault();
            void create.run();
          }}
        >
          <h2>New fee at this level</h2>
          <div className="filters">
            <Field label="Charge">
              {(id) => (
                <select id={id} value={charge} onChange={(e) => setCharge(e.target.value)}>
                  {charges.data?.items.filter((c) => c.code !== "SDAF").map((c) => (
                    <option key={c.code} value={c.code}>
                      {c.name}
                    </option>
                  ))}
                </select>
              )}
            </Field>
            <Field label="Name">{(id) => <input id={id} value={name} onChange={(e) => setName(e.target.value)} />}</Field>
            <Field label="Amount (₦)">{(id) => <input id={id} inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} />}</Field>
            <Field label="Charged">
              {(id) => (
                <select id={id} value={period} onChange={(e) => setPeriod(e.target.value)}>
                  <option value="term">Every term</option>
                  <option value="session">Once a session</option>
                </select>
              )}
            </Field>
            <Field label="From">{(id) => <input id={id} type="date" value={from} onChange={(e) => setFrom(e.target.value)} />}</Field>
          </div>
          <div>
            <Button busy={create.busy} disabled={toMinor(amount) === null || name.trim().length < 3 || !from}>
              Save draft
            </Button>
          </div>
          <ErrorNote error={create.error ?? publish.error} />
        </form>
      )}
      {list.data && (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Fee</th>
                <th>Applies to</th>
                <th className="num">Amount</th>
                <th>Charged</th>
                <th>From</th>
                <th>Set by</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {list.data.items.map((r) => (
                <tr key={r.id}>
                  <td>
                    {r.name} <span className="small muted">({r.charge}, v{r.version})</span>
                  </td>
                  <td>{r.levels?.join(", ") ?? "everyone"}</td>
                  <td className="num">{naira(r.amount_minor)}</td>
                  <td>{r.period === "term" ? "each term" : "once a session"}</td>
                  <td>{date(r.effective_from)}</td>
                  <td>{r.set_here ? "this level" : "above"}</td>
                  <td>
                    {r.status === "draft" && r.set_here && editable ? (
                      <Button kind="secondary" busy={publish.busy} onClick={() => void publish.run(r.id)}>
                        Publish
                      </Button>
                    ) : (
                      <Status value={r.status} />
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
