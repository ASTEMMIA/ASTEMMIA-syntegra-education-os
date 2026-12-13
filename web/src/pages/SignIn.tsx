import { useEffect, useState } from "react";
import { useNavigate } from "react-router";
import { devLogin, emailCode, finishSso, mfa, providers, smsCode, verifyEmailCode, verifySmsCode, type MfaChallenge, type Provider, type Tokens } from "../api";
import { useSession } from "../session";
import { Button, ErrorNote, Field, Loading, useAction } from "../components/ui";
import { Emblem } from "../components/Emblem";

const TENANT_KEY = "syn.tenant";

function lastTenant(): string {
  try {
    return localStorage.getItem(TENANT_KEY) ?? "NG-AB";
  } catch {
    return "NG-AB";
  }
}

export function SignIn() {
  const s = useSession();
  const [tenant, setTenant] = useState(lastTenant());
  const [login, setLogin] = useState("");
  const [idps, setIdps] = useState<Provider[]>([]);
  const act = useAction(async () => {
    try {
      localStorage.setItem(TENANT_KEY, tenant.trim().toUpperCase());
    } catch {
      /* ignore */
    }
    await s.signedIn(await devLogin(tenant, login));
  });

  useEffect(() => {
    if (tenant.trim().length < 2) return;
    const t = setTimeout(() => providers(tenant).then(setIdps, () => setIdps([])), 300);
    return () => clearTimeout(t);
  }, [tenant]);

  return (
    <main className="signin" id="main">
      <div className="signin-card">
        <Emblem code={tenant} size={120} className="signin-emblem" />
        <span className="eyebrow">Syntegra Education</span>
        <span className="brand-line signin-line">Engage EdTech</span>
        <h1>Sign in</h1>
        {s.ended && <p className="note-info">Your session ended. Sign in again to carry on.</p>}
        <Field label="Organisation code" hint="For Abia State this is NG-AB.">
          {(id) => <input id={id} value={tenant} onChange={(e) => setTenant(e.target.value)} autoComplete="organization" />}
        </Field>
        {idps.length > 0 && (
          <div className="stack">
            {idps.map((p) => (
              <a
                key={p.key}
                className="btn btn-primary"
                href={`/v1/auth/oidc/${encodeURIComponent(p.key)}/start?tenant=${encodeURIComponent(tenant.trim().toUpperCase())}`}
              >
                Sign in with {p.name}
              </a>
            ))}
            <span className="divider">or, on a development server</span>
          </div>
        )}
        <ParentSignIn tenant={tenant} />
        <a className="btn btn-quiet" href="/app/providers">
          Private school providers: register or sign in
        </a>
        <span className="divider">staff</span>
        <form
          className="stack"
          onSubmit={(e) => {
            e.preventDefault();
            void act.run();
          }}
        >
          <Field label="Login (development sign-in)">
            {(id) => (
              <input id={id} value={login} onChange={(e) => setLogin(e.target.value)} autoComplete="username" placeholder="records@central.example" required />
            )}
          </Field>
          <ErrorNote error={act.error} />
          <Button busy={act.busy} type="submit">
            Sign in
          </Button>
        </form>
      </div>
    </main>
  );
}

/** Parents sign in with a 6-digit code sent to their email address (ADR-030) or, where text
 * messages are switched on, to their phone (ADR-034). */
function ParentSignIn({ tenant }: { tenant: string }) {
  const s = useSession();
  const [open, setOpen] = useState(false);
  const [by, setBy] = useState<"email" | "sms">("email");
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [sent, setSent] = useState(false);
  const ask = useAction(async () => {
    await (by === "email" ? emailCode(tenant, email) : smsCode(tenant, email));
    setSent(true);
  });
  const verify = useAction(async () =>
    s.signedIn(await (by === "email" ? verifyEmailCode(tenant, email, code) : verifySmsCode(tenant, email, code))),
  );
  if (!open)
    return (
      <Button kind="secondary" onClick={() => setOpen(true)}>
        I am a parent, guardian or student
      </Button>
    );
  return (
    <form
      className="stack panel-soft"
      onSubmit={(e) => {
        e.preventDefault();
        void (sent ? verify.run() : ask.run());
      }}
    >
      <h2>Parents, guardians and students</h2>
      {!sent && (
        <div className="row wrap small" role="group" aria-label="Send the code by">
          <label>
            <input type="radio" name="by" checked={by === "email"} onChange={() => (setBy("email"), setEmail(""))} /> Email
          </label>
          <label>
            <input type="radio" name="by" checked={by === "sms"} onChange={() => (setBy("sms"), setEmail(""))} /> Text message
          </label>
        </div>
      )}
      {by === "email" ? (
        <Field label="Your email address" hint="The one you gave the school.">
          {(id) => (
            <input id={id} type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" required readOnly={sent} />
          )}
        </Field>
      ) : (
        <Field label="Your phone number" hint="The one you gave the school, e.g. 0803 123 4567.">
          {(id) => (
            <input id={id} type="tel" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="tel" required readOnly={sent} />
          )}
        </Field>
      )}
      {sent && (
        <>
          <p className="note-info" role="status">
            If this {by === "email" ? "address" : "number"} has a parent or student account, a 6-digit code is on its way. It works once, for 10 minutes.
          </p>
          <Field label="6-digit code">
            {(id) => (
              <input id={id} value={code} onChange={(e) => setCode(e.target.value)} inputMode="numeric" pattern="[0-9]{6}" maxLength={6} autoComplete="one-time-code" required />
            )}
          </Field>
        </>
      )}
      <ErrorNote error={ask.error ?? verify.error} />
      <Button busy={ask.busy || verify.busy} type="submit">
        {sent ? "Sign in with the code" : by === "email" ? "Email me a code" : "Text me a code"}
      </Button>
      {sent && (
        <button
          type="button"
          className="link"
          onClick={() => {
            setSent(false);
            setCode("");
          }}
        >
          Use a different {by === "email" ? "address" : "number"}, or send a new code
        </button>
      )}
    </form>
  );
}

/** Where the identity provider sends the browser back (set SYNTEGRA_OIDC_REDIRECT_URI to it). */
export function SsoCallback() {
  const s = useSession();
  const nav = useNavigate();
  const [challenge, setChallenge] = useState<MfaChallenge | null>(null);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    window.history.replaceState(null, "", "/app/sso/callback"); // the code is single-use: drop it
    finishSso(params).then(
      async (r) => {
        if ("mfa_required" in r) setChallenge(r);
        else {
          await s.signedIn(r);
          nav("/", { replace: true });
        }
      },
      setError,
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (error)
    return (
      <main className="signin" id="main">
        <div className="signin-card">
          <h1>Sign-in did not finish</h1>
          <ErrorNote error={error} />
          <a className="btn btn-secondary" href="/app/">
            Start again
          </a>
        </div>
      </main>
    );
  if (!challenge) return <Loading what="Finishing sign-in" />;
  return (
    <MfaStep
      challenge={challenge}
      done={async (t) => {
        await s.signedIn(t);
        nav("/", { replace: true });
      }}
    />
  );
}

export function MfaStep({ challenge, done }: { challenge: MfaChallenge; done: (t: Tokens) => Promise<void> }) {
  const [code, setCode] = useState("");
  const [setup, setSetup] = useState<{ secret: string; otpauth_uri: string } | null>(null);
  const [recovery, setRecovery] = useState<string[] | null>(null);
  const [tokens, setTokens] = useState<Tokens | null>(null);
  const start = useAction(async () => setSetup(await mfa("enrolment", { mfa_token: challenge.mfa_token })));
  const verify = useAction(async () => {
    if (challenge.enrolment_required) {
      const r = await mfa("enrolment/confirm", { mfa_token: challenge.mfa_token, code: code.trim() });
      setRecovery(r.recovery_codes);
      setTokens(r);
    } else {
      await done(await mfa("verify", { mfa_token: challenge.mfa_token, code: code.trim() }));
    }
  });

  if (recovery && tokens)
    return (
      <main className="signin" id="main">
        <div className="signin-card">
          <h1>Save your recovery codes</h1>
          <p>Each code works once if you lose your phone. Keep them somewhere safe; they are not shown again.</p>
          <ul className="codes mono">
            {recovery.map((c) => (
              <li key={c}>{c}</li>
            ))}
          </ul>
          <Button onClick={() => void done(tokens)}>I have saved them</Button>
        </div>
      </main>
    );

  return (
    <main className="signin" id="main">
      <div className="signin-card">
        <h1>{challenge.enrolment_required ? "Set up your authenticator app" : "Enter your code"}</h1>
        {challenge.enrolment_required && !setup && (
          <>
            <p>Your organisation asks for a second step at sign-in. You need an authenticator app on your phone.</p>
            <ErrorNote error={start.error} />
            <Button busy={start.busy} onClick={() => void start.run()}>
              Set it up
            </Button>
          </>
        )}
        {setup && (
          <div className="stack">
            <p>In your authenticator app, add an account and type this key:</p>
            <p className="key mono">{setup.secret.replace(/(.{4})/g, "$1 ").trim()}</p>
          </div>
        )}
        {(!challenge.enrolment_required || setup) && (
          <form
            className="stack"
            onSubmit={(e) => {
              e.preventDefault();
              void verify.run();
            }}
          >
            <Field label="6-digit code" hint={challenge.enrolment_required ? undefined : "Or one of your recovery codes."}>
              {(id) => <input id={id} value={code} onChange={(e) => setCode(e.target.value)} inputMode="numeric" autoComplete="one-time-code" required />}
            </Field>
            <ErrorNote error={verify.error} />
            <Button busy={verify.busy} type="submit">
              Continue
            </Button>
          </form>
        )}
      </div>
    </main>
  );
}
