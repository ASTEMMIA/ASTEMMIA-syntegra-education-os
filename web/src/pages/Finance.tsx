/**
 * School finances (ADR-061): the bursar records spending and reconciles each month with the bank;
 * the head (never the recorder) approves or rejects spending. The summary at the top is the same
 * one the head's dashboard shows.
 */
import { useState } from "react";
import { api } from "../api";
import { naira } from "../records";
import { date, dateTime } from "../format";
import { useLoad, useSession } from "../session";
import { Button, Empty, ErrorNote, Field, Loading, PageHead, useAction } from "../components/ui";
import { NeedInstitution } from "../App";
import { toMinor } from "./Fees";
import type { Items } from "../types";

export interface FinanceSummary {
  billed_minor: number;
  collected_minor: number;
  outstanding_minor: number;
  collection_rate: number | null;
  invoices_open: number;
  overdue_invoices: number;
  overdue_minor: number;
  spent_month_minor: number;
  spent_year_minor: number;
  spent_by_category: Record<string, number>;
  pending_expenses: number;
  pending_minor: number;
  last_reconciled: string | null;
  last_status: string | null;
  last_difference_minor: number;
  unreconciled_months: string[];
}

interface Expense {
  id: string;
  number: string;
  spent_on: string;
  category: string;
  category_name: string;
  payee: string;
  description: string;
  amount_minor: number;
  method: string;
  reference: string | null;
  status: "pending" | "approved" | "rejected";
  recorded_by: string | null;
  recorded_by_name: string | null;
  decided_by_name: string | null;
  decided_at: string | null;
  decision_note: string | null;
}

interface Reconciliation {
  id: string;
  month: string;
  statement_minor: number;
  book_minor: number;
  difference_minor: number;
  income_minor: number;
  spent_minor: number;
  status: "reconciled" | "difference";
  note: string | null;
  reconciled_by_name: string | null;
  reconciled_at: string;
}

const METHODS: Record<string, string> = { bank_transfer: "Bank transfer", cash: "Cash", cheque: "Cheque", pos: "POS" };

export function monthName(m: string): string {
  const [y = 0, mo = 1] = m.split("-").map(Number);
  return new Date(y, mo - 1, 1).toLocaleDateString("en-GB", { month: "long", year: "numeric" });
}

function lastMonth(): string {
  const d = new Date();
  d.setDate(1);
  d.setMonth(d.getMonth() - 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

/** Whole naira for a tile, e.g. ₦286,000. */
export function nairaWhole(kobo: number): string {
  const sign = kobo < 0 ? "-" : "";
  return `${sign}₦${Math.round(Math.abs(kobo) / 100).toLocaleString("en-NG")}`;
}

export function pct(r: number | null): string {
  return r === null ? "—" : `${Math.round(r * 1000) / 10}%`;
}

/** The finance tiles: on this page and on the head's dashboard. */
export function FinanceTiles({ s, names }: { s: FinanceSummary; names: Record<string, string> }) {
  const cats = Object.entries(s.spent_by_category).sort((a, b) => b[1] - a[1]);
  return (
    <>
      <section className="tiles" aria-label="School finances">
        <div className="tile">
          <span className="tile-label">Fees collected</span>
          <span className="tile-value">{nairaWhole(s.collected_minor)}</span>
          <span className="tile-note">
            {pct(s.collection_rate)} of {naira(s.billed_minor)} billed
          </span>
        </div>
        <div className="tile">
          <span className="tile-label">Fees outstanding</span>
          <span className="tile-value">{nairaWhole(s.outstanding_minor)}</span>
          <span className="tile-note">
            {s.invoices_open} open invoices · {s.overdue_invoices} overdue ({naira(s.overdue_minor)})
          </span>
        </div>
        <div className="tile">
          <span className="tile-label">Spending this month</span>
          <span className="tile-value">{nairaWhole(s.spent_month_minor)}</span>
          <span className="tile-note">{naira(s.spent_year_minor)} this year, approved</span>
        </div>
        <div className="tile">
          <span className="tile-label">Spending to approve</span>
          <span className="tile-value">{s.pending_expenses}</span>
          <span className="tile-note">{s.pending_expenses ? naira(s.pending_minor) : "Nothing waiting"}</span>
        </div>
        <div className="tile">
          <span className="tile-label">Bank reconciliation</span>
          <span className="tile-value">{s.unreconciled_months.length ? `${s.unreconciled_months.length} to do` : "Up to date"}</span>
          <span className="tile-note">
            {s.last_reconciled
              ? `Last: ${monthName(s.last_reconciled)}, ${s.last_status === "reconciled" ? "agrees with the bank" : `differs by ${naira(Math.abs(s.last_difference_minor))}`}`
              : "No month reconciled yet"}
          </span>
        </div>
      </section>
      {cats.length > 0 && (
        <p className="small muted">
          Spending this year: {cats.map(([k, v]) => `${names[k] ?? k} ${naira(v)}`).join(" · ")}
        </p>
      )}
    </>
  );
}

export function useCategories() {
  const c = useLoad(() => api<Items<{ code: string; name: string }>>("/v1/finance/categories"), []);
  return Object.fromEntries((c.data?.items ?? []).map((x) => [x.code, x.name]));
}

export function FinancePage() {
  const s = useSession();
  const inst = s.institution;
  const names = useCategories();
  const [version, setVersion] = useState(0);
  const sum = useLoad(() => (inst ? api<FinanceSummary>(`/v1/institutions/${inst.id}/finance-summary`) : Promise.resolve(null)), [inst?.id, version]);
  const list = useLoad(() => (inst ? api<Items<Expense>>(`/v1/institutions/${inst.id}/expenses`) : Promise.resolve({ items: [] as Expense[] })), [inst?.id, version]);
  if (!inst) return <NeedInstitution />;
  const bump = () => setVersion((v) => v + 1);
  const pending = (list.data?.items ?? []).filter((e) => e.status === "pending");
  const decided = (list.data?.items ?? []).filter((e) => e.status !== "pending");
  return (
    <div className="page">
      <PageHead eyebrow={inst.name} title="School finances" />
      <ErrorNote error={sum.error ?? list.error} />
      {sum.loading && !sum.data && <Loading />}
      {sum.data && <FinanceTiles s={sum.data} names={names} />}
      {pending.length > 0 && <Pending items={pending} onDone={bump} />}
      {s.can("expense:record") && <RecordSpending institutionId={inst.id} names={names} onDone={bump} />}
      {s.can("finance:reconcile", "expense:record", "expense:approve") && <Reconcile institutionId={inst.id} todo={sum.data?.unreconciled_months ?? []} version={version} onDone={bump} />}
      <section className="panel stack" aria-label="Spending">
        <h2>Spending</h2>
        {list.data && !decided.length && <Empty title="No spending decided yet">Spending appears here once approved or rejected.</Empty>}
        {decided.length > 0 && (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Number</th>
                  <th>Date</th>
                  <th>Category</th>
                  <th>Payee and purpose</th>
                  <th>Paid by</th>
                  <th className="num">Amount</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {decided.map((e) => (
                  <tr key={e.id}>
                    <td>{e.number}</td>
                    <td>{date(e.spent_on)}</td>
                    <td>{e.category_name}</td>
                    <td>
                      {e.payee}
                      <div className="small muted">{e.description}</div>
                    </td>
                    <td>
                      {METHODS[e.method] ?? e.method}
                      {e.reference && <div className="small muted">{e.reference}</div>}
                    </td>
                    <td className="num">{naira(e.amount_minor)}</td>
                    <td>
                      {e.status === "approved" ? "Approved" : "Rejected"}
                      <div className="small muted">
                        {e.decided_by_name ?? ""} {e.decided_at ? dateTime(e.decided_at) : ""}
                        {e.decision_note && <> · {e.decision_note}</>}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}

function Pending({ items, onDone }: { items: Expense[]; onDone: () => void }) {
  const s = useSession();
  const [notes, setNotes] = useState<Record<string, string>>({});
  const decide = useAction((id: string, approve: boolean) => api(`/v1/expenses/${id}/decision`, { json: { approve, note: notes[id] || null } }), onDone);
  const mayDecide = s.can("expense:approve");
  return (
    <section className="panel stack" aria-label="Spending to approve">
      <h2>Spending to approve</h2>
      <p className="small muted">Recorded by the bursar. Another officer approves it before it reaches the books; nobody approves spending they recorded.</p>
      <ErrorNote error={decide.error} />
      <ul className="list">
        {items.map((e) => {
          const own = e.recorded_by !== null && e.recorded_by === s.me?.user_id;
          return (
            <li key={e.id} className="panel">
              <strong>
                {e.number} · {naira(e.amount_minor)} to {e.payee}
              </strong>
              <div className="small">
                {e.category_name} · {date(e.spent_on)} · {METHODS[e.method] ?? e.method}
                {e.reference && <> · {e.reference}</>}
              </div>
              <div className="small muted">
                {e.description.replace(/\.?$/, ".")} Recorded by {e.recorded_by_name ?? "—"}.
              </div>
              {mayDecide && !own && (
                <div className="filters">
                  <Field label={`Note on ${e.number}`} hint="Needed to reject">
                    {(id) => <input id={id} value={notes[e.id] ?? ""} maxLength={300} onChange={(ev) => setNotes({ ...notes, [e.id]: ev.target.value })} />}
                  </Field>
                  <div className="row">
                    <Button busy={decide.busy} onClick={() => decide.run(e.id, true)}>
                      Approve {e.number}
                    </Button>
                    <Button kind="danger" busy={decide.busy} disabled={(notes[e.id] ?? "").trim().length < 5} onClick={() => decide.run(e.id, false)}>
                      Reject {e.number}
                    </Button>
                  </div>
                </div>
              )}
              {own && <div className="small muted">Waiting for another officer.</div>}
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function RecordSpending({ institutionId, names, onDone }: { institutionId: string; names: Record<string, string>; onDone: () => void }) {
  const today = new Date().toISOString().slice(0, 10);
  const [f, setF] = useState({ spent_on: today, category: "", payee: "", description: "", amount: "", method: "bank_transfer", reference: "" });
  const [done, setDone] = useState<Expense | null>(null);
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const record = useAction(
    () =>
      api<Expense>(`/v1/institutions/${institutionId}/expenses`, {
        json: {
          spent_on: f.spent_on,
          category: f.category,
          payee: f.payee,
          description: f.description,
          amount_minor: toMinor(f.amount),
          method: f.method,
          reference: f.reference || null,
        },
      }),
    (e) => {
      setDone(e);
      setF({ ...f, payee: "", description: "", amount: "", reference: "" });
      onDone();
    },
  );
  const needsRef = f.method === "bank_transfer" || f.method === "cheque";
  const ok = f.category && f.payee.trim().length >= 2 && f.description.trim().length >= 5 && toMinor(f.amount) !== null && (!needsRef || f.reference.trim());
  return (
    <section className="panel stack" aria-label="Record spending">
      <h2>Record spending</h2>
      <div className="filters">
        <Field label="Date spent">{(id) => <input id={id} type="date" value={f.spent_on} max={today} onChange={set("spent_on")} />}</Field>
        <Field label="Category">
          {(id) => (
            <select id={id} value={f.category} onChange={set("category")}>
              <option value="">Choose…</option>
              {Object.entries(names).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label="Payee">{(id) => <input id={id} value={f.payee} maxLength={120} onChange={set("payee")} />}</Field>
        <Field label="Amount (₦)">{(id) => <input id={id} inputMode="decimal" value={f.amount} onChange={set("amount")} />}</Field>
        <Field label="Paid by">
          {(id) => (
            <select id={id} value={f.method} onChange={set("method")}>
              {Object.entries(METHODS).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label="Transfer or cheque reference" hint={needsRef ? "Required" : "Optional"}>
          {(id) => <input id={id} value={f.reference} maxLength={60} onChange={set("reference")} />}
        </Field>
      </div>
      <Field label="What it was for">{(id) => <input id={id} value={f.description} maxLength={500} onChange={set("description")} />}</Field>
      <ErrorNote error={record.error} />
      {done && (
        <p className="note-info" role="status">
          {done.number} recorded: {naira(done.amount_minor)} to {done.payee}. It waits for the head's approval.
        </p>
      )}
      <div>
        <Button busy={record.busy} disabled={!ok} onClick={() => record.run()}>
          Record spending
        </Button>
      </div>
    </section>
  );
}

function Reconcile({ institutionId, todo, version, onDone }: { institutionId: string; todo: string[]; version: number; onDone: () => void }) {
  const s = useSession();
  const [month, setMonth] = useState(todo[todo.length - 1] ?? lastMonth());
  const [statement, setStatement] = useState("");
  const [note, setNote] = useState("");
  const book = useLoad(() => api<{ income_minor: number; spent_minor: number; book_minor: number }>(`/v1/institutions/${institutionId}/books`, { query: { month } }), [institutionId, month, version]);
  const hist = useLoad(() => api<Items<Reconciliation>>(`/v1/institutions/${institutionId}/reconciliations`), [institutionId, version]);
  const go = useAction(
    () => api(`/v1/institutions/${institutionId}/reconciliations`, { json: { month, statement_minor: toMinor(statement), note: note || null } }),
    () => {
      setStatement("");
      setNote("");
      onDone();
    },
  );
  const st = toMinor(statement);
  const diff = st !== null && book.data ? st - book.data.book_minor : null;
  return (
    <section className="panel stack" aria-label="Bank reconciliation">
      <h2>Bank reconciliation</h2>
      {todo.length > 0 ? (
        <p className="small">Months still to reconcile: {todo.map(monthName).join(", ")}.</p>
      ) : (
        <p className="small muted">Every finished month is reconciled.</p>
      )}
      {s.can("finance:reconcile") && (
        <>
          <div className="filters">
            <Field label="Month">{(id) => <input id={id} type="month" value={month} max={lastMonth()} onChange={(e) => setMonth(e.target.value)} />}</Field>
            <Field label="Bank statement closing balance (₦)">{(id) => <input id={id} inputMode="decimal" value={statement} onChange={(e) => setStatement(e.target.value)} />}</Field>
          </div>
          {book.data && (
            <p className="small">
              Books for {monthName(month)}: {naira(book.data.income_minor)} in, {naira(book.data.spent_minor)} out, closing balance{" "}
              <strong>{naira(book.data.book_minor)}</strong>.
              {diff !== null && (diff === 0 ? " The statement agrees." : ` The statement differs by ${naira(Math.abs(diff))}: explain why below.`)}
            </p>
          )}
          {diff !== null && diff !== 0 && (
            <Field label="Explanation of the difference">{(id) => <input id={id} value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} />}</Field>
          )}
          <ErrorNote error={go.error ?? book.error} />
          <div>
            <Button busy={go.busy} disabled={st === null || (diff !== 0 && note.trim().length < 10)} onClick={() => go.run()}>
              Reconcile {monthName(month)}
            </Button>
          </div>
        </>
      )}
      {(hist.data?.items.length ?? 0) > 0 && (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Month</th>
                <th className="num">In</th>
                <th className="num">Out</th>
                <th className="num">Books</th>
                <th className="num">Statement</th>
                <th>Result</th>
                <th>By</th>
              </tr>
            </thead>
            <tbody>
              {hist.data!.items.map((r) => (
                <tr key={r.id}>
                  <td>{monthName(r.month)}</td>
                  <td className="num">{naira(r.income_minor)}</td>
                  <td className="num">{naira(r.spent_minor)}</td>
                  <td className="num">{naira(r.book_minor)}</td>
                  <td className="num">{naira(r.statement_minor)}</td>
                  <td>
                    {r.status === "reconciled" ? "Agrees" : `Differs by ${naira(Math.abs(r.difference_minor))}`}
                    {r.note && <div className="small muted">{r.note}</div>}
                  </td>
                  <td>
                    {r.reconciled_by_name ?? "—"}
                    <div className="small muted">{dateTime(r.reconciled_at)}</div>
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
