import { useEffect, useRef, useState } from "react";
import { toError } from "../api";
import { Captcha } from "../components/Captcha";
import type { FormConfig } from "../providers";

/* The school's website enquiry form (ADR-062, SMIS-ADM-003). A school links to it from its own
 * site: /app/enquire?school=<id>&state=NG-AB&accent=%23005a9c. It is not framed (the app's
 * Content-Security-Policy forbids framing, against clickjacking); the accent colour matches the
 * school's branding and is accepted only as a six-digit hex colour. */

interface Form {
  school_name: string;
  years: { code: string; name: string }[];
  sources: string[];
  captcha: Pick<FormConfig, "captcha_provider" | "captcha_site_key" | "captcha_script_url">;
}

export function accentOf(value: string | null): string | null {
  return value && /^#[0-9a-fA-F]{6}$/.test(value) ? value : null;
}

export function EnquirePage() {
  const q = new URLSearchParams(window.location.search);
  const school = q.get("school") ?? "";
  const state = (q.get("state") ?? "").replace(/[^A-Za-z-]/g, "").slice(0, 16);
  const accent = accentOf(q.get("accent"));
  const root = useRef<HTMLDivElement>(null);
  const [form, setForm] = useState<Form | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [f, setF] = useState({ year_code: "", child_given_name: "", child_family_name: "", child_date_of_birth: "", guardian_name: "", guardian_phone: "", guardian_email: "", heard_about_us: "", message: "", prospectus_requested: false });
  const [captcha, setCaptcha] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<string | null>(null);
  const base = `/v1/public/${encodeURIComponent(state)}/institutions/${encodeURIComponent(school)}`;
  useEffect(() => {
    if (accent) root.current?.style.setProperty("--accent", accent);
  }, [accent]);
  useEffect(() => {
    if (!school || !state) {
      setError("This link is incomplete. Ask the school for its enquiry link.");
      return;
    }
    void fetch(`${base}/enquiry-form`, { headers: { Accept: "application/json" } }).then(async (r) => {
      if (!r.ok) setError((await toError(r)).message);
      else setForm((await r.json()) as Form);
    });
  }, [base, school, state]);
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) => setF({ ...f, [k]: e.target.value });
  const send = async () => {
    setBusy(true);
    setError(null);
    try {
      const body = { ...f, child_date_of_birth: f.child_date_of_birth || null, guardian_email: f.guardian_email || null, heard_about_us: f.heard_about_us || null, message: f.message || null, captcha_token: captcha };
      const r = await fetch(`${base}/enquiries`, { method: "POST", headers: { "Content-Type": "application/json", Accept: "application/json" }, body: JSON.stringify(body) });
      if (!r.ok) throw await toError(r);
      setDone(((await r.json()) as { reference: string }).reference);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Something went wrong. Try again.");
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="public-page enquire" ref={root}>
      <main className="cbt-card stack" aria-label="Enquire about a place">
        <h1>{form ? `Enquire about a place at ${form.school_name}` : "Enquire about a place"}</h1>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        {done ? (
          <section role="status" className="stack">
            <p className="cbt-big">Thank you. Your reference is {done}.</p>
            <p>Keep this reference. The school will contact you within two working days.</p>
          </section>
        ) : (
          form && (
            <form
              className="form-grid"
              onSubmit={(e) => {
                e.preventDefault();
                void send();
              }}
            >
              <label>
                Year your child would join
                <select value={f.year_code} onChange={set("year_code")} required>
                  <option value="">Choose…</option>
                  {form.years.map((y) => (
                    <option key={y.code} value={y.code}>
                      {y.name}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Child's first name
                <input value={f.child_given_name} onChange={set("child_given_name")} required maxLength={100} />
              </label>
              <label>
                Child's surname
                <input value={f.child_family_name} onChange={set("child_family_name")} required maxLength={100} />
              </label>
              <label>
                Child's date of birth (optional)
                <input type="date" value={f.child_date_of_birth} onChange={set("child_date_of_birth")} />
              </label>
              <label>
                Your first name and surname
                <input value={f.guardian_name} onChange={set("guardian_name")} required maxLength={200} autoComplete="name" />
              </label>
              <label>
                Your phone number
                <input value={f.guardian_phone} onChange={set("guardian_phone")} required inputMode="tel" autoComplete="tel" maxLength={20} />
              </label>
              <label>
                Your email (optional)
                <input type="email" value={f.guardian_email} onChange={set("guardian_email")} autoComplete="email" maxLength={254} />
              </label>
              {form.sources.length > 0 && (
                <label>
                  How did you hear about us?
                  <select value={f.heard_about_us} onChange={set("heard_about_us")}>
                    <option value="">Prefer not to say</option>
                    {form.sources.map((x) => (
                      <option key={x} value={x}>
                        {x}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              <label className="wide">
                Anything you would like to ask (optional)
                <textarea rows={3} value={f.message} onChange={set("message")} maxLength={1000} />
              </label>
              <label className="check">
                <input type="checkbox" checked={f.prospectus_requested} onChange={(e) => setF({ ...f, prospectus_requested: e.target.checked })} /> Please send me a prospectus
              </label>
              <p className="small muted wide">The school uses these details only to answer your enquiry about a place.</p>
              <Captcha config={form.captcha as FormConfig} onToken={setCaptcha} />
              <button className="cbt-btn" type="submit" disabled={busy || !captcha}>
                {busy ? "Sending…" : "Send the enquiry"}
              </button>
            </form>
          )
        )}
      </main>
    </div>
  );
}
