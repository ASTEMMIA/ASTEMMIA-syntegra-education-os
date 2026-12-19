/**
 * School set-up (ADR-068): the school's own fields on learner and staff records, its own words
 * for the platform's terms, and the read-only API keys its other systems use. Also the panel on a
 * learner's page that shows and records the school's fields.
 */
import { useEffect, useState } from "react";
import { api } from "../api";
import { useLoad, useSession } from "../session";
import { Button, Dl, Empty, ErrorNote, Field, Loading, PageHead, useAction } from "../components/ui";
import { NeedInstitution } from "../App";
import { dateTime } from "../format";

export type FieldKind = "text" | "number" | "date" | "yesno" | "choice";

export interface CustomField {
  id: string;
  entity: "learner" | "staff";
  code: string;
  label: string;
  kind: FieldKind;
  choices: string[];
  required: boolean;
  sensitive: boolean;
  position: number;
  active: boolean;
  used: number;
}

export interface CustomValue {
  field_id: string;
  code: string;
  label: string;
  kind: FieldKind;
  choices: string[];
  required: boolean;
  sensitive: boolean;
  value: string | null;
}

interface Term {
  term: string;
  label: string;
  default: string;
  changed: boolean;
}

interface ApiKey {
  id: string;
  name: string;
  prefix: string;
  scopes: string[];
  created_at: string;
  expires_at: string;
  revoked_at: string | null;
  last_used_at: string | null;
  uses: number;
  live: boolean;
}

export const KIND_NAME: Record<FieldKind, string> = {
  text: "Text",
  number: "Number",
  date: "Date",
  yesno: "Yes or no",
  choice: "One of a list",
};

export const SCOPE_NAME: Record<string, string> = {
  "learners:read": "Learners (the roll)",
  "staff:read": "Staff",
  "attendance:read": "Attendance (register marks)",
  "results:read": "Results (approved sheets)",
};

/** Choices typed one per line (or separated by commas), blanks and repeats dropped. */
export function parseChoices(text: string): string[] {
  const out: string[] = [];
  for (const raw of text.split(/[\n,]/)) {
    const v = raw.trim().replace(/\s+/g, " ");
    if (v && !out.some((o) => o.toLowerCase() === v.toLowerCase())) out.push(v);
  }
  return out;
}

/** A value as people read it: yes/no in words, dates in full. */
export function showValue(kind: FieldKind, v: string | null): string {
  if (v == null || v === "") return "—";
  if (kind === "yesno") return v === "yes" ? "Yes" : "No";
  if (kind === "date") return new Date(`${v}T12:00`).toLocaleDateString(undefined, { day: "numeric", month: "long", year: "numeric" });
  return v;
}

export function SchoolSetupPage() {
  const s = useSession();
  const inst = s.institution;
  const tabs: [string, string, boolean][] = [
    ["fields", "Fields on records", s.can("school_setup:manage")],
    ["terms", "Terminology", s.can("school_setup:manage")],
    ["keys", "API keys", s.can("integration:manage")],
  ];
  const shown = tabs.filter(([, , ok]) => ok);
  const [tab, setTab] = useState(shown[0]?.[0] ?? "fields");
  if (!inst) return <NeedInstitution />;
  return (
    <div className="page">
      <PageHead eyebrow={s.t("School set-up")} title={inst.name} />
      <div className="tabs" role="tablist" aria-label="School set-up">
        {shown.map(([t, label]) => (
          <button key={t} role="tab" aria-selected={tab === t} onClick={() => setTab(t)}>
            {label}
          </button>
        ))}
      </div>
      {tab === "fields" && <Fields institutionId={inst.id} />}
      {tab === "terms" && <Terms institutionId={inst.id} />}
      {tab === "keys" && <Keys institutionId={inst.id} />}
    </div>
  );
}

// --------------------------------------------------------------------------- fields

function Fields({ institutionId }: { institutionId: string }) {
  const [entity, setEntity] = useState<"learner" | "staff">("learner");
  const list = useLoad(() => api<{ items: CustomField[] }>(`/v1/institutions/${institutionId}/custom-fields`, { query: { entity } }), [institutionId, entity]);
  const [label, setLabel] = useState("");
  const [kind, setKind] = useState<FieldKind>("text");
  const [choices, setChoices] = useState("");
  const [required, setRequired] = useState(false);
  const [sensitive, setSensitive] = useState(false);
  const add = useAction(
    () =>
      api(`/v1/institutions/${institutionId}/custom-fields`, {
        json: { entity, label, kind, choices: kind === "choice" ? parseChoices(choices) : [], required, sensitive },
      }),
    () => {
      setLabel("");
      setChoices("");
      setRequired(false);
      setSensitive(false);
      list.reload();
    },
  );
  const change = useAction((id: string, body: Record<string, unknown>) => api(`/v1/custom-fields/${id}`, { method: "PATCH", json: body }), list.reload);
  return (
    <section className="panel stack" aria-label="Fields on records">
      <div className="row wrap between">
        <h2>Fields the school adds to its records</h2>
        <Field label="Records">
          {(id) => (
            <select id={id} value={entity} onChange={(e) => setEntity(e.target.value as "learner" | "staff")}>
              <option value="learner">Learner records</option>
              <option value="staff">Staff records</option>
            </select>
          )}
        </Field>
      </div>
      <p className="small muted">
        Fields are never deleted: switch one off and what was recorded is kept. Sensitive fields are seen and changed only by the office and the head, never by every teacher.
      </p>
      <ErrorNote error={list.error ?? change.error} />
      {list.data && !list.data.items.length && <Empty title="No fields yet">Add the first below: a house, a bus route, a locker number.</Empty>}
      {!!list.data?.items.length && (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Field</th>
                <th>Kind</th>
                <th>Rules</th>
                <th>Recorded for</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {list.data.items.map((f) => (
                <tr key={f.id} className={f.active ? undefined : "muted"}>
                  <td>
                    <strong>{f.label}</strong>
                    {!f.active && <div className="small">Switched off</div>}
                  </td>
                  <td>
                    {KIND_NAME[f.kind]}
                    {f.kind === "choice" && <div className="small muted">{f.choices.join(" · ")}</div>}
                  </td>
                  <td className="small">{[f.required && "Required", f.sensitive && "Sensitive"].filter(Boolean).join(", ") || "—"}</td>
                  <td>{f.used}</td>
                  <td>
                    <button className="link" onClick={() => void change.run(f.id, { active: !f.active })}>
                      {f.active ? `Switch off ${f.label}` : `Switch on ${f.label}`}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <form
        className="form-grid"
        aria-label="Add a field"
        onSubmit={(e) => {
          e.preventDefault();
          void add.run();
        }}
      >
        <Field label="Field name">{(id) => <input id={id} value={label} onChange={(e) => setLabel(e.target.value)} required minLength={2} maxLength={80} />}</Field>
        <Field label="Kind">
          {(id) => (
            <select id={id} value={kind} onChange={(e) => setKind(e.target.value as FieldKind)}>
              {(Object.keys(KIND_NAME) as FieldKind[]).map((k) => (
                <option key={k} value={k}>
                  {KIND_NAME[k]}
                </option>
              ))}
            </select>
          )}
        </Field>
        {kind === "choice" && (
          <Field label="Choices" hint="One per line, 2 to 30.">
            {(id) => <textarea id={id} rows={3} value={choices} onChange={(e) => setChoices(e.target.value)} required />}
          </Field>
        )}
        <label className="row">
          <input type="checkbox" checked={required} onChange={(e) => setRequired(e.target.checked)} /> Required
        </label>
        <label className="row">
          <input type="checkbox" checked={sensitive} onChange={(e) => setSensitive(e.target.checked)} /> Sensitive (office and head only)
        </label>
        <div className="form-actions">
          <ErrorNote error={add.error} />
          <Button busy={add.busy}>Add the field</Button>
        </div>
      </form>
    </section>
  );
}

// --------------------------------------------------------------------------- terminology

function Terms({ institutionId }: { institutionId: string }) {
  const terms = useLoad(() => api<{ items: Term[] }>(`/v1/institutions/${institutionId}/terminology`), [institutionId]);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [saved, setSaved] = useState(false);
  useEffect(() => {
    if (terms.data) setDraft(Object.fromEntries(terms.data.items.map((t) => [t.term, t.changed ? t.label : ""])));
  }, [terms.data]);
  const save = useAction(
    () => api(`/v1/institutions/${institutionId}/terminology`, { method: "PUT", json: { terms: draft } }),
    () => {
      setSaved(true);
      terms.reload();
    },
  );
  if (!terms.data) return terms.error ? <ErrorNote error={terms.error} /> : <Loading />;
  return (
    <form
      className="panel stack"
      aria-label="Terminology"
      onSubmit={(e) => {
        e.preventDefault();
        setSaved(false);
        void save.run();
      }}
    >
      <h2>The school's own words</h2>
      <p className="small muted">Leave a word blank to use the platform's. Everyone at the school sees the school's words the next time they sign in.</p>
      <div className="form-grid">
        {terms.data.items.map((t) => (
          <Field key={t.term} label={t.default}>
            {(id) => <input id={id} value={draft[t.term] ?? ""} placeholder={t.default} maxLength={40} onChange={(e) => setDraft({ ...draft, [t.term]: e.target.value })} />}
          </Field>
        ))}
      </div>
      <div className="form-actions">
        <ErrorNote error={save.error} />
        {saved && <span role="status">Saved.</span>}
        <Button busy={save.busy}>Save the words</Button>
      </div>
    </form>
  );
}

// --------------------------------------------------------------------------- API keys

function Keys({ institutionId }: { institutionId: string }) {
  const keys = useLoad(() => api<{ items: ApiKey[] }>(`/v1/institutions/${institutionId}/api-keys`), [institutionId]);
  const [name, setName] = useState("");
  const [scopes, setScopes] = useState<string[]>(["learners:read"]);
  const [days, setDays] = useState(365);
  const [secret, setSecret] = useState<string | null>(null);
  const issue = useAction(
    () => api<{ key: ApiKey; secret: string }>(`/v1/institutions/${institutionId}/api-keys`, { json: { name, scopes, days } }),
    (r) => {
      setSecret(r.secret);
      setName("");
      keys.reload();
    },
  );
  const revoke = useAction((id: string) => api(`/v1/api-keys/${id}/revoke`, { json: {} }), keys.reload);
  return (
    <section className="panel stack" aria-label="API keys">
      <h2>Read-only API keys</h2>
      <p className="small muted">
        A key lets another system (the school's website, a finance package, Power BI) read this school's data, only what it is allowed and nothing else. It never changes anything. Send it
        in the <code>X-Api-Key</code> header to <code>/v1/integration/…</code>; add <code>?format=csv</code> for spreadsheets.
      </p>
      {secret && (
        <div className="note" role="status">
          <strong>Copy this key now: it is shown only once.</strong>
          <div className="row wrap">
            <code className="mono" aria-label="The new key">
              {secret}
            </code>
            <Button kind="quiet" type="button" onClick={() => void navigator.clipboard?.writeText(secret)}>
              Copy
            </Button>
            <Button kind="quiet" type="button" onClick={() => setSecret(null)}>
              I have copied it
            </Button>
          </div>
        </div>
      )}
      <ErrorNote error={keys.error ?? revoke.error} />
      {keys.data && !keys.data.items.length && <Empty title="No keys yet" />}
      {!!keys.data?.items.length && (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>System</th>
                <th>Reads</th>
                <th>Last used</th>
                <th>State</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {keys.data.items.map((k) => (
                <tr key={k.id}>
                  <td>
                    <strong>{k.name}</strong>
                    <div className="small muted mono">sk_{k.prefix}_…</div>
                  </td>
                  <td className="small">{k.scopes.map((x) => SCOPE_NAME[x] ?? x).join(", ")}</td>
                  <td className="small">
                    {k.last_used_at ? dateTime(k.last_used_at) : "Never"} · {k.uses} use{k.uses === 1 ? "" : "s"}
                  </td>
                  <td className="small">{k.live ? `Live until ${dateTime(k.expires_at)}` : k.revoked_at ? "Revoked" : "Expired"}</td>
                  <td>
                    {k.live && (
                      <button className="link bad" onClick={() => void revoke.run(k.id)}>
                        Revoke {k.name}
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <form
        className="form-grid"
        aria-label="Issue a key"
        onSubmit={(e) => {
          e.preventDefault();
          void issue.run();
        }}
      >
        <Field label="The system that will use it">{(id) => <input id={id} value={name} onChange={(e) => setName(e.target.value)} required minLength={3} maxLength={80} />}</Field>
        <Field label="Days it lasts">{(id) => <input id={id} type="number" min={1} max={366} value={days} onChange={(e) => setDays(Number(e.target.value))} required />}</Field>
        <fieldset style={{ gridColumn: "1 / -1" }}>
          <legend>It may read</legend>
          {Object.entries(SCOPE_NAME).map(([code, label]) => (
            <label key={code} className="row">
              <input
                type="checkbox"
                checked={scopes.includes(code)}
                onChange={(e) => setScopes(e.target.checked ? [...scopes, code] : scopes.filter((x) => x !== code))}
              />{" "}
              {label}
            </label>
          ))}
        </fieldset>
        <div className="form-actions">
          <ErrorNote error={issue.error} />
          <Button busy={issue.busy} disabled={!scopes.length}>
            Issue the key
          </Button>
        </div>
      </form>
    </section>
  );
}

// --------------------------------------------------------------------------- a record's values

/** The school's fields on one learner's or staff member's record, and their values. */
export function CustomValues({ kind, id }: { kind: "learners" | "staff"; id: string }) {
  const d = useLoad(() => api<{ items: CustomValue[]; can_edit: boolean }>(`/v1/${kind}/${id}/custom-values`), [kind, id]);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const save = useAction(
    () =>
      api(`/v1/${kind}/${id}/custom-values`, {
        method: "PUT",
        json: { values: Object.fromEntries(Object.entries(draft).map(([k, v]) => [k, v === "" ? null : v])) },
      }),
    () => {
      setEditing(false);
      d.reload();
    },
  );
  if (!d.data || !d.data.items.length) return null; // the school has no fields, or none this user may see
  const x = d.data;
  return (
    <section className="panel" aria-label="School fields">
      <div className="row wrap between">
        <h2>School fields</h2>
        {x.can_edit && !editing && (
          <Button
            kind="quiet"
            onClick={() => {
              setDraft(Object.fromEntries(x.items.map((v) => [v.field_id, v.value ?? ""])));
              setEditing(true);
            }}
          >
            Change
          </Button>
        )}
      </div>
      {!editing ? (
        <Dl rows={x.items.map((v) => [v.label + (v.sensitive ? " (sensitive)" : ""), showValue(v.kind, v.value)])} />
      ) : (
        <form
          className="form-grid"
          aria-label="Change the school fields"
          onSubmit={(e) => {
            e.preventDefault();
            void save.run();
          }}
        >
          {x.items.map((v) => (
            <Field key={v.field_id} label={v.label + (v.required ? " (required)" : "")}>
              {(fid) => <ValueInput id={fid} v={v} value={draft[v.field_id] ?? ""} set={(val) => setDraft({ ...draft, [v.field_id]: val })} />}
            </Field>
          ))}
          <div className="form-actions">
            <ErrorNote error={save.error} />
            <Button kind="secondary" type="button" onClick={() => setEditing(false)}>
              Cancel
            </Button>
            <Button busy={save.busy}>Save</Button>
          </div>
        </form>
      )}
    </section>
  );
}

function ValueInput({ id, v, value, set }: { id: string; v: CustomValue; value: string; set: (v: string) => void }) {
  if (v.kind === "choice" || v.kind === "yesno") {
    const opts = v.kind === "yesno" ? [["yes", "Yes"], ["no", "No"]] : v.choices.map((c) => [c, c]);
    return (
      <select id={id} value={value} onChange={(e) => set(e.target.value)} required={v.required}>
        <option value="">—</option>
        {opts.map(([val, label]) => (
          <option key={val} value={val}>
            {label}
          </option>
        ))}
      </select>
    );
  }
  return (
    <input
      id={id}
      type={v.kind === "date" ? "date" : "text"}
      inputMode={v.kind === "number" ? "decimal" : undefined}
      value={value}
      maxLength={500}
      required={v.required}
      onChange={(e) => set(e.target.value)}
    />
  );
}
