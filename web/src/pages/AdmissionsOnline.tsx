import { useEffect, useState } from "react";
import { api } from "../api";
import { useAcademicSession, useYears } from "../academic";
import { useLoad, useSession } from "../session";
import { Button, ErrorNote, Field, Status, useAction } from "../components/ui";
import type { Application, Items } from "../types";
import { date, dateTime } from "../format";
import { instant, naira } from "./AdmissionsPipeline";

/* The school's side of online applications and passport photographs (ADR-065): intakes and
 * their interview slots, fees paid at the office, and on an application the family's online
 * form, its documents and the photo (upload at the office; approve or reject by someone other
 * than the uploader; shown only through a five-minute link, each viewing logged). */

interface Slot { id: string; kind: string; starts_at: string; location: string; capacity: number; booked: number }
interface Intake {
  id: string; title: string; years: { code: string; name: string }[]; opens_on: string; closes_on: string;
  fee_minor: number; status: string; open_now: boolean; slots: Slot[]; applications: number;
  form: { sections: Record<string, boolean>; documents: string[]; questions: { key: string; label: string; required: boolean }[] };
}
interface Photo { id: string; status: string; valid_until: string; uploaded_on: string; taken_on: string | null; decision_reason: string | null; renewal_due: boolean; overdue: boolean }
interface Online { online_application_id: string; intake_title: string; draft: Record<string, any>; documents: { id: string; kind: string; filename: string; size: number; scan_status: string }[]; fee_minor: number; fee_paid: boolean; consent_at: string | null } // eslint-disable-line @typescript-eslint/no-explicit-any
interface Awaiting { id: string; fee_reference: string; child: string; email: string; fee_minor: number }

const SECTION_LABELS: Record<string, string> = { previous_school: "Previous school", medical: "Health", send: "Special educational needs", second_guardian: "Second parent or guardian" };
const DOCS: Record<string, string> = { birth_certificate: "Birth certificate", report: "Last school report", other: "Other document" };

export function OnlineIntakes({ institutionId }: { institutionId: string }) {
  const s = useSession();
  const head = s.can("admission:decide");
  const reg = s.can("learner:register");
  const rows = useLoad(() => api<Items<Intake>>(`/v1/institutions/${institutionId}/intakes`), [institutionId]);
  const code = s.me?.tenant_code ?? "";
  const link = `${window.location.origin}/app/apply?school=${institutionId}&state=${encodeURIComponent(code)}`;
  return (
    <section className="panel stack" aria-label="Online applications">
      <h2>Online applications</h2>
      <p className="small">
        Families apply from <span className="mono break">{link}</span>{" "}
        <a href={link} target="_blank" rel="noopener noreferrer">Open</a>. Each needs a passport photo; applications arrive in Applications.
      </p>
      {(rows.data?.items ?? []).map((i) => (
        <IntakeRow key={i.id} i={i} head={head} reg={reg} done={rows.reload} />
      ))}
      {rows.data && rows.data.items.length === 0 && <p className="muted small">No intakes yet.</p>}
      {head && <NewIntake institutionId={institutionId} done={rows.reload} />}
      {reg && <OfficeFees institutionId={institutionId} />}
    </section>
  );
}

function IntakeRow({ i, head, reg, done }: { i: Intake; head: boolean; reg: boolean; done: () => void }) {
  const status = useAction((to: string) => api(`/v1/intakes/${i.id}/status`, { json: { status: to } }), done);
  const [f, setF] = useState({ kind: "interview", when: "", location: "", capacity: "10" });
  const slot = useAction(() => api(`/v1/intakes/${i.id}/slots`, { json: { kind: f.kind, starts_at: instant(f.when), location: f.location, capacity: Number(f.capacity) } }), () => {
    setF({ ...f, when: "" });
    done();
  });
  return (
    <section className="sec stack" aria-label={`Intake ${i.title}`}>
      <div className="row between wrap">
        <strong>{i.title}</strong>
        <Status value={i.open_now ? "open" : i.status} />
      </div>
      <p className="small">
        {i.years.map((y) => y.name).join(", ")}; {date(i.opens_on)} to {date(i.closes_on)}; fee {i.fee_minor ? naira(i.fee_minor) : "none"}; {i.applications} submitted online.
        {Object.entries(i.form.sections).filter(([, on]) => on).length > 0 && <> Asks: {Object.entries(i.form.sections).filter(([, on]) => on).map(([k]) => SECTION_LABELS[k] ?? k).join(", ")}.</>}
        {i.form.documents.length > 0 && <> Documents: {i.form.documents.map((d) => DOCS[d] ?? d).join(", ")}.</>}
      </p>
      {i.slots.length > 0 && (
        <ul className="plain small">
          {i.slots.map((x) => (
            <li key={x.id}>
              {x.kind === "assessment" ? "Assessment" : "Interview"} {dateTime(x.starts_at)}, {x.location}: {x.booked} of {x.capacity} booked
            </li>
          ))}
        </ul>
      )}
      <div className="row wrap">
        {head && i.status !== "open" && <Button busy={status.busy} onClick={() => void status.run("open")}>Open {i.title}</Button>}
        {head && i.status === "open" && <Button busy={status.busy} onClick={() => void status.run("closed")}>Close {i.title}</Button>}
      </div>
      {reg && (
        <details>
          <summary>Add an interview or test time families can book</summary>
          <div className="row wrap">
            <Field label="Kind">
              {(id) => (
                <select id={id} value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>
                  <option value="interview">Interview</option>
                  <option value="assessment">Assessment</option>
                </select>
              )}
            </Field>
            <Field label="When">{(id) => <input id={id} type="datetime-local" value={f.when} onChange={(e) => setF({ ...f, when: e.target.value })} />}</Field>
            <Field label="Where">{(id) => <input id={id} value={f.location} onChange={(e) => setF({ ...f, location: e.target.value })} />}</Field>
            <Field label="Families">{(id) => <input id={id} type="number" min={1} max={500} value={f.capacity} onChange={(e) => setF({ ...f, capacity: e.target.value })} />}</Field>
            <Button busy={slot.busy} disabled={!f.when || f.location.trim().length < 2} onClick={() => void slot.run()}>Add the time</Button>
          </div>
        </details>
      )}
      <ErrorNote error={status.error ?? slot.error} />
    </section>
  );
}

function NewIntake({ institutionId, done }: { institutionId: string; done: () => void }) {
  const s = useSession();
  const sess = useAcademicSession();
  const years = useYears();
  const levels = new Set(s.institution?.level_codes ?? []);
  const [f, setF] = useState({ title: "", opens_on: "", closes_on: "", fee: "", welcome: "", question: "" });
  const [picked, setPicked] = useState<string[]>([]);
  const [sections, setSections] = useState<Record<string, boolean>>({ previous_school: true, medical: true });
  const [docs, setDocs] = useState<string[]>(["birth_certificate"]);
  const go = useAction(
    () =>
      api(`/v1/institutions/${institutionId}/intakes`, {
        json: {
          session_id: sess.session?.id, title: f.title, year_codes: picked, opens_on: f.opens_on, closes_on: f.closes_on,
          fee_minor: Math.round(Number(f.fee || "0") * 100), sections, documents: docs,
          questions: f.question.trim() ? [{ label: f.question.trim(), required: true }] : [], welcome: f.welcome || null,
        },
      }),
    () => {
      setF({ title: "", opens_on: "", closes_on: "", fee: "", welcome: "", question: "" });
      done();
    },
  );
  const toggle = (list: string[], v: string) => (list.includes(v) ? list.filter((x) => x !== v) : [...list, v]);
  return (
    <details>
      <summary>Set up an intake</summary>
      <div className="stack">
        <div className="row wrap">
          <Field label="Title">{(id) => <input id={id} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} placeholder="Primary 1 intake" />}</Field>
          <Field label="Opens">{(id) => <input id={id} type="date" value={f.opens_on} onChange={(e) => setF({ ...f, opens_on: e.target.value })} />}</Field>
          <Field label="Closes">{(id) => <input id={id} type="date" value={f.closes_on} onChange={(e) => setF({ ...f, closes_on: e.target.value })} />}</Field>
          <Field label="Application fee (₦)">{(id) => <input id={id} type="number" min={0} step="0.01" value={f.fee} onChange={(e) => setF({ ...f, fee: e.target.value })} />}</Field>
        </div>
        <fieldset className="row wrap">
          <legend>Years</legend>
          {(years.data?.items ?? []).filter((y) => levels.has(y.level)).map((y) => (
            <label key={y.code} className="check">
              <input type="checkbox" checked={picked.includes(y.code)} onChange={() => setPicked(toggle(picked, y.code))} /> {y.name}
            </label>
          ))}
        </fieldset>
        <fieldset className="row wrap">
          <legend>The form asks for</legend>
          {Object.entries(SECTION_LABELS).map(([k, v]) => (
            <label key={k} className="check">
              <input type="checkbox" checked={!!sections[k]} onChange={(e) => setSections({ ...sections, [k]: e.target.checked })} /> {v}
            </label>
          ))}
          {Object.entries(DOCS).map(([k, v]) => (
            <label key={k} className="check">
              <input type="checkbox" checked={docs.includes(k)} onChange={() => setDocs(toggle(docs, k))} /> {v} (required)
            </label>
          ))}
        </fieldset>
        <Field label="A question of the school's own (optional)">{(id) => <input id={id} value={f.question} onChange={(e) => setF({ ...f, question: e.target.value })} />}</Field>
        <Field label="Welcome text (optional)">{(id) => <textarea id={id} rows={2} value={f.welcome} onChange={(e) => setF({ ...f, welcome: e.target.value })} />}</Field>
        <Button busy={go.busy} disabled={f.title.trim().length < 3 || !f.opens_on || !f.closes_on || picked.length === 0 || !sess.session} onClick={() => void go.run()}>
          Save the intake
        </Button>
        <ErrorNote error={go.error} />
      </div>
    </details>
  );
}

function OfficeFees({ institutionId }: { institutionId: string }) {
  const rows = useLoad(() => api<Items<Awaiting>>(`/v1/institutions/${institutionId}/online-applications/awaiting-fee`), [institutionId]);
  if (!rows.data || rows.data.items.length === 0) return null;
  return (
    <div className="stack">
      <h3>Application fees paid at the office</h3>
      <ul className="plain">
        {rows.data.items.map((x) => (
          <FeeRow key={x.id} x={x} done={rows.reload} />
        ))}
      </ul>
    </div>
  );
}

function FeeRow({ x, done }: { x: Awaiting; done: () => void }) {
  const [channel, setChannel] = useState("cash");
  const [ref, setRef] = useState("");
  const go = useAction(() => api(`/v1/online-applications/${x.id}/office-payment`, { json: { channel, bank_ref: ref || null } }), done);
  return (
    <li className="sec">
      <div className="row wrap">
        <span>
          {x.fee_reference}: {x.child || "(no name yet)"}, {x.email}, {naira(x.fee_minor)}
        </span>
        <Field label="Paid by">
          {(id) => (
            <select id={id} value={channel} onChange={(e) => setChannel(e.target.value)}>
              <option value="cash">Cash</option>
              <option value="bank_transfer">Bank transfer</option>
              <option value="pos">POS</option>
            </select>
          )}
        </Field>
        {channel !== "cash" && <Field label="Bank or teller reference">{(id) => <input id={id} value={ref} onChange={(e) => setRef(e.target.value)} />}</Field>}
        <Button busy={go.busy} disabled={channel !== "cash" && !ref.trim()} onClick={() => void go.run()}>
          Record {x.fee_reference} paid
        </Button>
      </div>
      <ErrorNote error={go.error} />
    </li>
  );
}

export function ApplicationPhoto({ a, done }: { a: Application; done: () => void }) {
  const s = useSession();
  const reg = s.can("learner:register");
  const ph = useLoad(() => api<{ current: Photo | null; history: Photo[] }>(`/v1/applications/${a.id}/photos`), [a.id]);
  const cur = ph.data?.current ?? null;
  const [url, setUrl] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  useEffect(() => {
    setUrl(null);
    if (cur) void api<{ url: string }>(`/v1/photos/${cur.id}/url`, { query: { purpose: "application_review" } }).then((r) => setUrl(r.url), () => setUrl(null));
  }, [cur?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  const refresh = () => {
    ph.reload();
    done();
  };
  const upload = useAction(async (file: File) => {
    const form = new FormData();
    form.set("file", file);
    await api(`/v1/applications/${a.id}/photo`, { form });
  }, refresh);
  const decide = useAction((approve: boolean) => api(`/v1/photos/${cur?.id}/decision`, { json: { approve, reason: reason || null } }), () => {
    setReason("");
    refresh();
  });
  const live = !["rejected", "withdrawn", "enrolled", "declined"].includes(a.status);
  return (
    <div className="stack sec" aria-label="Passport photograph">
      <h3>Passport photograph</h3>
      <div className="photo-pick">
        <div className="photo-guide">{url ? <img src={url} alt={`Passport photo of ${a.applicant_name}`} /> : <span>{cur ? "Loading…" : "No photo"}</span>}</div>
        <div className="stack small">
          {cur ? (
            <>
              <p>
                <Status value={cur.status} /> Uploaded {date(cur.uploaded_on)}; valid until {date(cur.valid_until)}.
              </p>
              {cur.decision_reason && <p className="muted">{cur.decision_reason}</p>}
            </>
          ) : (
            <p className="notice">A passport photo is needed before review, assessment, an interview or an offer.</p>
          )}
          {reg && cur?.status === "pending" && (
            <div className="row wrap">
              <Field label="Reason (to reject)">{(id) => <input id={id} value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
              <Button busy={decide.busy} onClick={() => void decide.run(true)}>Approve the photo</Button>
              <Button busy={decide.busy} disabled={reason.trim().length < 3} onClick={() => void decide.run(false)}>Ask for a new photo</Button>
            </div>
          )}
          {reg && live && (
            <Field label={cur ? "Replace the photo" : "Add the photo"}>
              {(id) => <input id={id} type="file" accept="image/jpeg,image/png" onChange={(e) => { const f = e.target.files?.[0]; if (f) void upload.run(f); }} />}
            </Field>
          )}
          <ErrorNote error={upload.error ?? decide.error} />
        </div>
      </div>
    </div>
  );
}

export function OnlineForm({ a }: { a: Application }) {
  const d = useLoad(() => (a.channel === "online" ? api<{ online: Online | null }>(`/v1/applications/${a.id}/online`) : Promise.resolve({ online: null })), [a.id, a.channel]);
  const o = d.data?.online;
  if (!o) return null;
  const open = async (id: string, name: string) => {
    const r = await api<Response>(`/v1/applicant-documents/${id}`, { raw: true });
    const blob = await r.blob();
    const u = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = u;
    link.download = name;
    link.click();
    setTimeout(() => URL.revokeObjectURL(u), 1000);
  };
  const rows: [string, string][] = [];
  const add = (label: string, v: unknown) => { if (v) rows.push([label, String(v)]); };
  add("Address", o.draft.guardian?.address);
  add("Second guardian", o.draft.guardian2?.name && `${o.draft.guardian2.name} (${o.draft.guardian2.relationship ?? ""}) ${o.draft.guardian2.phone ?? ""}`);
  add("Previous school", o.draft.previous_school?.name);
  add("Medical conditions", o.draft.medical?.conditions);
  add("Allergies", o.draft.medical?.allergies);
  add("Medication", o.draft.medical?.medication);
  add("Doctor", o.draft.medical?.doctor);
  if (o.draft.send) add("Special educational needs", o.draft.send.needs ? `Yes. ${o.draft.send.details ?? ""}` : "No");
  Object.entries(o.draft.answers ?? {}).forEach(([k, v]) => add(`Answer ${k}`, v));
  return (
    <div className="stack sec" aria-label="The online form">
      <h3>The online form ({o.intake_title})</h3>
      <dl className="dl">
        {rows.map(([k, v]) => (
          <div key={k}>
            <dt>{k}</dt>
            <dd>{v}</dd>
          </div>
        ))}
        <div>
          <dt>Fee</dt>
          <dd>{o.fee_minor ? `${naira(o.fee_minor)} ${o.fee_paid ? "paid" : "not paid"}` : "None"}</dd>
        </div>
        <div>
          <dt>Consent</dt>
          <dd>{o.consent_at ? dateTime(o.consent_at) : "Not given"}</dd>
        </div>
      </dl>
      {o.documents.length > 0 && (
        <ul className="plain">
          {o.documents.map((x) => (
            <li key={x.id}>
              <button type="button" className="link" onClick={() => void open(x.id, x.filename)}>
                {DOCS[x.kind] ?? x.kind}: {x.filename}
              </button>{" "}
              <span className="muted small">({Math.ceil(x.size / 1024)} KB, {x.scan_status})</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
