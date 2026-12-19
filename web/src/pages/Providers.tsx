/**
 * The private education providers portal (ADR-054), at /app/providers.
 *
 * Public: open an account, confirm it, sign in (emailed code, then the authenticator app), apply
 * for one school without an account and check its status (ADR-014, ADR-015).
 * Signed in: the provider's dashboard, each application (documents, the regulator's requests),
 * adding a school, and opening an approved school's own workspace.
 */
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { Link, NavLink, Navigate, Route, Routes, useNavigate, useParams, useSearchParams } from "react-router";
import { clearSession, download, hasSession, saveBlob, setScope, setSession, signOut, type MfaChallenge, type Tokens } from "../api";
import { Button, Dl, Empty, ErrorNote, Field, Loading, PageHead, Status, useAction } from "../components/ui";
import { Emblem } from "../components/Emblem";
import { Captcha } from "../components/Captcha";
import { MfaStep } from "./SignIn";
import {
  ACCEPT,
  ADMIN_STATUS,
  DOC_KINDS,
  KINDS,
  askCode,
  applyWithoutAccount,
  checkFile,
  checkSignUp,
  confirmAccount,
  confirmApplication,
  dueText,
  formConfig,
  historyLabel,
  isOpen,
  portal,
  publicStatus,
  sendCode,
  signUp,
  size,
  statusLabel,
  type Application,
  type FormConfig,
  type PublicStatus,
  type SignUpForm,
} from "../providers";
import { useLoad } from "../session";
import { naira } from "./PaymentChannels";

const STATE = "NG-AB";
const LEVELS = ["Nursery", "Primary", "JSS", "SSS"];

function Card({ title, children, wide }: { title: string; children: ReactNode; wide?: boolean }) {
  return (
    <main className="signin" id="main">
      <div className={`signin-card${wide ? " wide" : ""}`}>
        <Emblem code={STATE} size={72} className="signin-emblem" />
        <span className="eyebrow">Private education providers portal</span>
        <h1>{title}</h1>
        {children}
        <p className="small">
          <Link to="/providers">Back to the portal</Link>
        </p>
      </div>
    </main>
  );
}

function useConfig(): FormConfig | null {
  const [c, setC] = useState<FormConfig | null>(null);
  useEffect(() => {
    formConfig(STATE).then(setC, () => setC(null));
  }, []);
  return c;
}

export function ProvidersApp() {
  return (
    <Routes>
      <Route index element={<Landing />} />
      <Route path="sign-up" element={<SignUpPage />} />
      <Route path="verify" element={<ConfirmAccountPage />} />
      <Route path="sign-in" element={<SignInPage />} />
      <Route path="apply" element={<ApplyPage />} />
      <Route path="status" element={<StatusPage />} />
      <Route path="applications/verify" element={<ConfirmApplicationPage />} />
      <Route path="portal/*" element={<Portal />} />
      <Route path="*" element={<Navigate to="/providers" replace />} />
    </Routes>
  );
}

function Landing() {
  return (
    <Card title="Register your private schools">
      <p>
        Every private school in Abia State registers on this system, so the State's education authority sees all schools, government and private
        alike. A provider (a proprietor, an organisation or an individual) opens one account for all its schools.
      </p>
      <div className="stack">
        <Link className="btn btn-primary" to="/providers/sign-in">
          Sign in
        </Link>
        <Link className="btn btn-secondary" to="/providers/sign-up">
          Open a provider account
        </Link>
        <span className="divider">or, for one school without an account</span>
        <Link className="btn btn-quiet" to="/providers/apply">
          Apply for one school
        </Link>
        <Link className="btn btn-quiet" to="/providers/status">
          Check an application's status
        </Link>
      </div>
    </Card>
  );
}

// --------------------------------------------------------------------------- account

const EMPTY_SIGN_UP: SignUpForm = { kind: "", name: "", cac_number: "", contact_name: "", email: "", phone: "" };

function SignUpPage() {
  const config = useConfig();
  const [f, setF] = useState<SignUpForm>(EMPTY_SIGN_UP);
  const [captcha, setCaptcha] = useState<string | null>(null);
  const [problems, setProblems] = useState<string[]>([]);
  const [done, setDone] = useState<string | null>(null);
  const act = useAction(async () => {
    const p = checkSignUp(f);
    setProblems(p);
    if (p.length) return;
    setDone((await signUp(STATE, f, captcha ?? "")).detail);
  });
  const set = (k: keyof SignUpForm) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value });
  if (done)
    return (
      <Card title="Check your email">
        <p role="status">{done}</p>
      </Card>
    );
  return (
    <Card title="Open a provider account">
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault();
          void act.run();
        }}
      >
        <Field label="You are">
          {(id) => (
            <select id={id} value={f.kind} onChange={set("kind")} required>
              <option value="">Choose…</option>
              {KINDS.map((k) => (
                <option key={k.value} value={k.value}>
                  {k.label}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label="Provider name" hint="The proprietor's, organisation's or your own name.">
          {(id) => <input id={id} value={f.name} onChange={set("name")} maxLength={200} required />}
        </Field>
        <Field label="CAC number" hint="Required for an organisation, e.g. RC 1234567.">
          {(id) => <input id={id} value={f.cac_number} onChange={set("cac_number")} maxLength={20} />}
        </Field>
        <Field label="Contact person">
          {(id) => <input id={id} value={f.contact_name} onChange={set("contact_name")} maxLength={200} autoComplete="name" required />}
        </Field>
        <Field label="Email" hint="This becomes your sign-in.">
          {(id) => <input id={id} type="email" value={f.email} onChange={set("email")} maxLength={254} autoComplete="email" required />}
        </Field>
        <Field label="Phone">
          {(id) => <input id={id} type="tel" value={f.phone} onChange={set("phone")} maxLength={32} autoComplete="tel" required />}
        </Field>
        <Captcha config={config} onToken={setCaptcha} />
        {problems.length > 0 && (
          <ul className="note-error" role="alert">
            {problems.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        )}
        <ErrorNote error={act.error} />
        <Button busy={act.busy} type="submit" disabled={!captcha}>
          Open the account
        </Button>
      </form>
    </Card>
  );
}

function ConfirmAccountPage() {
  const [params] = useSearchParams();
  const [code, setCode] = useState(params.get("code") ?? "");
  const [done, setDone] = useState<string | null>(null);
  const act = useAction(async () => setDone((await confirmAccount(STATE, code)).next_action));
  useEffect(() => {
    // The code is single-use: keep it out of the address bar and history.
    if (params.get("code")) window.history.replaceState(null, "", "/app/providers/verify");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  if (done)
    return (
      <Card title="Your account is open">
        <p role="status">{done}</p>
        <Link className="btn btn-primary" to="/providers/sign-in">
          Sign in
        </Link>
      </Card>
    );
  return (
    <Card title="Confirm your email">
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault();
          void act.run();
        }}
      >
        <Field label="Code from the email">
          {(id) => <input id={id} value={code} onChange={(e) => setCode(e.target.value)} autoComplete="off" required />}
        </Field>
        <ErrorNote error={act.error} />
        <Button busy={act.busy} type="submit">
          Confirm
        </Button>
      </form>
    </Card>
  );
}

function SignInPage() {
  const nav = useNavigate();
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [sent, setSent] = useState<string | null>(null);
  const [challenge, setChallenge] = useState<MfaChallenge | null>(null);
  const ask = useAction(async () => setSent((await askCode(STATE, email)).detail));
  const verify = useAction(async () => setChallenge(await sendCode(STATE, email, code)));
  if (challenge)
    return (
      <MfaStep
        challenge={challenge}
        done={async (t: Tokens) => {
          setSession(t);
          setScope(null);
          nav("/providers/portal", { replace: true });
        }}
      />
    );
  return (
    <Card title="Sign in">
      <p className="small">We email you a code; then you use your authenticator app. Both are needed.</p>
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault();
          void (sent ? verify.run() : ask.run());
        }}
      >
        <Field label="Your email">
          {(id) => <input id={id} type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" required readOnly={!!sent} />}
        </Field>
        {sent && (
          <>
            <p className="note-info" role="status">
              {sent}
            </p>
            <Field label="Code from the email">
              {(id) => (
                <input id={id} value={code} onChange={(e) => setCode(e.target.value)} inputMode="numeric" pattern="\d{6}" autoComplete="one-time-code" required />
              )}
            </Field>
          </>
        )}
        <ErrorNote error={ask.error ?? verify.error} />
        <Button busy={ask.busy || verify.busy} type="submit">
          {sent ? "Continue" : "Email me a code"}
        </Button>
      </form>
    </Card>
  );
}

// --------------------------------------------------------------------------- school form

export const EMPTY_SCHOOL = {
  name: "",
  lga: "",
  levels: "",
  address_line1: "",
  address_line2: "",
  town: "",
  postcode: "",
  phone: "",
  email: "",
};

function SchoolFields({ value, onChange, postcode }: { value: Record<string, string>; onChange: (v: Record<string, string>) => void; postcode?: string }) {
  const set = (k: string) => (e: React.ChangeEvent<HTMLInputElement>) => onChange({ ...value, [k]: e.target.value });
  const chosen = value.levels ? value.levels.split("; ") : [];
  const toggle = (lv: string) => {
    const next = chosen.includes(lv) ? chosen.filter((x) => x !== lv) : [...chosen, lv];
    onChange({ ...value, levels: LEVELS.filter((x) => next.includes(x)).join("; ") });
  };
  return (
    <>
      <Field label="School name">{(id) => <input id={id} value={value.name} onChange={set("name")} maxLength={200} required />}</Field>
      <fieldset className="row wrap">
        <legend>Levels offered</legend>
        {LEVELS.map((lv) => (
          <label key={lv}>
            <input type="checkbox" checked={chosen.includes(lv)} onChange={() => toggle(lv)} /> {lv}
          </label>
        ))}
      </fieldset>
      <Field label="Local government area" hint="For example Aba North.">
        {(id) => <input id={id} value={value.lga} onChange={set("lga")} maxLength={64} required />}
      </Field>
      <Field label="Address">{(id) => <input id={id} value={value.address_line1} onChange={set("address_line1")} maxLength={255} required />}</Field>
      <Field label="Address, second line">{(id) => <input id={id} value={value.address_line2} onChange={set("address_line2")} maxLength={255} />}</Field>
      <Field label="Town">{(id) => <input id={id} value={value.town} onChange={set("town")} maxLength={100} required />}</Field>
      <Field label="Postcode" hint={postcode ? `For example ${postcode}.` : undefined}>
        {(id) => <input id={id} value={value.postcode} onChange={set("postcode")} maxLength={16} required />}
      </Field>
      <Field label="School phone">{(id) => <input id={id} type="tel" value={value.phone} onChange={set("phone")} maxLength={32} />}</Field>
      <Field label="School email">{(id) => <input id={id} type="email" value={value.email} onChange={set("email")} maxLength={254} />}</Field>
    </>
  );
}

function ApplyPage() {
  const config = useConfig();
  const [school, setSchool] = useState<Record<string, string>>(EMPTY_SCHOOL);
  const [who, setWho] = useState({ proprietor_name: "", proprietor_email: "", proprietor_phone: "", cac_number: "" });
  const [captcha, setCaptcha] = useState<string | null>(null);
  const [done, setDone] = useState<{ reference: string; next_action: string } | null>(null);
  const act = useAction(async () => setDone(await applyWithoutAccount(STATE, { ...school, ...who }, captcha ?? "")));
  const set = (k: keyof typeof who) => (e: React.ChangeEvent<HTMLInputElement>) => setWho({ ...who, [k]: e.target.value });
  if (done)
    return (
      <Card title="Application received">
        <Dl rows={[["Your reference", <strong className="mono">{done.reference}</strong>]]} />
        <p role="status">{done.next_action}</p>
      </Card>
    );
  return (
    <Card title="Apply for one school" wide>
      <p className="small">To register several schools, or to upload documents and answer the regulator, open a provider account instead.</p>
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault();
          void act.run();
        }}
      >
        <SchoolFields value={school} onChange={setSchool} postcode={config?.postcode.example} />
        <h2>The proprietor</h2>
        <Field label="Name">{(id) => <input id={id} value={who.proprietor_name} onChange={set("proprietor_name")} maxLength={200} required />}</Field>
        <Field label="Email" hint="We send a link to confirm it.">
          {(id) => <input id={id} type="email" value={who.proprietor_email} onChange={set("proprietor_email")} maxLength={254} required />}
        </Field>
        <Field label="Phone">{(id) => <input id={id} type="tel" value={who.proprietor_phone} onChange={set("proprietor_phone")} maxLength={32} required />}</Field>
        <Field label="CAC number">{(id) => <input id={id} value={who.cac_number} onChange={set("cac_number")} maxLength={20} />}</Field>
        <Captcha config={config} onToken={setCaptcha} />
        <ErrorNote error={act.error} />
        <Button busy={act.busy} type="submit" disabled={!captcha}>
          Apply
        </Button>
      </form>
    </Card>
  );
}

function StatusPage() {
  const [ref, setRef] = useState("");
  const [email, setEmail] = useState("");
  const [out, setOut] = useState<PublicStatus | null>(null);
  const act = useAction(async () => setOut(await publicStatus(STATE, ref, email)));
  return (
    <Card title="Check an application">
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault();
          void act.run();
        }}
      >
        <Field label="Reference" hint="For example PSR-2026-000123.">
          {(id) => <input id={id} value={ref} onChange={(e) => setRef(e.target.value)} maxLength={20} required />}
        </Field>
        <Field label="Proprietor's email">
          {(id) => <input id={id} type="email" value={email} onChange={(e) => setEmail(e.target.value)} maxLength={254} required />}
        </Field>
        <ErrorNote error={act.error} />
        <Button busy={act.busy} type="submit">
          Check
        </Button>
      </form>
      {out && (
        <section className="stack" aria-label="Status">
          <Dl
            rows={[
              ["School", out.school_name],
              ["Status", statusLabel({ status: out.status, information_request: out.information_requested ? { message: "", asked_at: "" } : null })],
              ...(out.reason ? ([["Reason", out.reason]] as [string, ReactNode][]) : []),
            ]}
          />
          {out.next_action && <p className="note-info">{out.next_action}</p>}
        </section>
      )}
    </Card>
  );
}

function ConfirmApplicationPage() {
  const [params] = useSearchParams();
  const [ref] = useState(params.get("reference") ?? "");
  const [code, setCode] = useState(params.get("code") ?? "");
  const [done, setDone] = useState<string | null>(null);
  const act = useAction(async () => {
    const r = await confirmApplication(STATE, ref, code);
    setDone(r.next_action ?? "Your email is confirmed.");
  });
  useEffect(() => {
    if (params.get("code")) window.history.replaceState(null, "", "/app/providers/applications/verify");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return (
    <Card title="Confirm your application's email">
      {done ? (
        <p role="status">{done}</p>
      ) : (
        <form
          className="stack"
          onSubmit={(e) => {
            e.preventDefault();
            void act.run();
          }}
        >
          <Dl rows={[["Reference", <span className="mono">{ref || "—"}</span>]]} />
          <Field label="Code from the email">{(id) => <input id={id} value={code} onChange={(e) => setCode(e.target.value)} required />}</Field>
          <ErrorNote error={act.error} />
          <Button busy={act.busy} type="submit" disabled={!ref}>
            Confirm
          </Button>
        </form>
      )}
    </Card>
  );
}

// --------------------------------------------------------------------------- signed in

function Portal() {
  const nav = useNavigate();
  const me = useLoad(() => portal.me(), []);
  const out = useCallback(async () => {
    await signOut();
    nav("/providers", { replace: true });
  }, [nav]);
  if (!hasSession()) return <Navigate to="/providers/sign-in" replace />;
  if (me.loading && !me.data) return <Loading what="Opening your portal" />;
  if (me.error || !me.data) {
    clearSession();
    return <Navigate to="/providers/sign-in" replace />;
  }
  const p = me.data.provider;
  return (
    <>
      <a className="skip" href="#main">
        Skip to content
      </a>
      <header className="bar">
        <div className="bar-inner">
          <span className="brand">
            <Emblem code={STATE} size={34} />
            <span className="brand-name">
              Providers portal
              <span className="brand-line">{p.name}</span>
            </span>
          </span>
          <nav aria-label="Portal">
            <NavLink to="/providers/portal" end>
              Dashboard
            </NavLink>
            <NavLink to="/providers/portal/new-school">Add a school</NavLink>
          </nav>
          <div className="who">
            <span className="me">{p.contact_name}</span>
            <button className="link" onClick={() => void out()}>
              Sign out
            </button>
          </div>
        </div>
      </header>
      <main id="main" className="main">
        <Routes>
          <Route index element={<Dashboard counts={me.data.counts} reference={p.reference} />} />
          <Route path="new-school" element={<NewSchool />} />
          <Route path="applications/:ref" element={<ApplicationPage />} />
          <Route path="*" element={<Navigate to="/providers/portal" replace />} />
        </Routes>
      </main>
    </>
  );
}

function Dashboard({ counts, reference }: { counts: { applications: number; open: number; information_requested: number; schools: number }; reference: string }) {
  const apps = useLoad(() => portal.applications(), []);
  const schools = useLoad(() => portal.schools(), []);
  return (
    <div className="page">
      <PageHead eyebrow={`Provider ${reference}`} title="Your schools and applications">
        <Link className="btn btn-primary" to="/providers/portal/new-school">
          Add a school
        </Link>
      </PageHead>
      {counts.information_requested > 0 && (
        <p className="note-error" role="alert">
          The regulator needs more information on {counts.information_requested === 1 ? "one application" : `${counts.information_requested} applications`}.
          Open it below to answer.
        </p>
      )}
      <section className="tiles" aria-label="Summary">
        <div className="tile">
          <span className="tile-label">Approved schools</span>
          <strong className="tile-value">{counts.schools}</strong>
        </div>
        <div className="tile">
          <span className="tile-label">Applications open</span>
          <strong className="tile-value">{counts.open}</strong>
        </div>
        <div className="tile">
          <span className="tile-label">All applications</span>
          <strong className="tile-value">{counts.applications}</strong>
        </div>
      </section>
      <section className="panel stack" aria-label="Approved schools">
        <h2>Approved schools</h2>
        {schools.error && <ErrorNote error={schools.error} />}
        {schools.data && schools.data.items.length === 0 && <Empty title="No approved schools yet">Approved applications appear here.</Empty>}
        {schools.data && schools.data.items.length > 0 && (
          <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>School</th>
                <th>Code</th>
                <th>LGA</th>
                <th>
                  <span className="sr">Workspace</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {schools.data.items.map((s) => (
                <tr key={s.institution_id}>
                  <td>{s.name}</td>
                  <td className="mono">{s.institution_code}</td>
                  <td>{s.lga}</td>
                  <td>
                    <OpenWorkspace id={s.institution_id} name={s.name} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          </div>
        )}
      </section>
      <Billing />
      <Administrators />
      <section className="panel stack" aria-label="Applications">
        <h2>Applications</h2>
        {apps.loading && !apps.data && <Loading />}
        {apps.error && <ErrorNote error={apps.error} />}
        {apps.data && apps.data.items.length === 0 && <Empty title="No applications yet">Add your first school to apply.</Empty>}
        {apps.data && apps.data.items.length > 0 && (
          <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Reference</th>
                <th>School</th>
                <th>Status</th>
                <th>Next</th>
              </tr>
            </thead>
            <tbody>
              {apps.data.items.map((a) => (
                <tr key={a.reference}>
                  <td className="mono">
                    <Link to={`/providers/portal/applications/${a.reference}`}>{a.reference}</Link>
                  </td>
                  <td>{a.school.name}</td>
                  <td>
                    <Status value={a.information_request ? "requested" : a.status} /> <span className="small">{statusLabel(a)}</span>
                  </td>
                  <td className="small">{a.status === "rejected" ? a.decision_note : dueText(a) ?? ""}</td>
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

/** A session in the school's own tenant, as its administrator. This tab leaves the portal:
 * the portal session is ended first, so only one session is live here. */
function OpenWorkspace({ id, name }: { id: string; name: string }) {
  const act = useAction(async () => {
    const t = await portal.workspace(id);
    // Not signed out: the workspace lives only while the portal session it was opened from does,
    // and signing out of the workspace ends both (ADR-062).
    clearSession();
    setSession(t);
    setScope(null);
    window.location.assign("/app/");
  });
  return (
    <>
      <Button kind="secondary" busy={act.busy} onClick={() => void act.run()} aria-label={`Open the workspace of ${name}`}>
        Open workspace
      </Button>
      <ErrorNote error={act.error} />
    </>
  );
}

function NewSchool() {
  const nav = useNavigate();
  const [school, setSchool] = useState<Record<string, string>>(EMPTY_SCHOOL);
  const act = useAction(async () => {
    const r = await portal.addSchool(school);
    nav(`/providers/portal/applications/${r.reference}`);
  });
  return (
    <div className="page narrow">
      <PageHead eyebrow="New application" title="Add a school" />
      <p className="small">Your provider's details are used as the proprietor's. Once submitted, add the supporting documents.</p>
      <form
        className="stack panel"
        onSubmit={(e) => {
          e.preventDefault();
          void act.run();
        }}
      >
        <SchoolFields value={school} onChange={setSchool} postcode="450001" />
        <ErrorNote error={act.error} />
        <Button busy={act.busy} type="submit">
          Apply
        </Button>
      </form>
    </div>
  );
}

function ApplicationPage() {
  const { ref = "" } = useParams();
  const a = useLoad(() => portal.application(ref), [ref]);
  if (a.loading && !a.data) return <Loading />;
  if (a.error || !a.data) return <ErrorNote error={a.error} />;
  const app = a.data;
  return (
    <div className="page">
      <PageHead eyebrow={app.reference} title={app.school.name}>
        <Status value={app.information_request ? "requested" : app.status} />
      </PageHead>
      <Dl
        rows={[
          ["Status", statusLabel(app)],
          ["Regulator", app.regulator],
          ["Levels", app.school.levels.join(", ")],
          ["Address", app.school.full_address],
          ...(dueText(app) ? ([["Regulator's step", dueText(app)]] as [string, ReactNode][]) : []),
          ...(app.status === "rejected" ? ([["Reason", app.decision_note]] as [string, ReactNode][]) : []),
        ]}
      />
      {app.fee && <Fee app={app} />}
      {app.information_request && <Answer app={app} done={a.reload} />}
      <Documents app={app} done={a.reload} />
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

function Answer({ app, done }: { app: Application; done: () => void }) {
  const [text, setText] = useState("");
  const act = useAction(async () => {
    await portal.answer(app.reference, text);
    setText("");
    done();
  });
  return (
    <section className="panel stack" aria-label="The regulator's request">
      <h2>The regulator asks</h2>
      <blockquote>{app.information_request!.message}</blockquote>
      <p className="small">Upload any documents below, then answer. The review restarts when you answer.</p>
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault();
          void act.run();
        }}
      >
        <Field label="Your answer">
          {(id) => <textarea id={id} value={text} onChange={(e) => setText(e.target.value)} maxLength={2000} rows={4} required />}
        </Field>
        <ErrorNote error={act.error} />
        <Button busy={act.busy} type="submit">
          Send the answer
        </Button>
      </form>
    </section>
  );
}

function Documents({ app, done }: { app: Application; done: () => void }) {
  const [kind, setKind] = useState("cac_certificate");
  const [file, setFile] = useState<File | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const up = useAction(async () => {
    if (!file) return;
    const p = checkFile(file);
    setProblem(p);
    if (p) return;
    const r = await portal.upload(app.reference, kind, file);
    setNote(r.next_action);
    setFile(null);
    done();
  });
  const get = useAction(async (id: string) => {
    const f = await download(`/v1/provider/applications/${encodeURIComponent(app.reference)}/documents/${encodeURIComponent(id)}`);
    saveBlob(f.blob, f.name);
  });
  return (
    <section className="panel stack" aria-label="Supporting documents">
      <h2>Supporting documents</h2>
      {app.documents.length === 0 ? (
        <Empty title="No documents yet">Add your CAC certificate, premises and safety documents.</Empty>
      ) : (
        <ul className="list">
          {app.documents.map((d) => (
            <li key={d.id} className="row wrap">
              <strong>{DOC_KINDS.find((k) => k.value === d.kind)?.label ?? d.kind}</strong> <span>{d.filename}</span>{" "}
              <span className="small muted">{size(d.size)}</span> <Status value={d.scan_status === "clean" ? "verified" : d.scan_status} />
              {d.scan_status === "clean" && (
                <button className="link" onClick={() => void get.run(d.id)}>
                  Download
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      <ErrorNote error={get.error} />
      {isOpen(app.status) && (
        <form
          className="stack"
          onSubmit={(e) => {
            e.preventDefault();
            void up.run();
          }}
        >
          <Field label="Document type">
            {(id) => (
              <select id={id} value={kind} onChange={(e) => setKind(e.target.value)}>
                {DOC_KINDS.map((k) => (
                  <option key={k.value} value={k.value}>
                    {k.label}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Field label="File" hint="PDF, JPEG or PNG, up to 10 MB. Every file is checked for malware before anyone can open it.">
            {(id) => <input id={id} type="file" accept={ACCEPT} onChange={(e) => setFile(e.target.files?.[0] ?? null)} required />}
          </Field>
          {problem && (
            <p className="note-error" role="alert">
              {problem}
            </p>
          )}
          {note && <p className="note-info">{note}</p>}
          <ErrorNote error={up.error} />
          <Button busy={up.busy} type="submit" disabled={!file}>
            Upload
          </Button>
        </form>
      )}
    </section>
  );
}

/** Fees, collections and arrears across the provider's own schools (ADR-055): totals only. */
function Billing() {
  const b = useLoad(() => portal.billing(), []);
  if (!b.data || b.data.items.length === 0) return null;
  return (
    <section className="panel stack" aria-label="Fees across your schools">
      <h2>Fees across your schools</h2>
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th>School</th>
              <th className="num">Invoiced</th>
              <th className="num">Collected</th>
              <th className="num">Outstanding</th>
              <th className="num">Overdue</th>
            </tr>
          </thead>
          <tbody>
            {b.data.items.map((r) => (
              <tr key={r.institution_id}>
                <td>{r.name}</td>
                <td className="num">{naira(r.invoiced_minor)}</td>
                <td className="num">{naira(r.collected_minor)}</td>
                <td className="num">{naira(r.outstanding_minor)}</td>
                <td className="num">{naira(r.overdue_minor)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="small muted">Each school runs its own fees and receives payments into its own account from its workspace.</p>
    </section>
  );
}

/** The regulator's registration fee, paid online into the regulator's account. */
function Fee({ app }: { app: Application }) {
  const pay = useAction(async () => {
    const r = await portal.payFee(app.reference);
    window.location.assign(r.authorization_url); // the gateway's own page
  });
  const fee = app.fee!;
  return (
    <section className="panel stack" aria-label="Registration fee">
      <h2>Registration fee</h2>
      <Dl rows={[["Amount", naira(fee.amount_minor)], ["Status", fee.paid ? "Paid" : "Not paid yet: needed before approval"]]} />
      {!fee.paid && isOpen(app.status) && (
        <>
          <Button busy={pay.busy} onClick={() => void pay.run()}>
            Pay {naira(fee.amount_minor)}
          </Button>
          <ErrorNote error={pay.error} />
        </>
      )}
    </section>
  );
}

/** The provider's administrators: invite a colleague (they confirm by email, then sign in with an
 * emailed code and an authenticator app), remove one, never yourself. */
function Administrators() {
  const list = useLoad(() => portal.administrators(), []);
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [reasons, setReasons] = useState<Record<string, string>>({});
  const invite = useAction(() => portal.invite(name.trim(), email.trim()), () => (setName(""), setEmail(""), list.reload()));
  const remove = useAction((id: string) => portal.removeAdministrator(id, reasons[id] ?? ""), () => list.reload());
  return (
    <section className="panel stack" aria-label="Administrators">
      <h2>Administrators</h2>
      <p className="small muted">Everyone here signs in with a code sent to their address and an authenticator app. Every change is recorded.</p>
      <ErrorNote error={list.error ?? invite.error ?? remove.error} />
      {list.data && (
        <ul className="list">
          {list.data.items.map((a) => (
            <li key={a.id ?? "founding"}>
              <strong>{a.name}</strong> · {a.email} · {ADMIN_STATUS[a.status]}
              {a.is_you && " (you)"}
              {a.removal_reason && <span className="small muted"> · {a.removal_reason}</span>}
              {a.id && !a.is_you && a.status !== "removed" && (
                <div className="filters">
                  <Field label={`Why remove ${a.name}`}>
                    {(id) => <input id={id} value={reasons[a.id!] ?? ""} maxLength={300} onChange={(e) => setReasons({ ...reasons, [a.id!]: e.target.value })} />}
                  </Field>
                  <Button kind="danger" busy={remove.busy} disabled={(reasons[a.id] ?? "").trim().length < 5} onClick={() => remove.run(a.id!)}>
                    {a.status === "active" ? `Remove ${a.name}` : `Withdraw the invitation to ${a.name}`}
                  </Button>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
      <div className="filters">
        <Field label="Colleague's name">{(id) => <input id={id} value={name} maxLength={200} onChange={(e) => setName(e.target.value)} />}</Field>
        <Field label="Their email address">{(id) => <input id={id} type="email" value={email} maxLength={254} onChange={(e) => setEmail(e.target.value)} />}</Field>
      </div>
      <div>
        <Button busy={invite.busy} disabled={name.trim().length < 3 || !email.includes("@")} onClick={() => invite.run()}>
          Invite administrator
        </Button>
      </div>
    </section>
  );
}

