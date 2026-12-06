/**
 * The CBT kiosk for entrance examinations (ADR-045). A child aged 9-11 signs in with the
 * examination number and PIN from the slip: no account, no password. One question at a time,
 * large text, a question navigator, flags for "come back to this", a countdown per section,
 * and the computer hands the section in when the time is up. Families can also check a
 * published result here with the same slip.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { toError } from "../api";
import { ErrorNote } from "../components/ui";
import { familyText } from "./Entrance";

const LETTERS = "ABCDE";

interface KioskSection {
  id: string;
  name: string;
  paper: number;
  minutes: number;
  items: number;
  state: "not_started" | "in_progress" | "submitted";
}

interface Start {
  token: string;
  name: string;
  number: string;
  exam: string;
  sections: KioskSection[];
}

interface KioskItem {
  id: string;
  number: number;
  stem: string;
  options: string[];
  theory: boolean;
  max_marks: number;
  choice: number | null;
  text: string | null;
  flagged: boolean;
}

interface Paper {
  section_id: string;
  name: string;
  minutes: number;
  deadline: string;
  seconds_left: number;
  submitted: boolean;
  auto_submitted: boolean;
  answered: number;
  items: KioskItem[];
}

interface Result {
  exam: string;
  number: string;
  name: string;
  status: string;
  published: boolean;
  total: string | null;
  outcome: string | null;
  placed_at: string | null;
  interview: boolean;
  application: string | null;
}

/** Minutes and seconds, as a child reads a clock: 5:07. */
export function clock(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

/** Words in a composition, counted the way a teacher would. */
export function wordCount(text: string): number {
  return text.trim() ? text.trim().split(/\s+/).length : 0;
}

async function call<T>(path: string, init: RequestInit & { token?: string; tenant?: string } = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (init.body) headers["Content-Type"] = "application/json";
  if (init.token) headers["X-CBT-Token"] = init.token;
  if (init.tenant) headers["X-Tenant"] = init.tenant;
  let r: Response;
  try {
    r = await fetch(path, { ...init, headers });
  } catch {
    throw new Error("The computer cannot reach the examination server. Put your hand up.");
  }
  if (!r.ok) throw await toError(r);
  return (await r.json()) as T;
}

export function CbtKiosk() {
  const [tenant, setTenant] = useState(() => new URLSearchParams(window.location.search).get("t") ?? "");
  const [who, setWho] = useState<Start | null>(null);
  const [result, setResult] = useState<Result | null>(null);
  const [section, setSection] = useState<string | null>(null);
  return (
    <div className="cbt">
      <header className="cbt-bar">
        <strong>Entrance examination</strong>
        {who && (
          <span>
            {who.name} · {who.number}
          </span>
        )}
      </header>
      <main className="cbt-main" id="main">
        {!who && !result && <SignIn tenant={tenant} setTenant={setTenant} started={setWho} checked={setResult} />}
        {result && <ResultCard result={result} back={() => setResult(null)} />}
        {who && !section && <Sections who={who} open={setSection} finish={() => setWho(null)} />}
        {who && section && (
          <Sitting
            who={who}
            tenant={tenant}
            sectionId={section}
            done={(p) => {
              setWho({ ...who, sections: who.sections.map((x) => (x.id === p.section_id ? { ...x, state: "submitted" } : x)) });
              setSection(null);
            }}
          />
        )}
      </main>
    </div>
  );
}

function SignIn({
  tenant,
  setTenant,
  started,
  checked,
}: {
  tenant: string;
  setTenant: (t: string) => void;
  started: (s: Start) => void;
  checked: (r: Result) => void;
}) {
  const [number, setNumber] = useState("");
  const [pin, setPin] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const go = async (what: "start" | "result") => {
    setBusy(true);
    setError(null);
    try {
      const body = JSON.stringify({ tenant_code: tenant.trim(), number: number.trim().toUpperCase(), pin: pin.trim() });
      if (what === "start") started(await call<Start>("/v1/cbt/start", { method: "POST", body }));
      else checked(await call<Result>("/v1/cbt/result", { method: "POST", body }));
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };
  return (
    <form
      className="cbt-card stack"
      aria-label="Sign in to the examination"
      onSubmit={(e) => {
        e.preventDefault();
        void go("start");
      }}
    >
      <h1>Welcome</h1>
      <p>Type the examination number and the PIN from your slip.</p>
      <label className="cbt-field">
        State or school code
        <input value={tenant} required autoComplete="off" onChange={(e) => setTenant(e.target.value)} />
      </label>
      <label className="cbt-field">
        Examination number
        <input value={number} required autoComplete="off" autoCapitalize="characters" onChange={(e) => setNumber(e.target.value)} />
      </label>
      <label className="cbt-field">
        PIN
        <input value={pin} required inputMode="numeric" pattern="\d{6}" maxLength={6} autoComplete="off" onChange={(e) => setPin(e.target.value)} />
      </label>
      <ErrorNote error={error} />
      <button className="cbt-btn" type="submit" disabled={busy}>
        {busy ? "Please wait…" : "Start"}
      </button>
      <button className="cbt-link" type="button" disabled={busy} onClick={() => void go("result")}>
        Check a result instead
      </button>
    </form>
  );
}

function ResultCard({ result, back }: { result: Result; back: () => void }) {
  return (
    <section className="cbt-card stack" aria-label="Result">
      <h1>{result.name}</h1>
      <p>{result.exam}</p>
      <p className="cbt-big">{familyText(result)}</p>
      {result.total && <p>Score: {result.total}%</p>}
      {result.application && <p>Admission reference: {result.application}</p>}
      <button className="cbt-btn" type="button" onClick={back}>
        Finish
      </button>
    </section>
  );
}

function Sections({ who, open, finish }: { who: Start; open: (id: string) => void; finish: () => void }) {
  const left = who.sections.filter((x) => x.state !== "submitted");
  return (
    <section className="cbt-card stack" aria-label="Your papers">
      <h1>Hello, {who.name.split(" ")[0]}</h1>
      <p>{who.exam}</p>
      <ol className="cbt-sections">
        {who.sections.map((x) => (
          <li key={x.id}>
            <span>
              <strong>{x.name}</strong>
              <br />
              {x.items} questions · {x.minutes} minutes
            </span>
            {x.state === "submitted" ? (
              <span className="cbt-done">Handed in ✓</span>
            ) : (
              <button className="cbt-btn" type="button" onClick={() => open(x.id)}>
                {x.state === "in_progress" ? "Carry on" : "Begin"}
              </button>
            )}
          </li>
        ))}
      </ol>
      {left.length === 0 && (
        <>
          <p className="cbt-big">You have finished. Well done!</p>
          <button className="cbt-btn" type="button" onClick={finish}>
            Sign out
          </button>
        </>
      )}
    </section>
  );
}

function Sitting({ who, tenant, sectionId, done }: { who: Start; tenant: string; sectionId: string; done: (p: Paper) => void }) {
  const [paper, setPaper] = useState<Paper | null>(null);
  const [at, setAt] = useState(0);
  const [left, setLeft] = useState(0);
  const [error, setError] = useState<unknown>(null);
  const [confirm, setConfirm] = useState(false);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const ends = useRef(0);
  const handing = useRef(false);
  const auth = { token: who.token, tenant };
  const base = `/v1/cbt/sections/${sectionId}`;

  const load = useCallback((p: Paper) => {
    setPaper(p);
    ends.current = Date.now() + p.seconds_left * 1000;
    setLeft(p.seconds_left);
  }, []);

  useEffect(() => {
    call<Paper>(base, auth).then(load, setError);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sectionId]);

  const handIn = useCallback(async () => {
    if (handing.current) return;
    handing.current = true;
    try {
      done(await call<Paper>(`${base}/submit`, { ...auth, method: "POST" }));
    } catch (e) {
      handing.current = false;
      setError(e);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [base]);

  useEffect(() => {
    if (!paper || paper.submitted) return;
    const t = window.setInterval(() => {
      const s = Math.round((ends.current - Date.now()) / 1000);
      setLeft(s);
      if (s <= 0) void handIn();
    }, 1000);
    return () => window.clearInterval(t);
  }, [paper, handIn]);

  if (error && !paper) return <ErrorNote error={error} />;
  if (!paper) return <p className="cbt-big">Getting your questions ready…</p>;
  if (paper.submitted) {
    return (
      <section className="cbt-card stack">
        <p className="cbt-big">{paper.auto_submitted ? "Time is up. Your answers have been handed in." : "This section has been handed in."}</p>
        <button className="cbt-btn" type="button" onClick={() => done(paper)}>
          Back to my papers
        </button>
      </section>
    );
  }
  const item = paper.items[at]!; // a section always has questions (at least five) once open
  const save = async (body: { choice?: number | null; text?: string | null; flagged?: boolean }) => {
    setError(null);
    try {
      load(
        await call<Paper>(`${base}/answers/${item.id}`, {
          ...auth,
          method: "PUT",
          body: JSON.stringify({ choice: item.choice, text: item.text, flagged: item.flagged, ...body }),
        }),
      );
    } catch (e) {
      setError(e);
    }
  };
  const saveText = async () => {
    const t = draft[item.id];
    if (t !== undefined && t !== (item.text ?? "")) await save({ text: t });
  };
  const move = async (n: number) => {
    if (item.theory) await saveText();
    setAt(n);
  };
  const answered = (i: KioskItem) => (i.theory ? !!(draft[i.id] ?? i.text ?? "").trim() : i.choice !== null);
  const blank = paper.items.filter((i) => !answered(i)).length;
  const words = wordCount(draft[item.id] ?? item.text ?? "");
  return (
    <section className="cbt-sitting" aria-label={paper.name}>
      <div className="cbt-top">
        <h1>{paper.name}</h1>
        <div className={`cbt-clock${left <= 300 ? " cbt-clock-low" : ""}`} role="timer" aria-live={left <= 300 ? "polite" : "off"} aria-label={`Time left ${clock(left)}`}>
          {clock(left)}
        </div>
      </div>
      <nav className="cbt-nav" aria-label="Questions">
        {paper.items.map((i, n) => (
          <button
            key={i.id}
            type="button"
            className={`cbt-q${n === at ? " cbt-q-now" : ""}${answered(i) ? " cbt-q-done" : ""}${i.flagged ? " cbt-q-flag" : ""}`}
            aria-current={n === at ? "step" : undefined}
            aria-label={`Question ${i.number}${answered(i) ? ", answered" : ""}${i.flagged ? ", flagged" : ""}`}
            onClick={() => void move(n)}
          >
            {i.number}
          </button>
        ))}
      </nav>
      <article className="cbt-card stack">
        <p className="cbt-count">
          Question {item.number} of {paper.items.length}
        </p>
        <p className="cbt-stem">{item.stem}</p>
        {item.theory ? (
          <>
            <textarea
              className="cbt-text"
              rows={10}
              aria-label="Your answer"
              value={draft[item.id] ?? item.text ?? ""}
              onChange={(e) => setDraft({ ...draft, [item.id]: e.target.value })}
              onBlur={() => void saveText()}
            />
            <p className="cbt-count">
              {words} words{item.max_marks ? ` · ${item.max_marks} marks` : ""}
            </p>
          </>
        ) : (
          <fieldset className="cbt-options">
            <legend className="sr">Choose one answer</legend>
            {item.options.map((o, k) => (
              <label key={k} className={`cbt-option${item.choice === k ? " cbt-option-on" : ""}`}>
                <input type="radio" name={`q-${item.id}`} checked={item.choice === k} onChange={() => void save({ choice: k })} />
                <span className="cbt-letter">{LETTERS[k]}</span> {o}
              </label>
            ))}
          </fieldset>
        )}
        <label className="cbt-flag">
          <input type="checkbox" checked={item.flagged} onChange={(e) => void save({ flagged: e.target.checked })} /> Come back to this question
        </label>
        <ErrorNote error={error} />
        <div className="cbt-row">
          <button className="cbt-btn cbt-btn-quiet" type="button" disabled={at === 0} onClick={() => void move(at - 1)}>
            ← Back
          </button>
          {at < paper.items.length - 1 ? (
            <button className="cbt-btn" type="button" onClick={() => void move(at + 1)}>
              Next →
            </button>
          ) : (
            <button
              className="cbt-btn"
              type="button"
              onClick={async () => {
                if (item.theory) await saveText();
                setConfirm(true);
              }}
            >
              Hand in
            </button>
          )}
        </div>
      </article>
      {confirm && (
        <div className="cbt-card stack" role="alertdialog" aria-label="Hand in this section?">
          <p className="cbt-big">Hand in {paper.name}?</p>
          <p>{blank ? `You have not answered ${blank} question${blank === 1 ? "" : "s"}.` : "You have answered every question."} You cannot change your answers after this.</p>
          <div className="cbt-row">
            <button className="cbt-btn cbt-btn-quiet" type="button" onClick={() => setConfirm(false)}>
              Go back and check
            </button>
            <button className="cbt-btn" type="button" onClick={() => void handIn()}>
              Yes, hand it in
            </button>
          </div>
        </div>
      )}
    </section>
  );
}
