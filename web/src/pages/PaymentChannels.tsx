/**
 * Payment channels, the school's payment account, deposits to authorise and the day's
 * reconciliation (ADR-055).
 *
 * Families see how each invoice can be paid (card, bank transfer, cash or teller deposit) and
 * tell the school about a transfer or deposit; it stays pending until a finance officer who did
 * not record it authorises it. The bursary sets where the money goes: the gateway secret is
 * written here and never shown again. A change that moves money (a new secret, a new bank
 * account, the first set-up) waits for a second officer's approval (ADR-062).
 */
import { useState } from "react";
import { api, download, saveBlob } from "../api";
import { Button, Dl, Empty, ErrorNote, Field, Loading, Status, useAction } from "../components/ui";
import { useLoad, useSession } from "../session";

export interface Option {
  channel: "card" | "bank_transfer" | "cash_deposit";
  reference: string;
  instructions: string;
}

export interface Claim {
  id: string;
  invoice_id: string;
  invoice_number: string;
  channel: string;
  amount_minor: number;
  reference: string;
  paid_on: string;
  payer_name: string | null;
  has_proof: boolean;
  proof_scan: string | null;
  status: "pending" | "authorised" | "rejected";
  reason: string | null;
  receipt_number: string | null;
}

export interface Account {
  gateway: string;
  has_secret: boolean;
  secret_hint: string | null;
  webhook_path: string;
  channels: string[];
  bank_name: string | null;
  account_name: string | null;
  account_number: string | null;
  instructions: string | null;
}

export const CHANNEL_LABEL: Record<string, string> = {
  card: "Card or bank app",
  bank_transfer: "Bank transfer",
  cash_deposit: "Cash or teller deposit",
  paystack: "Card (gateway)",
  cash: "Cash",
  cheque: "Cheque",
  pos: "POS",
};

export const naira = (minor: number) => `₦${(minor / 100).toLocaleString("en-NG", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

/** Naira typed by a person ("12,500" or "12500.50") as kobo, or null if it is not a sum. */
export function kobo(text: string): number | null {
  const t = text.replace(/[,\s₦]/g, "");
  if (!/^\d+(\.\d{1,2})?$/.test(t)) return null;
  const v = Math.round(Number(t) * 100);
  return v > 0 ? v : null;
}

export const SECRET_PATTERN = /^sk_(live|test)_[A-Za-z0-9]{20,100}$/;

// --------------------------------------------------------------------------- families

export function FamilyPayOptions({ invoiceId, balance, onCard }: { invoiceId: string; balance: number; onCard: () => React.ReactNode }) {
  const o = useLoad(() => api<{ items: Option[]; deposits: Claim[] }>(`/v1/invoices/${invoiceId}/payment-options`), [invoiceId]);
  const [telling, setTelling] = useState<Option | null>(null);
  if (o.loading && !o.data) return <Loading what="Payment options" />;
  if (o.error || !o.data) return <ErrorNote error={o.error} />;
  const { items, deposits } = o.data;
  return (
    <div className="stack">
      {balance > 0 && items.length === 0 && <p className="small muted">Ask the school how to pay this invoice.</p>}
      {balance > 0 &&
        items.map((opt) =>
          opt.channel === "card" ? (
            <div key="card">{onCard()}</div>
          ) : (
            <div key={opt.channel} className="panel-soft stack">
              <strong>{CHANNEL_LABEL[opt.channel]}</strong>
              <p className="small">{opt.instructions}</p>
              <Button kind="secondary" onClick={() => setTelling(opt)}>
                I have paid by {CHANNEL_LABEL[opt.channel]!.toLowerCase()}
              </Button>
            </div>
          ),
        )}
      {telling && (
        <TellSchool
          invoiceId={invoiceId}
          option={telling}
          done={() => {
            setTelling(null);
            o.reload();
          }}
        />
      )}
      {deposits.length > 0 && (
        <ul className="plain small" aria-label="Payments you told the school about">
          {deposits.map((d) => (
            <li key={d.id}>
              {CHANNEL_LABEL[d.channel]} · {naira(d.amount_minor)} · {d.reference} ·{" "}
              <Status value={d.status === "authorised" ? "accepted" : d.status === "rejected" ? "rejected" : "pending"} />
              {d.status === "pending" && " waiting for the school to confirm"}
              {d.receipt_number && ` · receipt ${d.receipt_number}`}
              {d.reason && ` · ${d.reason}`}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function TellSchool({ invoiceId, option, done }: { invoiceId: string; option: Option; done: () => void }) {
  const [amount, setAmount] = useState("");
  const [reference, setReference] = useState("");
  const [paidOn, setPaidOn] = useState(new Date().toISOString().slice(0, 10));
  const [proof, setProof] = useState<File | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const act = useAction(async () => {
    const minor = kobo(amount);
    if (minor === null) return setProblem("Give the amount you paid, in naira.");
    if (proof && proof.size > 5 * 1024 * 1024) return setProblem("The proof is larger than 5 MB.");
    setProblem(null);
    const form = new FormData();
    form.set("channel", option.channel);
    form.set("amount_minor", String(minor));
    form.set("reference", reference.trim());
    form.set("paid_on", paidOn);
    if (proof) form.set("proof", proof);
    await api(`/v1/invoices/${invoiceId}/deposits`, { form });
    done();
  });
  return (
    <form
      className="stack panel"
      onSubmit={(e) => {
        e.preventDefault();
        void act.run();
      }}
    >
      <h3>Tell the school about your {CHANNEL_LABEL[option.channel]!.toLowerCase()}</h3>
      <Field label="Amount paid (₦)">{(id) => <input id={id} inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} required />}</Field>
      <Field label={option.channel === "cash_deposit" ? "Teller number" : "Transfer reference"}>
        {(id) => <input id={id} value={reference} onChange={(e) => setReference(e.target.value)} minLength={4} maxLength={64} required />}
      </Field>
      <Field label="Date paid">{(id) => <input id={id} type="date" value={paidOn} onChange={(e) => setPaidOn(e.target.value)} required />}</Field>
      <Field label="Proof (optional)" hint="A photo or PDF of the teller or transfer receipt, up to 5 MB.">
        {(id) => <input id={id} type="file" accept="application/pdf,image/jpeg,image/png" onChange={(e) => setProof(e.target.files?.[0] ?? null)} />}
      </Field>
      {problem && (
        <p className="note-error" role="alert">
          {problem}
        </p>
      )}
      <ErrorNote error={act.error} />
      <Button busy={act.busy} type="submit">
        Send to the school
      </Button>
      <p className="small muted">The payment shows as paid once the school confirms it with the bank.</p>
    </form>
  );
}

// --------------------------------------------------------------------------- the bursary

export function DepositsTab({ institutionId }: { institutionId: string }) {
  const [status, setStatus] = useState<"pending" | "authorised" | "rejected">("pending");
  const d = useLoad(() => api<{ items: Claim[] }>(`/v1/institutions/${institutionId}/deposits`, { query: { status } }), [institutionId, status]);
  return (
    <section className="stack" aria-label="Deposits">
      <label className="row small">
        Show
        <select aria-label="Deposit status" value={status} onChange={(e) => setStatus(e.target.value as typeof status)}>
          <option value="pending">Waiting for authorisation</option>
          <option value="authorised">Authorised</option>
          <option value="rejected">Rejected</option>
        </select>
      </label>
      {d.loading && !d.data && <Loading />}
      {d.error && <ErrorNote error={d.error} />}
      {d.data && d.data.items.length === 0 && <Empty title="Nothing here">Transfers and deposits families tell you about appear here.</Empty>}
      {d.data && d.data.items.length > 0 && (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Invoice</th>
                <th>Channel</th>
                <th className="num">Amount</th>
                <th>Reference</th>
                <th>Paid on</th>
                <th>Proof</th>
                <th>
                  <span className="sr">Decision</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {d.data.items.map((c) => (
                <DepositRow key={c.id} c={c} done={d.reload} />
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="small muted">Check each one against the bank statement. Whoever recorded a deposit cannot authorise it.</p>
    </section>
  );
}

function DepositRow({ c, done }: { c: Claim; done: () => void }) {
  const [reason, setReason] = useState("");
  const decide = useAction(async (approve: boolean) => {
    await api(`/v1/deposits/${c.id}/decide`, { json: { approve, reason: reason.trim() || null } });
    done();
  });
  const proof = useAction(async () => {
    const f = await download(`/v1/deposits/${c.id}/proof`);
    saveBlob(f.blob, `proof-${c.reference}`);
  });
  return (
    <tr>
      <td className="mono">{c.invoice_number}</td>
      <td>{CHANNEL_LABEL[c.channel]}</td>
      <td className="num">{naira(c.amount_minor)}</td>
      <td className="mono">{c.reference}</td>
      <td>{c.paid_on}</td>
      <td>
        {c.has_proof ? (
          c.proof_scan === "clean" ? (
            <button className="link" onClick={() => void proof.run()}>
              Open
            </button>
          ) : (
            <span className="small muted">Being checked</span>
          )
        ) : (
          "—"
        )}
      </td>
      <td>
        {c.status === "pending" ? (
          <div className="stack">
            <input aria-label={`Reason for ${c.reference}`} placeholder="Reason (to reject)" value={reason} onChange={(e) => setReason(e.target.value)} maxLength={300} />
            <div className="row">
              <Button busy={decide.busy} onClick={() => void decide.run(true)} aria-label={`Authorise ${c.reference}`}>
                Authorise
              </Button>
              <Button kind="danger" busy={decide.busy} disabled={!reason.trim()} onClick={() => void decide.run(false)} aria-label={`Reject ${c.reference}`}>
                Reject
              </Button>
            </div>
            <ErrorNote error={decide.error ?? proof.error} />
          </div>
        ) : (
          <span className="small">{c.receipt_number ? `Receipt ${c.receipt_number}` : c.reason}</span>
        )}
      </td>
    </tr>
  );
}

export interface AccountChange {
  id: string;
  status: string;
  channels: string[];
  new_secret_hint: string | null;
  bank_name: string | null;
  account_name: string | null;
  account_number: string | null;
  requested_at: string;
  first_set_up: boolean;
}

export function AccountTab() {
  const a = useLoad(() => api<{ account: Account | null }>("/v1/payment-account"), []);
  const c = useLoad(() => api<{ items: AccountChange[] }>("/v1/payment-account/changes"), []);
  const reload = () => {
    a.reload();
    c.reload();
  };
  if (a.loading && !a.data) return <Loading />;
  if (a.error || !a.data) return <ErrorNote error={a.error} />;
  const waiting = c.data?.items ?? [];
  return (
    <div className="stack">
      {waiting.map((x) => (
        <ChangeToApprove key={x.id} change={x} done={reload} />
      ))}
      <AccountForm account={a.data.account} waiting={waiting.length > 0} done={reload} />
    </div>
  );
}

function ChangeToApprove({ change, done }: { change: AccountChange; done: () => void }) {
  const s = useSession();
  const [note, setNote] = useState("");
  const decide = useAction(async (approve: boolean) => {
    await api(`/v1/payment-account/changes/${change.id}/decide`, { json: { approve, note: note.trim() || null } });
    done();
  });
  const where = [change.bank_name, change.account_name, change.account_number].filter(Boolean).join(" · ");
  return (
    <section className="panel stack" aria-label="Payment account change waiting for approval">
      <h3>{change.first_set_up ? "Payment account set-up" : "Payment account change"}: waiting for approval</h3>
      <Dl
        rows={[
          ["Families may pay by", change.channels.map((x) => CHANNEL_LABEL[x] ?? x).join(", ")],
          ["New Paystack key", change.new_secret_hint ? `ends ${change.new_secret_hint}` : "unchanged"],
          ["Bank account", where || "none"],
          ["Proposed", new Date(change.requested_at).toLocaleString("en-NG")],
        ]}
      />
      {s.can("finance:approve") ? (
        <>
          <p className="small">Check these details with the school's bank before approving. Money will go here once approved.</p>
          <Field label="Note (needed to reject)">{(id) => <input id={id} value={note} onChange={(e) => setNote(e.target.value)} maxLength={300} />}</Field>
          <div className="row">
            <Button busy={decide.busy} onClick={() => void decide.run(true)}>
              Approve change
            </Button>
            <Button kind="danger" busy={decide.busy} disabled={note.trim().length < 5} onClick={() => void decide.run(false)}>
              Reject change
            </Button>
          </div>
          <ErrorNote error={decide.error} />
        </>
      ) : (
        <p className="small">The head (or another approver) approves it before it takes effect.</p>
      )}
    </section>
  );
}

function AccountForm({ account, waiting, done }: { account: Account | null; waiting: boolean; done: () => void }) {
  const [channels, setChannels] = useState<string[]>(account?.channels ?? []);
  const [secret, setSecret] = useState("");
  const [bank, setBank] = useState(account?.bank_name ?? "");
  const [name, setName] = useState(account?.account_name ?? "");
  const [number, setNumber] = useState(account?.account_number ?? "");
  const [instructions, setInstructions] = useState(account?.instructions ?? "");
  const [problem, setProblem] = useState<string | null>(null);
  const save = useAction(async () => {
    if (secret && !SECRET_PATTERN.test(secret.trim())) return setProblem("The secret key looks like sk_live_… or sk_test_…");
    setProblem(null);
    setSent(false);
    const r = await api<{ account?: Account; change?: AccountChange }>("/v1/payment-account", {
      method: "PUT",
      json: {
        channels,
        secret_key: secret.trim() || null,
        bank_name: bank.trim() || null,
        account_name: name.trim() || null,
        account_number: number.trim() || null,
        instructions: instructions.trim() || null,
      },
    });
    setSecret("");
    setSent(Boolean(r.change));
    done();
  });
  const [sent, setSent] = useState(false);
  const toggle = (c: string) => setChannels(channels.includes(c) ? channels.filter((x) => x !== c) : [...channels, c]);
  return (
    <form
      className="stack panel"
      aria-label="Payment account"
      onSubmit={(e) => {
        e.preventDefault();
        void save.run();
      }}
    >
      <p className="small">Money paid to this school goes only into the school's own accounts below.</p>
      <fieldset className="row wrap">
        <legend>Families may pay by</legend>
        {(["card", "bank_transfer", "cash_deposit"] as const).map((c) => (
          <label key={c}>
            <input type="checkbox" checked={channels.includes(c)} onChange={() => toggle(c)} /> {CHANNEL_LABEL[c]}
          </label>
        ))}
      </fieldset>
      <Field
        label="Paystack secret key"
        hint={account?.has_secret ? `Stored (ends ${account.secret_hint}). Leave empty to keep it.` : "From the school's own Paystack account. It is stored encrypted and never shown again."}
      >
        {(id) => <input id={id} type="password" autoComplete="off" value={secret} onChange={(e) => setSecret(e.target.value)} maxLength={120} />}
      </Field>
      <Field label="Bank">{(id) => <input id={id} value={bank} onChange={(e) => setBank(e.target.value)} maxLength={80} />}</Field>
      <Field label="Account name">{(id) => <input id={id} value={name} onChange={(e) => setName(e.target.value)} maxLength={120} />}</Field>
      <Field label="Account number (NUBAN)">
        {(id) => <input id={id} inputMode="numeric" pattern="\d{10}" value={number} onChange={(e) => setNumber(e.target.value)} maxLength={10} />}
      </Field>
      <Field label="Instructions for families">{(id) => <textarea id={id} value={instructions} onChange={(e) => setInstructions(e.target.value)} maxLength={500} rows={2} />}</Field>
      {account && (
        <Dl rows={[["Webhook address for Paystack", <span className="mono small">{window.location.origin + account.webhook_path}</span>]]} />
      )}
      {problem && (
        <p className="note-error" role="alert">
          {problem}
        </p>
      )}
      {sent && (
        <p className="note-info" role="status">
          Saved for approval. It takes effect once another officer approves it.
        </p>
      )}
      <ErrorNote error={save.error} />
      <p className="small muted">A new key or bank account, or the first set-up, waits for a second officer's approval.</p>
      <Button busy={save.busy} type="submit" disabled={channels.length === 0 || waiting}>
        Save
      </Button>
    </form>
  );
}

interface Recon {
  on: string;
  by_channel: { channel: string; confirmed: number; confirmed_minor: number }[];
  pending_online: number;
  pending_deposits: number;
  pending_deposits_minor: number;
  unallocated: number;
  unallocated_minor: number;
  flags: string[];
}

export function ReconciliationTab({ institutionId }: { institutionId: string }) {
  const [on, setOn] = useState(new Date().toISOString().slice(0, 10));
  const r = useLoad(() => api<Recon>(`/v1/institutions/${institutionId}/reconciliation`, { query: { on } }), [institutionId, on]);
  return (
    <section className="stack" aria-label="Reconciliation">
      <label className="row small">
        Day
        <input type="date" aria-label="Day" value={on} onChange={(e) => setOn(e.target.value)} />
      </label>
      {r.loading && !r.data && <Loading />}
      {r.error && <ErrorNote error={r.error} />}
      {r.data && (
        <>
          <table className="table">
            <thead>
              <tr>
                <th>Channel</th>
                <th className="num">Confirmed</th>
                <th className="num">Amount</th>
              </tr>
            </thead>
            <tbody>
              {r.data.by_channel.length === 0 && (
                <tr>
                  <td colSpan={3}>No money confirmed this day.</td>
                </tr>
              )}
              {r.data.by_channel.map((l) => (
                <tr key={l.channel}>
                  <td>{CHANNEL_LABEL[l.channel] ?? l.channel}</td>
                  <td className="num">{l.confirmed}</td>
                  <td className="num">{naira(l.confirmed_minor)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {r.data.flags.length > 0 ? (
            <ul className="note-error">
              {r.data.flags.map((f) => (
                <li key={f}>{f}</li>
              ))}
            </ul>
          ) : (
            <p className="note-info">Nothing pending or unmatched.</p>
          )}
        </>
      )}
    </section>
  );
}
