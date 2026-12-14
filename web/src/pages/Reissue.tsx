/**
 * Reissue a lost or misplaced certificate (ADR-058): for past students of government schools
 * and Nigerian Army schools, without an account. Apply (NIN always, BVN from 16, the sworn
 * affidavit and police report), confirm the email address with the code, then pay the fee
 * online; the new certificate arrives by email. The reference and key bring you back here.
 */
import { useEffect, useState } from "react";
import { api, download, saveBlob, toError } from "../api";
import { Captcha } from "../components/Captcha";
import { Button, Dl, Empty, ErrorNote, Field, PageHead, Status, useAction } from "../components/ui";
import { date, dateTime } from "../format";
import type { FormConfig } from "../providers";

interface Authority {
  code: string;
  name: string;
  fee_minor: number;
}
interface Offer {
  items: Authority[];
  captcha: Pick<FormConfig, "captcha_provider" | "captcha_site_key" | "captcha_script_url">;
  bvn_from_age: number;
}
interface Choice {
  certificate_id: string;
  award: string;
  session: string;
  school: string;
}
export interface PublicView {
  reference: string;
  status: "unconfirmed" | "choose" | "review" | "payment" | "paid" | "issued" | "rejected" | "refused" | "expired";
  authority: string;
  full_name: string;
  email: string;
  fee_minor: number | null;
  message: string;
  choices: Choice[];
  new_certificate_no: string | null;
}
interface Key {
  authority: string;
  reference: string;
  token: string;
}

const BASE = "/v1/public/certificate-reissue";
const STORE = "syntegra.reissue";

async function post<T>(path: string, body: unknown): Promise<T> {
  const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json", Accept: "application/json" }, body: JSON.stringify(body) });
  if (!r.ok) throw await toError(r);
  return (await r.json()) as T;
}

export function naira(minor: number | null | undefined): string {
  return minor == null ? "" : `₦${(minor / 100).toLocaleString("en-NG", { minimumFractionDigits: 2 })}`;
}

/** Years of age on a day, as the server counts them. */
export function ageOn(born: string, on: Date = new Date()): number | null {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(born)) return null;
  const [y = 0, m = 0, d = 0] = born.split("-").map(Number);
  let age = on.getFullYear() - y;
  if (on.getMonth() + 1 < m || (on.getMonth() + 1 === m && on.getDate() < d)) age -= 1;
  return age;
}

/** Eleven digits, as typed with spaces or dashes. */
export function elevenDigits(value: string): boolean {
  return /^\d{11}$/.test(value.replace(/[\s-]/g, ""));
}

function remember(k: Key | null) {
  try {
    if (k) sessionStorage.setItem(STORE, JSON.stringify(k));
    else sessionStorage.removeItem(STORE);
  } catch {
    /* private window: the person keeps the reference and key themselves */
  }
}

function recalled(): Key | null {
  try {
    const raw = sessionStorage.getItem(STORE);
    return raw ? (JSON.parse(raw) as Key) : null;
  } catch {
    return null;
  }
}

export function ReissuePage() {
  const [offer, setOffer] = useState<Offer | null>(null);
  const [loadError, setLoadError] = useState<unknown>(null);
  const [key, setKey] = useState<Key | null>(recalled());
  const [view, setView] = useState<PublicView | null>(null);
  useEffect(() => {
    fetch(`${BASE}/authorities`)
      .then(async (r) => (r.ok ? ((await r.json()) as Offer) : Promise.reject(await toError(r))))
      .then(setOffer, setLoadError);
  }, []);
  const status = useAction((k: Key) => post<PublicView>(`${BASE}/status`, k), setView);
  useEffect(() => {
    if (key && !view) void status.run(key);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  const start = (k: Key, v?: PublicView) => {
    remember(k);
    setKey(k);
    if (v) setView(v);
  };
  return (
    <div className="cbt">
      <header className="cbt-bar">
        <strong>Reissue a lost certificate</strong>
        <a className="cbt-link" href="/app/verify">
          Check a certificate
        </a>
      </header>
      <main className="cbt-main" id="main">
        <ErrorNote error={loadError || status.error} />
        {!key && offer && <ApplyForm offer={offer} done={(k) => start(k)} />}
        {key && view?.status !== "unconfirmed" && view && <Progress k={key} view={view} setView={setView} />}
        {key && (!view || view.status === "unconfirmed") && <ConfirmCode k={key} done={(v) => start(key, v)} />}
        {key ? (
          <p className="small muted">
            Reference <span className="mono">{key.reference}</span> ·{" "}
            <button
              className="link"
              onClick={() => {
                remember(null);
                setKey(null);
                setView(null);
              }}
            >
              Start another application
            </button>
          </p>
        ) : (
          <Resume done={(k) => start(k)} />
        )}
      </main>
    </div>
  );
}

function ApplyForm({ offer, done }: { offer: Offer; done: (k: Key) => void }) {
  const [authority, setAuthority] = useState(offer.items[0]?.code ?? "");
  const [f, setF] = useState({ full_name: "", date_of_birth: "", nin: "", bvn: "", email: "", phone: "", certificate_no: "", circumstances: "" });
  const [reason, setReason] = useState("lost");
  const [declared, setDeclared] = useState(false);
  const [affidavit, setAffidavit] = useState<File | null>(null);
  const [police, setPolice] = useState<File | null>(null);
  const [captcha, setCaptcha] = useState<string | null>(null);
  const [issued, setIssued] = useState<{ reference: string; token: string } | null>(null);
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => setF({ ...f, [k]: e.target.value });
  const age = ageOn(f.date_of_birth);
  const needsBvn = age !== null && age >= offer.bvn_from_age;
  const chosen = offer.items.find((a) => a.code === authority);
  const act = useAction(async () => {
    const form = new FormData();
    form.set("authority", authority);
    for (const [k, v] of Object.entries(f)) if (v.trim()) form.set(k, v.trim());
    form.set("reason", reason);
    form.set("declaration", declared ? "true" : "false");
    form.set("affidavit", affidavit as File);
    form.set("police_report", police as File);
    if (captcha) form.set("captcha_token", captcha);
    const r = await fetch(BASE, { method: "POST", body: form, headers: { Accept: "application/json" } });
    if (!r.ok) throw await toError(r);
    return (await r.json()) as { reference: string; token: string };
  }, setIssued);
  if (offer.items.length === 0) return <p className="cbt-card">No organisation offers certificate reissue online yet.</p>;
  if (issued)
    return (
      <section className="cbt-card stack" role="status" aria-label="Application received">
        <p className="cbt-big">Application {issued.reference} received</p>
        <p>Write these down: you need both to come back to your application.</p>
        <p>
          Reference: <strong className="mono">{issued.reference}</strong>
          <br />
          Key: <strong className="mono">{issued.token}</strong>
        </p>
        <p>We have emailed a code to {f.email}. Enter it next to confirm the address.</p>
        <button className="cbt-btn" onClick={() => done({ authority, reference: issued.reference, token: issued.token })}>
          Enter the code
        </button>
      </section>
    );
  const ok =
    f.full_name.trim().split(/\s+/).length >= 2 &&
    !!f.date_of_birth &&
    elevenDigits(f.nin) &&
    (!needsBvn || elevenDigits(f.bvn)) &&
    !!f.email &&
    !!f.phone &&
    f.circumstances.trim().length >= 20 &&
    !!affidavit &&
    !!police &&
    declared &&
    !!captcha;
  const config = { ...offer.captcha, required_address_fields: [], postcode: { label: "", example: "" } } as FormConfig;
  return (
    <form
      className="cbt-card stack"
      aria-label="Apply to reissue a certificate"
      onSubmit={(e) => {
        e.preventDefault();
        void act.run();
      }}
    >
      <p>
        For certificates from government schools and institutions and Nigerian Army schools and institutions. Your details are checked against NIMC, NIBSS
        and the school's records; nothing is issued until they match.
      </p>
      <label className="cbt-field">
        Who issued the certificate
        <select value={authority} onChange={(e) => setAuthority(e.target.value)}>
          {offer.items.map((a) => (
            <option key={a.code} value={a.code}>
              {a.name} (fee {naira(a.fee_minor)})
            </option>
          ))}
        </select>
      </label>
      <label className="cbt-field">
        Full name, as on the certificate
        <input value={f.full_name} onChange={set("full_name")} autoComplete="name" required />
      </label>
      <label className="cbt-field">
        Date of birth
        <input type="date" value={f.date_of_birth} onChange={set("date_of_birth")} required />
      </label>
      <label className="cbt-field">
        NIN (National Identification Number)
        <input value={f.nin} onChange={set("nin")} inputMode="numeric" autoComplete="off" required />
      </label>
      <label className="cbt-field">
        BVN (Bank Verification Number){needsBvn ? "" : " — needed from 16 years of age"}
        <input value={f.bvn} onChange={set("bvn")} inputMode="numeric" autoComplete="off" required={needsBvn} />
      </label>
      <label className="cbt-field">
        Email address (the certificate is sent here)
        <input type="email" value={f.email} onChange={set("email")} autoComplete="email" required />
      </label>
      <label className="cbt-field">
        Phone number
        <input type="tel" value={f.phone} onChange={set("phone")} autoComplete="tel" required />
      </label>
      <label className="cbt-field">
        Certificate number, if you know it
        <input value={f.certificate_no} onChange={set("certificate_no")} autoComplete="off" />
      </label>
      <fieldset className="stack">
        <legend>The certificate was</legend>
        <label>
          <input type="radio" name="reason" checked={reason === "lost"} onChange={() => setReason("lost")} /> lost
        </label>
        <label>
          <input type="radio" name="reason" checked={reason === "misplaced"} onChange={() => setReason("misplaced")} /> misplaced
        </label>
      </fieldset>
      <label className="cbt-field">
        How and when it was lost
        <textarea rows={3} value={f.circumstances} onChange={set("circumstances")} minLength={20} maxLength={1000} required />
      </label>
      <label className="cbt-field">
        Sworn affidavit of loss (PDF, JPEG or PNG, at most 5 MB)
        <input type="file" accept="application/pdf,image/jpeg,image/png" onChange={(e) => setAffidavit(e.target.files?.[0] ?? null)} required />
      </label>
      <label className="cbt-field">
        Police report (PDF, JPEG or PNG, at most 5 MB)
        <input type="file" accept="application/pdf,image/jpeg,image/png" onChange={(e) => setPolice(e.target.files?.[0] ?? null)} required />
      </label>
      <label>
        <input type="checkbox" checked={declared} onChange={(e) => setDeclared(e.target.checked)} /> I declare that these details are true and that the
        certificate is mine. I understand that a false application is an offence.
      </label>
      <Captcha config={config} onToken={setCaptcha} />
      {chosen && <p className="small muted">The fee is {naira(chosen.fee_minor)}, paid online after your details are confirmed.</p>}
      <ErrorNote error={act.error} />
      <button className="cbt-btn" disabled={act.busy || !ok}>
        Apply
      </button>
    </form>
  );
}

function ConfirmCode({ k, done }: { k: Key; done: (v: PublicView) => void }) {
  const [code, setCode] = useState("");
  const act = useAction(() => post<PublicView>(`${BASE}/confirm`, { ...k, code: code.trim() }), done);
  const again = useAction(() => post(`${BASE}/code`, k));
  return (
    <form
      className="cbt-card stack"
      aria-label="Confirm your email address"
      onSubmit={(e) => {
        e.preventDefault();
        void act.run();
      }}
    >
      <label className="cbt-field">
        The 6-digit code from the email
        <input value={code} onChange={(e) => setCode(e.target.value)} inputMode="numeric" autoComplete="one-time-code" maxLength={6} />
      </label>
      <ErrorNote error={act.error || again.error} />
      <div className="row wrap">
        <button className="cbt-btn" disabled={act.busy || code.trim().length !== 6}>
          Confirm and check my details
        </button>
        <button type="button" className="cbt-btn cbt-btn-quiet" disabled={again.busy} onClick={() => void again.run()}>
          Send a new code
        </button>
      </div>
    </form>
  );
}

function Progress({ k, view, setView }: { k: Key; view: PublicView; setView: (v: PublicView) => void }) {
  const choose = useAction((id: string) => post<PublicView>(`${BASE}/choose`, { ...k, certificate_id: id }), setView);
  const [devRef, setDevRef] = useState<string | null>(null);
  const pay = useAction(
    () => post<{ authorization_url: string; payment_reference: string }>(`${BASE}/pay`, k),
    (r) => (r.authorization_url.startsWith("/app/pay/dev/") ? setDevRef(r.payment_reference) : window.location.assign(r.authorization_url)),
  );
  // Outside production the gateway is a stand-in: complete the test payment here.
  const devPay = useAction(
    async () => {
      const r = await fetch(`/v1/payments/dev/${encodeURIComponent(devRef ?? "")}/complete`, { method: "POST" });
      if (!r.ok) throw await toError(r);
      return post<PublicView>(`${BASE}/status`, k);
    },
    (v) => {
      setDevRef(null);
      setView(v);
    },
  );
  const refresh = useAction(() => post<PublicView>(`${BASE}/status`, k), setView);
  const tone = ["rejected", "refused", "expired"].includes(view.status) ? "error" : view.status === "issued" ? "info" : "warn";
  return (
    <section className={`cbt-card stack note-${tone}`} role="status" aria-label="Your application">
      <p className="cbt-big">{view.message}</p>
      <p className="small muted">
        {view.full_name} · {view.authority} · {view.email}
      </p>
      {view.status === "choose" &&
        view.choices.map((c) => (
          <button key={c.certificate_id} className="cbt-btn cbt-btn-quiet" disabled={choose.busy} onClick={() => void choose.run(c.certificate_id)}>
            {c.award}, {c.school}, {c.session}
          </button>
        ))}
      {view.status === "payment" && !devRef && (
        <button className="cbt-btn" disabled={pay.busy} onClick={() => void pay.run()}>
          Pay {naira(view.fee_minor)} online
        </button>
      )}
      {devRef && (
        <div className="stack">
          <p className="small">Test payment page: this stands in for the payment gateway outside production. No money moves.</p>
          <button className="cbt-btn" disabled={devPay.busy} onClick={() => void devPay.run()}>
            Complete test payment {devRef}
          </button>
        </div>
      )}
      {view.status === "issued" && view.new_certificate_no && (
        <p>
          New certificate <strong className="mono">{view.new_certificate_no}</strong>: check your email (and spam folder) for the PDF. Its QR code carries the
          authority's signature.
        </p>
      )}
      {["review", "paid"].includes(view.status) && (
        <button className="cbt-btn cbt-btn-quiet" disabled={refresh.busy} onClick={() => void refresh.run()}>
          Check again
        </button>
      )}
      <ErrorNote error={choose.error || pay.error || refresh.error || devPay.error} />
    </section>
  );
}

function Resume({ done }: { done: (k: Key) => void }) {
  const [k, setK] = useState<Key>({ authority: "", reference: "", token: "" });
  return (
    <details className="cbt-card">
      <summary>Already applied? Come back to your application</summary>
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault();
          done({ authority: k.authority.trim().toUpperCase(), reference: k.reference.trim().toUpperCase(), token: k.token.trim() });
        }}
      >
        <label className="cbt-field">
          Organisation code (for example NG-AB)
          <input value={k.authority} onChange={(e) => setK({ ...k, authority: e.target.value })} />
        </label>
        <label className="cbt-field">
          Reference
          <input value={k.reference} onChange={(e) => setK({ ...k, reference: e.target.value })} />
        </label>
        <label className="cbt-field">
          Key
          <input value={k.token} onChange={(e) => setK({ ...k, token: e.target.value })} autoComplete="off" />
        </label>
        <button className="cbt-btn">Open my application</button>
      </form>
    </details>
  );
}


// --------------------------------------------------------------------------- the certificate authority

interface CheckRow {
  code: string;
  label: string;
  outcome: "pass" | "fail" | "review";
  detail: string;
}
interface StaffView {
  id: string;
  reference: string;
  status: PublicView["status"];
  full_name: string;
  date_of_birth: string;
  email: string;
  phone: string;
  reason: string;
  circumstances: string;
  nin: string;
  bvn: string | null;
  certificate_no: string | null;
  school: string | null;
  award: string | null;
  checks: CheckRow[];
  documents: { kind: string; filename: string; size: number; scan_status: string }[];
  fee_minor: number | null;
  payment_ref: string | null;
  paid_at: string | null;
  decided_by: string | null;
  decision_note: string | null;
  new_certificate_no: string | null;
  created_at: string;
}

const STATUS_WORDS: Record<string, string> = {
  review: "To review",
  payment: "Waiting for payment",
  issued: "Issued",
  rejected: "Rejected (did not match)",
  refused: "Refused",
  "": "All",
};

export function ReissuesPage() {
  const [status, setStatus] = useState("review");
  const [list, setList] = useState<StaffView[] | null>(null);
  const load = useAction(() => api<{ items: StaffView[] }>("/v1/certificate-reissues", { query: { status } }), (r) => setList(r.items));
  useEffect(() => {
    void load.run();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [status]);
  return (
    <div className="page">
      <PageHead eyebrow="Certificates" title="Reissue applications" />
      <p className="muted">
        Past students' applications to reissue a lost certificate. Those that passed every check go straight to payment and are issued automatically; those
        here need a person.
      </p>
      <div className="tabs" role="tablist">
        {Object.entries(STATUS_WORDS).map(([k, label]) => (
          <button key={k} role="tab" aria-selected={status === k} onClick={() => setStatus(k)}>
            {label}
          </button>
        ))}
      </div>
      <ErrorNote error={load.error} />
      {list && list.length === 0 && <Empty title="Nothing here">No applications with this status.</Empty>}
      {list?.map((a) => <Application key={a.id} a={a} done={() => void load.run()} />)}
    </div>
  );
}

function Application({ a, done }: { a: StaffView; done: () => void }) {
  const [note, setNote] = useState("");
  const decide = useAction((approve: boolean) => api(`/v1/certificate-reissues/${a.id}/decide`, { json: { approve, note } }), done);
  const get = useAction(async (kind: string) => {
    const f = await download(`/v1/certificate-reissues/${a.id}/documents/${kind}`);
    saveBlob(f.blob, f.name);
  });
  return (
    <section className="panel stack" aria-label={`Application ${a.reference}`}>
      <div className="row wrap">
        <strong className="mono">{a.reference}</strong>
        <strong>{a.full_name}</strong>
        <Status value={a.status === "issued" ? "released" : a.status === "review" ? "pending" : a.status} />
      </div>
      <Dl
        rows={[
          ["Born", date(a.date_of_birth)],
          ["NIN / BVN", `${a.nin} / ${a.bvn ?? "not required (under 16)"}`],
          ["Contact", `${a.email} · ${a.phone}`],
          ["Certificate", a.certificate_no ? `${a.certificate_no} · ${a.award ?? ""} · ${a.school ?? ""}` : "None matched"],
          ["Why", `${a.reason}: ${a.circumstances}`],
          ["Fee", a.fee_minor ? `${naira(a.fee_minor)}${a.paid_at ? ` · paid ${dateTime(a.paid_at)} · ${a.payment_ref}` : ""}` : "—"],
          ["New certificate", a.new_certificate_no ?? "—"],
        ]}
      />
      <ul className="list" aria-label="Checks">
        {a.checks.map((c) => (
          <li key={c.code}>
            <span className={c.outcome === "pass" ? "tone-good" : c.outcome === "fail" ? "tone-bad" : "tone-warn"}>
              {c.outcome === "pass" ? "Passed" : c.outcome === "fail" ? "Failed" : "Needs a person"}
            </span>{" "}
            {c.label}
            {c.detail ? <span className="small muted"> — {c.detail}</span> : null}
          </li>
        ))}
      </ul>
      <div className="row wrap">
        {a.documents.map((d) => (
          <button key={d.kind} className="link" disabled={d.scan_status !== "clean"} onClick={() => void get.run(d.kind)}>
            {d.kind === "affidavit" ? "Affidavit of loss" : "Police report"} ({d.scan_status === "clean" ? d.filename : "held for the malware check"})
          </button>
        ))}
      </div>
      {a.decided_by && (
        <p className="small muted">
          Decided by {a.decided_by}: {a.decision_note}
        </p>
      )}
      {a.status === "review" && (
        <div className="stack">
          <Field label="Your reason (sent to the applicant if refused)">{(id) => <input id={id} value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} />}</Field>
          <div className="row">
            <Button busy={decide.busy} disabled={note.trim().length < 5} onClick={() => void decide.run(true)}>
              Approve: on to payment
            </Button>
            <Button kind="danger" busy={decide.busy} disabled={note.trim().length < 5} onClick={() => void decide.run(false)}>
              Refuse
            </Button>
          </div>
        </div>
      )}
      <ErrorNote error={decide.error || get.error} />
    </section>
  );
}
