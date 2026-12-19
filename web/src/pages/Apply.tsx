import { useCallback, useEffect, useRef, useState } from "react";
import { toError } from "../api";
import { Captcha } from "../components/Captcha";
import type { FormConfig } from "../providers";
import { date, dateTime } from "../format";
import { accentOf } from "./Enquire";

/* The online application portal for families (ADR-065, SMIS-ADM-021..030). A school links to
 * /app/apply?school=<id>&state=NG-AB. The family signs in with a code emailed to them, fills the
 * school's form over as many visits as they like (it saves as they go), uploads the documents and
 * the child's passport photograph, pays the fee, submits, then follows the application: books an
 * interview or test, answers an offer. The sign-in token lives only in this tab. */

type Captchas = Pick<FormConfig, "captcha_provider" | "captcha_site_key" | "captcha_script_url">;
interface Slot { id: string; kind: string; starts_at: string; location: string; capacity: number; booked: number }
interface Question { key: string; label: string; required: boolean }
interface FormShape { sections: Record<string, boolean>; documents: string[]; questions: Question[] }
interface Intake { id: string; title: string; school_name: string; years: { code: string; name: string }[]; opens_on: string; closes_on: string; fee_minor: number; open_now: boolean; form: FormShape; welcome: string | null }
interface Doc { id: string; kind: string; filename: string; size: number; scan_status: string }
interface Photo { id: string; status: string; valid_until: string; uploaded_on: string; decision_reason: string | null }
type Draft = Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any
export interface Mine {
  id: string; intake_id: string; intake_title: string; school_name: string; status: string; reference: string | null;
  draft: Draft; form: FormShape; years: { code: string; name: string }[]; fee_minor: number; fee_paid: boolean;
  documents: Doc[]; photo: Photo | null; offer_expires_on: string | null;
  interviews: { kind: string; scheduled_at: string; location: string; status: string }[]; slots: Slot[];
  missing: string[]; history: { at: string; status: string }[];
}

const TOKEN = "syntegra.applicant";
const STATUS: Record<string, string> = {
  draft: "Not yet submitted", submitted: "Received by the school", under_review: "Being reviewed",
  assessment: "Interview or assessment", waitlisted: "On the waiting list", offered: "A place is offered",
  accepted: "Offer accepted", declined: "Offer declined", rejected: "Not successful", withdrawn: "Withdrawn",
  enrolled: "Enrolled", expired: "The offer expired",
};
export const statusText = (s: string) => STATUS[s] ?? s.replace(/_/g, " ");
const naira = (minor: number) => `₦${(minor / 100).toLocaleString("en-NG", { minimumFractionDigits: 2 })}`;
const DOCS: Record<string, string> = { birth_certificate: "Birth certificate", report: "Last school report", other: "Other document" };

function stored(): string | null {
  try {
    return sessionStorage.getItem(TOKEN);
  } catch {
    return null;
  }
}
function keep(t: string | null) {
  try {
    if (t) sessionStorage.setItem(TOKEN, t);
    else sessionStorage.removeItem(TOKEN);
  } catch {
    /* private window: the token lives in memory only */
  }
}

export function ApplyPage() {
  const q = new URLSearchParams(window.location.search);
  const school = q.get("school") ?? "";
  const state = (q.get("state") ?? "").replace(/[^A-Za-z-]/g, "").slice(0, 16);
  const accent = accentOf(q.get("accent"));
  const root = useRef<HTMLDivElement>(null);
  const [token, setToken] = useState<string | null>(stored);
  const [error, setError] = useState<string | null>(null);
  const [intakes, setIntakes] = useState<{ school_name: string; items: Intake[]; captcha: Captchas } | null>(null);
  const [mine, setMine] = useState<Mine[] | null>(null);
  const [openId, setOpenId] = useState<string | null>(null);
  const pub = `/v1/public/${encodeURIComponent(state)}`;

  const call = useCallback(
    async <T,>(path: string, o: { method?: string; json?: unknown; form?: FormData } = {}): Promise<T> => {
      const headers: Record<string, string> = { Accept: "application/json" };
      if (o.json !== undefined) headers["Content-Type"] = "application/json";
      if (token) headers["X-Applicant-Token"] = token;
      const r = await fetch(`${pub}${path}`, { method: o.method ?? (o.json !== undefined || o.form ? "POST" : "GET"), headers, body: o.form ?? (o.json !== undefined ? JSON.stringify(o.json) : undefined) });
      if (r.status === 401) {
        keep(null);
        setToken(null);
      }
      if (!r.ok) throw await toError(r);
      return (r.status === 204 ? undefined : await r.json()) as T;
    },
    [pub, token],
  );
  const run = async (fn: () => Promise<void>) => {
    setError(null);
    try {
      await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Something went wrong. Try again.");
    }
  };

  useEffect(() => {
    if (accent) root.current?.style.setProperty("--accent", accent);
  }, [accent]);
  useEffect(() => {
    if (!school || !state) {
      setError("This link is incomplete. Ask the school for its admissions link.");
      return;
    }
    void fetch(`${pub}/institutions/${encodeURIComponent(school)}/intakes`, { headers: { Accept: "application/json" } }).then(async (r) => {
      if (!r.ok) setError((await toError(r)).message);
      else setIntakes(await r.json());
    });
  }, [pub, school, state]);
  const loadMine = useCallback(() => {
    if (!token) return;
    void call<{ items: Mine[] }>("/applicants/applications").then((r) => setMine(r.items), (e: Error) => setError(e.message));
  }, [call, token]);
  useEffect(loadMine, [loadMine]);

  const signedIn = (t: string) => {
    keep(t);
    setToken(t);
  };
  const signOut = () =>
    run(async () => {
      await call("/applicants/session", { method: "DELETE" });
      keep(null);
      setToken(null);
      setMine(null);
      setOpenId(null);
    });
  const open = mine?.find((m) => m.id === openId) ?? null;
  const update = (m: Mine) => setMine((all) => (all ?? []).map((x) => (x.id === m.id ? m : x)));
  const title = intakes ? `Apply to ${intakes.school_name}` : "Apply for a place";

  return (
    <div className="public-page enquire apply" ref={root}>
      <main className="cbt-card stack" aria-label="Apply for a place">
        <h1>{title}</h1>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        {!token && intakes && (
          <>
            <IntakeList items={intakes.items} />
            <SignIn call={call} captcha={intakes.captcha} onToken={signedIn} run={run} />
          </>
        )}
        {token && !open && (
          <Home
            intakes={intakes?.items ?? []}
            mine={mine}
            onOpen={setOpenId}
            onStart={(id) =>
              run(async () => {
                const m = await call<Mine>(`/applicants/applications?intake_id=${encodeURIComponent(id)}`, { method: "POST" });
                setMine((all) => [m, ...(all ?? []).filter((x) => x.id !== m.id)]);
                setOpenId(m.id);
              })
            }
            onSignOut={signOut}
          />
        )}
        {token && open && <Application m={open} call={call} run={run} update={update} back={() => { setOpenId(null); loadMine(); }} />}
      </main>
    </div>
  );
}

function IntakeList({ items }: { items: Intake[] }) {
  if (items.length === 0) return <p>The school is not taking online applications just now. Check back later or contact the school.</p>;
  return (
    <section className="stack" aria-label="Open intakes">
      <h2>Open for applications</h2>
      <ul className="plain">
        {items.map((i) => (
          <li key={i.id} className="sec">
            <strong>{i.title}</strong>
            <span>
              {i.years.map((y) => y.name).join(", ")}. Closes {date(i.closes_on)}.{i.fee_minor > 0 && <> Application fee {naira(i.fee_minor)}.</>}
            </span>
            {i.welcome && <p className="muted small">{i.welcome}</p>}
          </li>
        ))}
      </ul>
    </section>
  );
}

type Call = <T>(path: string, o?: { method?: string; json?: unknown; form?: FormData }) => Promise<T>;
type Run = (fn: () => Promise<void>) => Promise<void>;

function SignIn({ call, captcha, onToken, run }: { call: Call; captcha: Captchas; onToken: (t: string) => void; run: Run }) {
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState(false);
  const [code, setCode] = useState("");
  const [human, setHuman] = useState<string | null>(null);
  return (
    <section className="stack" aria-label="Sign in">
      <h2>Sign in to apply</h2>
      <p className="muted">We email you a six-digit code. No password: use the same email address each time to come back to your application.</p>
      <form
        className="form-grid"
        onSubmit={(e) => {
          e.preventDefault();
          void run(async () => {
            if (!sent) {
              await call("/applicants/code", { json: { email, captcha_token: human } });
              setSent(true);
            } else {
              const r = await call<{ token: string }>("/applicants/session", { json: { email, code } });
              onToken(r.token);
            }
          });
        }}
      >
        <label>
          Email address
          <input type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} disabled={sent} />
        </label>
        {!sent && <Captcha config={captcha as FormConfig} onToken={setHuman} />}
        {sent && (
          <label>
            Code from the email
            <input inputMode="numeric" pattern="[0-9]{6}" maxLength={6} autoComplete="one-time-code" required value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))} />
          </label>
        )}
        <div className="row">
          <button className="btn btn-primary" type="submit">{sent ? "Sign in" : "Email me a code"}</button>
          {sent && (
            <button type="button" className="btn btn-secondary" onClick={() => { setSent(false); setCode(""); }}>
              Use another address
            </button>
          )}
        </div>
      </form>
    </section>
  );
}

function Home({ intakes, mine, onOpen, onStart, onSignOut }: { intakes: Intake[]; mine: Mine[] | null; onOpen: (id: string) => void; onStart: (id: string) => void; onSignOut: () => void }) {
  return (
    <div className="stack">
      <section className="stack" aria-label="My applications">
        <h2>My applications</h2>
        {mine && mine.length === 0 && <p className="muted">None yet. Start one below.</p>}
        <ul className="plain">
          {(mine ?? []).map((m) => (
            <li key={m.id} className="sec row between">
              <span>
                <strong>{m.draft.child?.given_name ? `${m.draft.child.given_name} ${m.draft.child.family_name ?? ""}` : "New application"}</strong>, {m.intake_title}
                <br />
                <span className={`chip ${m.status}`}>{statusText(m.status)}</span> {m.reference && <span className="muted small">Reference {m.reference}</span>}
              </span>
              <button className="btn btn-primary" type="button" onClick={() => onOpen(m.id)}>
                {m.status === "draft" ? "Continue" : "Open"}
              </button>
            </li>
          ))}
        </ul>
      </section>
      {intakes.length > 0 && (
        <section className="stack" aria-label="Start an application">
          <h2>Start an application</h2>
          {intakes.map((i) => (
            <div key={i.id} className="row between sec">
              <span>
                <strong>{i.title}</strong>: {i.years.map((y) => y.name).join(", ")}
                {i.fee_minor > 0 && <span className="muted small"> (fee {naira(i.fee_minor)})</span>}
              </span>
              <button type="button" className="btn btn-secondary" onClick={() => onStart(i.id)}>
                Apply to {i.title}
              </button>
            </div>
          ))}
        </section>
      )}
      <p>
        <button type="button" className="link" onClick={onSignOut}>
          Sign out
        </button>
      </p>
    </div>
  );
}

const STEPS = ["Child", "Parent or guardian", "More about the child", "Documents and photo", "Check and submit"];

function Application({ m, call, run, update, back }: { m: Mine; call: Call; run: Run; update: (m: Mine) => void; back: () => void }) {
  const [d, setD] = useState<Draft>(m.draft);
  const [step, setStep] = useState(0);
  const [saved, setSaved] = useState<string | null>(null);
  const base = `/applicants/applications/${m.id}`;
  const draft = m.status === "draft";
  const save = async () => {
    const r = await call<Mine>(base, { method: "PUT", json: { draft: d } });
    update(r);
    setSaved(`Saved at ${new Date().toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })}`);
  };
  const set = (part: string, k: string) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) => setD({ ...d, [part]: { ...(d[part] ?? {}), [k]: e.target.value } });
  const val = (part: string, k: string) => (d[part]?.[k] as string | undefined) ?? "";
  const go = (n: number) => run(async () => { await save(); setStep(n); });
  const s = m.form.sections;
  if (!draft) return <Progress m={m} call={call} run={run} update={update} back={back} />;
  return (
    <section className="stack" aria-label={`Application to ${m.school_name}`}>
      <p>
        <button type="button" className="link" onClick={() => run(async () => { await save(); back(); })}>
          ← Save and go back
        </button>
      </p>
      <h2>{m.intake_title}</h2>
      <ol className="steps" aria-label="Steps">
        {STEPS.map((t, i) => (
          <li key={t} aria-current={i === step ? "step" : undefined}>
            <button type="button" className="link" onClick={() => go(i)}>
              {i + 1}. {t}
            </button>
          </li>
        ))}
      </ol>
      {saved && <p className="muted small" role="status">{saved}</p>}
      <form className="form-grid" onSubmit={(e) => { e.preventDefault(); void go(Math.min(step + 1, STEPS.length - 1)); }}>
        {step === 0 && (
          <fieldset className="form-grid">
            <legend>The child</legend>
            <label>Given name<input required value={val("child", "given_name")} onChange={set("child", "given_name")} /></label>
            <label>Family name<input required value={val("child", "family_name")} onChange={set("child", "family_name")} /></label>
            <label>Other names<input value={val("child", "other_names")} onChange={set("child", "other_names")} /></label>
            <label>Date of birth<input type="date" required value={val("child", "date_of_birth")} onChange={set("child", "date_of_birth")} /></label>
            <label>
              Sex
              <select required value={val("child", "sex")} onChange={set("child", "sex")}>
                <option value="">Choose</option>
                <option value="F">Female</option>
                <option value="M">Male</option>
              </select>
            </label>
            <label>
              Year applying for
              <select required value={val("child", "year_code")} onChange={set("child", "year_code")}>
                <option value="">Choose</option>
                {m.years.map((y) => <option key={y.code} value={y.code}>{y.name}</option>)}
              </select>
            </label>
          </fieldset>
        )}
        {step === 1 && (
          <>
            <fieldset className="form-grid">
              <legend>Parent or guardian</legend>
              <label>Full name<input required autoComplete="name" value={val("guardian", "name")} onChange={set("guardian", "name")} /></label>
              <label>Phone<input required type="tel" autoComplete="tel" value={val("guardian", "phone")} onChange={set("guardian", "phone")} /></label>
              <label>Email<input type="email" autoComplete="email" value={val("guardian", "email")} onChange={set("guardian", "email")} /></label>
              <label>
                Relationship to the child
                <select required value={val("guardian", "relationship")} onChange={set("guardian", "relationship")}>
                  <option value="">Choose</option>
                  {["mother", "father", "guardian", "grandparent", "sibling", "other"].map((r) => <option key={r} value={r}>{r.charAt(0).toUpperCase() + r.slice(1)}</option>)}
                </select>
              </label>
              <label className="wide">Home address<textarea rows={2} autoComplete="street-address" value={val("guardian", "address")} onChange={set("guardian", "address")} /></label>
            </fieldset>
            {s.second_guardian && (
              <fieldset className="form-grid">
                <legend>Second parent or guardian (optional)</legend>
                <label>Full name<input value={val("guardian2", "name")} onChange={set("guardian2", "name")} /></label>
                <label>Phone<input type="tel" value={val("guardian2", "phone")} onChange={set("guardian2", "phone")} /></label>
                <label>Relationship<input value={val("guardian2", "relationship")} onChange={set("guardian2", "relationship")} /></label>
              </fieldset>
            )}
          </>
        )}
        {step === 2 && (
          <>
            {s.previous_school && (
              <fieldset className="form-grid">
                <legend>Previous school</legend>
                <label>School name (or "none")<input required value={val("previous_school", "name")} onChange={set("previous_school", "name")} /></label>
                <label>Class<input value={val("previous_school", "class")} onChange={set("previous_school", "class")} /></label>
              </fieldset>
            )}
            {s.medical && (
              <fieldset className="form-grid">
                <legend>Health</legend>
                <p className="muted small wide">Only the school's staff who care for your child see this.</p>
                <label>Medical conditions<textarea rows={2} value={val("medical", "conditions")} onChange={set("medical", "conditions")} /></label>
                <label>Allergies<textarea rows={2} value={val("medical", "allergies")} onChange={set("medical", "allergies")} /></label>
                <label>Medication<textarea rows={2} value={val("medical", "medication")} onChange={set("medical", "medication")} /></label>
                <label>Family doctor or clinic<input value={val("medical", "doctor")} onChange={set("medical", "doctor")} /></label>
              </fieldset>
            )}
            {s.send && (
              <fieldset className="form-grid">
                <legend>Special educational needs or disability</legend>
                <label className="check wide">
                  <input type="checkbox" checked={!!d.send?.needs} onChange={(e) => setD({ ...d, send: { ...(d.send ?? {}), needs: e.target.checked } })} /> My child has special educational needs or a disability
                </label>
                <label className="wide">What helps your child learn<textarea rows={3} value={val("send", "details")} onChange={set("send", "details")} /></label>
              </fieldset>
            )}
            {m.form.questions.length > 0 && (
              <fieldset className="form-grid">
                <legend>The school's questions</legend>
                {m.form.questions.map((qq) => (
                  <label key={qq.key} className="wide">
                    {qq.label}
                    {qq.required ? "" : " (optional)"}
                    <textarea rows={2} required={qq.required} value={val("answers", qq.key)} onChange={set("answers", qq.key)} />
                  </label>
                ))}
              </fieldset>
            )}
            {!s.previous_school && !s.medical && !s.send && m.form.questions.length === 0 && <p className="muted">Nothing more is asked here. Go on to the documents.</p>}
          </>
        )}
        {step === 3 && <Uploads m={m} call={call} run={run} update={update} />}
        {step === 4 && (
          <fieldset className="stack">
            <legend>Check and submit</legend>
            <label className="check">
              <input type="checkbox" checked={!!d.consent} onChange={(e) => setD({ ...d, consent: e.target.checked })} /> I agree that the school may use these details to consider the application, and keep them if my child is admitted. The school deletes the photo and documents if the application is withdrawn or not successful.
            </label>
            {m.fee_minor > 0 && (
              <p>
                Application fee {naira(m.fee_minor)}: {m.fee_paid ? <strong>paid</strong> : "not paid yet."}
                {!m.fee_paid && (
                  <>
                    {" "}
                    <button type="button" className="btn btn-secondary" onClick={() => run(async () => { await save(); const r = await call<{ authorization_url: string }>(`${base}/pay`, { method: "POST" }); window.location.assign(r.authorization_url); })}>
                      Pay by card or transfer
                    </button>
                    <span className="muted small"> Or pay at the school's office, quoting APPLY-{m.id.slice(0, 8).toUpperCase()}.</span>
                  </>
                )}
              </p>
            )}
            {m.missing.length > 0 ? (
              <div className="note-info" role="status">
                Still needed: {m.missing.join("; ")}.
              </div>
            ) : (
              <p>Everything is in. Submit when you are ready: you cannot change the answers afterwards.</p>
            )}
          </fieldset>
        )}
        <div className="row">
          {step < STEPS.length - 1 ? (
            <button className="btn btn-primary" type="submit">Save and continue</button>
          ) : (
            <>
              <button type="button" className="btn btn-secondary" onClick={() => run(save)}>Save</button>
              <button className="btn btn-primary" type="button" onClick={() => run(async () => { await save(); update(await call<Mine>(`${base}/submit`, { method: "POST" })); })}>
                Submit the application
              </button>
            </>
          )}
          <button type="button" className="link danger-link" onClick={() => { if (window.confirm("Withdraw and delete this application?")) void run(async () => { update(await call<Mine>(`${base}/withdraw`, { method: "POST" })); back(); }); }}>
            Withdraw
          </button>
        </div>
      </form>
    </section>
  );
}

function Uploads({ m, call, run, update }: { m: Mine; call: Call; run: Run; update: (m: Mine) => void }) {
  const [kind, setKind] = useState(m.form.documents[0] ?? "birth_certificate");
  const [preview, setPreview] = useState<string | null>(null);
  const [takenOn, setTakenOn] = useState("");
  const base = `/applicants/applications/${m.id}`;
  useEffect(() => () => { if (preview) URL.revokeObjectURL(preview); }, [preview]);
  const upDoc = (f: File | undefined) => f && run(async () => {
    const form = new FormData();
    form.set("kind", kind);
    form.set("file", f);
    update(await call<Mine>(`${base}/documents`, { form }));
  });
  const upPhoto = (f: File | undefined) => {
    if (!f) return;
    setPreview(URL.createObjectURL(f));
    void run(async () => {
      const form = new FormData();
      form.set("file", f);
      if (takenOn) form.set("taken_on", takenOn);
      update(await call<Mine>(`${base}/photo`, { form }));
    });
  };
  return (
    <>
      <fieldset className="stack">
        <legend>Documents</legend>
        <p className="muted small">PDF, JPEG or PNG, up to 10 MB each. {m.form.documents.length > 0 && <>The school asks for: {m.form.documents.map((x) => DOCS[x] ?? x).join(", ")}.</>}</p>
        <ul className="plain">
          {m.documents.map((x) => (
            <li key={x.id}>
              {DOCS[x.kind] ?? x.kind}: {x.filename} ({Math.ceil(x.size / 1024)} KB){x.scan_status === "pending" && <span className="muted small"> (being checked)</span>}
            </li>
          ))}
        </ul>
        <div className="row">
          <label>
            Document
            <select value={kind} onChange={(e) => setKind(e.target.value)}>
              {Object.entries(DOCS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </label>
          <label>
            File
            <input type="file" accept="application/pdf,image/jpeg,image/png" onChange={(e) => upDoc(e.target.files?.[0])} />
          </label>
        </div>
      </fieldset>
      <fieldset className="stack">
        <legend>Passport photograph</legend>
        <p className="muted small">
          A recent colour photo of the child's head and shoulders, facing the camera, on a plain light background. Portrait or square, at least 600 by 600 pixels (JPEG or PNG). We remove the
          location and camera details from the file. It is valid for two years.
        </p>
        <div className="photo-pick">
          <div className="photo-guide" aria-hidden="true">
            {preview ? <img src={preview} alt="" /> : <span>Head and shoulders</span>}
            <i />
          </div>
          <div className="stack">
            {m.photo ? (
              <p role="status">
                Photo uploaded {date(m.photo.uploaded_on)}, valid until {date(m.photo.valid_until)}.
                {m.photo.status === "rejected" && <> The school asked for a new one: {m.photo.decision_reason}</>}
              </p>
            ) : (
              <p>No photo yet.</p>
            )}
            <label>
              Taken on (optional)
              <input type="date" value={takenOn} onChange={(e) => setTakenOn(e.target.value)} />
            </label>
            <label>
              {m.photo ? "Replace the photo" : "Choose the photo"}
              <input type="file" accept="image/jpeg,image/png" capture="user" onChange={(e) => upPhoto(e.target.files?.[0])} />
            </label>
          </div>
        </div>
      </fieldset>
    </>
  );
}

function Progress({ m, call, run, update, back }: { m: Mine; call: Call; run: Run; update: (m: Mine) => void; back: () => void }) {
  const base = `/applicants/applications/${m.id}`;
  const child = `${m.draft.child?.given_name ?? ""} ${m.draft.child?.family_name ?? ""}`.trim();
  return (
    <section className="stack" aria-label="Application progress">
      <p>
        <button type="button" className="link" onClick={back}>← My applications</button>
      </p>
      <h2>{child || "Application"}: {m.intake_title}</h2>
      {m.reference && <p className="cbt-big">Reference {m.reference}</p>}
      <p>
        <span className={`chip ${m.status}`}>{statusText(m.status)}</span>
      </p>
      {m.status === "offered" && (
        <div className="note-info stack" role="status">
          <p>{m.school_name} offers {child} a place.{m.offer_expires_on && <> Please answer by {date(m.offer_expires_on)}.</>}</p>
          <div className="row">
            <button className="btn btn-primary" type="button" onClick={() => run(async () => update(await call<Mine>(`${base}/respond`, { json: { accept: true } })))}>Accept the place</button>
            <button type="button" className="btn btn-secondary" onClick={() => { if (window.confirm("Decline the place?")) void run(async () => update(await call<Mine>(`${base}/respond`, { json: { accept: false } }))); }}>Decline</button>
          </div>
        </div>
      )}
      {m.interviews.length > 0 && (
        <>
          <h3>Interviews and assessments</h3>
          <ul className="plain">
            {m.interviews.map((i) => (
              <li key={i.scheduled_at}>
                {i.kind === "assessment" ? "Assessment" : "Interview"}: {dateTime(i.scheduled_at)}, {i.location} ({i.status})
              </li>
            ))}
          </ul>
        </>
      )}
      {m.slots.length > 0 && (
        <section className="stack" aria-label="Book a time">
          <h3>Book a time</h3>
          <ul className="plain">
            {m.slots.map((sl) => (
              <li key={sl.id} className="row between sec">
                <span>
                  {sl.kind === "assessment" ? "Assessment" : "Interview"}, {dateTime(sl.starts_at)}, {sl.location} <span className="muted small">({sl.capacity - sl.booked} left)</span>
                </span>
                <button type="button" className="btn btn-secondary" onClick={() => run(async () => update(await call<Mine>(`${base}/slot`, { json: { slot_id: sl.id } })))}>Book this time</button>
              </li>
            ))}
          </ul>
        </section>
      )}
      {m.history.length > 0 && (
        <>
          <h3>History</h3>
          <ol className="plain small">
            {m.history.map((h) => <li key={h.at + h.status}>{date(h.at)}: {statusText(h.status)}</li>)}
          </ol>
        </>
      )}
      {["submitted", "under_review", "assessment", "waitlisted", "offered"].includes(m.status) && (
        <p>
          <button type="button" className="link danger-link" onClick={() => { if (window.confirm("Withdraw the application? The photo and documents are deleted.")) void run(async () => update(await call<Mine>(`${base}/withdraw`, { method: "POST" }))); }}>
            Withdraw the application
          </button>
        </p>
      )}
    </section>
  );
}
