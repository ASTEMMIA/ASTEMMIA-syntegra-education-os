/**
 * Saved lists (ADR-068): learners picked by hand, or a filter (years, classes, sex, one of the
 * school's fields) that follows the roll. A list is its owner's; shared lists are seen by the
 * school's staff. Every list can be downloaded as CSV for a spreadsheet.
 */
import { useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { api, download, saveBlob } from "../api";
import { useLoad, useSession } from "../session";
import { Button, Empty, ErrorNote, Field, Loading, PageHead, useAction } from "../components/ui";
import { NeedInstitution } from "../App";
import type { CustomField } from "./SchoolSetup";

export interface RollLine {
  learner_id: string;
  learner_number: string;
  surname: string;
  first_name: string;
  sex: string;
  date_of_birth: string | null;
  year_code: string;
  class_id: string | null;
  class_name: string | null;
  admission_number: string | null;
  demo: boolean;
}

export interface Criteria {
  year_codes?: string[];
  class_ids?: string[];
  sex?: "M" | "F";
  field_id?: string;
  field_value?: string;
}

interface SavedList {
  id: string;
  name: string;
  kind: "static" | "filter";
  criteria: Criteria | null;
  shared: boolean;
  mine: boolean;
  owner_user_id: string;
  size: number;
}

/** A filter in words, for the list of lists. */
export function describe(c: Criteria | null, classes: Record<string, string>, fields: Record<string, string>): string {
  if (!c) return "Picked by hand";
  const parts: string[] = [];
  if (c.year_codes?.length) parts.push(`Years ${c.year_codes.join(", ")}`);
  if (c.class_ids?.length) parts.push(`Classes ${c.class_ids.map((id) => classes[id] ?? "?").join(", ")}`);
  if (c.sex) parts.push(c.sex === "F" ? "Girls" : "Boys");
  if (c.field_id) parts.push(`${fields[c.field_id] ?? "Field"}: ${c.field_value}`);
  return parts.join(" · ") || "Everyone";
}

/** Learners whose name or numbers contain the text (for picking a list by hand). */
export function matches(r: RollLine, text: string): boolean {
  const q = text.trim().toLowerCase();
  if (!q) return true;
  return [r.surname, r.first_name, r.learner_number, r.admission_number ?? "", r.class_name ?? ""].some((v) => v.toLowerCase().includes(q));
}

function useRoll(institutionId: string) {
  return useLoad(() => api<{ items: RollLine[] }>(`/v1/institutions/${institutionId}/roll`), [institutionId]);
}

export function ListsPage() {
  const s = useSession();
  const inst = s.institution;
  const nav = useNavigate();
  const lists = useLoad(() => (inst ? api<{ items: SavedList[] }>(`/v1/institutions/${inst.id}/lists`) : Promise.resolve({ items: [] as SavedList[] })), [inst?.id]);
  const roll = useRoll(inst?.id ?? "");
  const fields = useLoad(
    () => (inst ? api<{ items: CustomField[] }>(`/v1/institutions/${inst.id}/custom-fields`, { query: { entity: "learner" } }) : Promise.resolve({ items: [] as CustomField[] })),
    [inst?.id],
  );
  const [creating, setCreating] = useState(false);
  if (!inst) return <NeedInstitution />;
  const classes = Object.fromEntries((roll.data?.items ?? []).filter((r) => r.class_id).map((r) => [r.class_id!, r.class_name ?? ""]));
  const fieldNames = Object.fromEntries((fields.data?.items ?? []).map((f) => [f.id, f.label]));
  return (
    <div className="page">
      <PageHead eyebrow={s.t("Lists")} title="Lists of learners">
        {!creating && <Button onClick={() => setCreating(true)}>New list</Button>}
      </PageHead>
      {creating && roll.data && (
        <NewList
          institutionId={inst.id}
          roll={roll.data.items}
          fields={(fields.data?.items ?? []).filter((f) => f.active && !f.sensitive && (f.kind === "choice" || f.kind === "yesno"))}
          done={(id) => (id ? nav(`/lists/${id}`) : setCreating(false))}
        />
      )}
      <ErrorNote error={lists.error ?? roll.error} />
      {lists.loading && !lists.data && <Loading />}
      {lists.data && !lists.data.items.length && <Empty title="No lists yet">Save a list of learners to message them, mark them or download them again later.</Empty>}
      {!!lists.data?.items.length && (
        <section className="panel">
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>List</th>
                  <th>Who is in it</th>
                  <th>Learners</th>
                  <th>Shared</th>
                </tr>
              </thead>
              <tbody>
                {lists.data.items.map((l) => (
                  <tr key={l.id}>
                    <td>
                      <Link to={`/lists/${l.id}`}>{l.name}</Link>
                      {!l.mine && <div className="small muted">Shared by a colleague</div>}
                    </td>
                    <td className="small">{describe(l.criteria, classes, fieldNames)}</td>
                    <td>{l.size}</td>
                    <td>{l.shared ? "Yes" : "No"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}

function NewList({ institutionId, roll, fields, done }: { institutionId: string; roll: RollLine[]; fields: CustomField[]; done: (id?: string) => void }) {
  const s = useSession();
  const [name, setName] = useState("");
  const [kind, setKind] = useState<"filter" | "static">("filter");
  const [years, setYears] = useState<string[]>([]);
  const [classIds, setClassIds] = useState<string[]>([]);
  const [sex, setSex] = useState("");
  const [fieldId, setFieldId] = useState("");
  const [fieldValue, setFieldValue] = useState("");
  const [picked, setPicked] = useState<string[]>([]);
  const [find, setFind] = useState("");
  const [shared, setShared] = useState(false);
  const yearList = useMemo(() => [...new Set(roll.map((r) => r.year_code))], [roll]);
  const classList = useMemo(() => [...new Map(roll.filter((r) => r.class_id).map((r) => [r.class_id!, r.class_name ?? ""])).entries()], [roll]);
  const field = fields.find((f) => f.id === fieldId);
  const go = useAction(
    () =>
      api<SavedList>(`/v1/institutions/${institutionId}/lists`, {
        json: {
          name,
          kind,
          shared,
          ...(kind === "filter"
            ? {
                criteria: {
                  year_codes: years,
                  class_ids: classIds,
                  ...(sex ? { sex } : {}),
                  ...(fieldId ? { field_id: fieldId, field_value: fieldValue } : {}),
                },
              }
            : { learner_ids: picked }),
        },
      }),
    (r) => done(r.id),
  );
  const toggle = (list: string[], set: (v: string[]) => void, v: string) => set(list.includes(v) ? list.filter((x) => x !== v) : [...list, v]);
  return (
    <form
      className="panel stack"
      aria-label="New list"
      onSubmit={(e) => {
        e.preventDefault();
        void go.run();
      }}
    >
      <h2>New list</h2>
      <div className="form-grid">
        <Field label="List name">{(id) => <input id={id} value={name} onChange={(e) => setName(e.target.value)} required minLength={2} maxLength={80} />}</Field>
        <Field label="Who is in it">
          {(id) => (
            <select id={id} value={kind} onChange={(e) => setKind(e.target.value as "filter" | "static")}>
              <option value="filter">Everyone who matches (follows the roll)</option>
              <option value="static">Learners I pick</option>
            </select>
          )}
        </Field>
      </div>
      {kind === "filter" ? (
        <div className="form-grid">
          <fieldset style={{ gridColumn: "1 / -1" }}>
            <legend>Years</legend>
            {yearList.map((y) => (
              <label key={y} className="row">
                <input type="checkbox" checked={years.includes(y)} onChange={() => toggle(years, setYears, y)} /> {y}
              </label>
            ))}
          </fieldset>
          <fieldset style={{ gridColumn: "1 / -1" }}>
            <legend>{s.term("class")}</legend>
            {classList.map(([id, n]) => (
              <label key={id} className="row">
                <input type="checkbox" checked={classIds.includes(id)} onChange={() => toggle(classIds, setClassIds, id)} /> {n}
              </label>
            ))}
          </fieldset>
          <Field label="Sex">
            {(id) => (
              <select id={id} value={sex} onChange={(e) => setSex(e.target.value)}>
                <option value="">Boys and girls</option>
                <option value="F">Girls</option>
                <option value="M">Boys</option>
              </select>
            )}
          </Field>
          {fields.length > 0 && (
            <Field label="School field">
              {(id) => (
                <select
                  id={id}
                  value={fieldId}
                  onChange={(e) => {
                    setFieldId(e.target.value);
                    setFieldValue("");
                  }}
                >
                  <option value="">Any</option>
                  {fields.map((f) => (
                    <option key={f.id} value={f.id}>
                      {f.label}
                    </option>
                  ))}
                </select>
              )}
            </Field>
          )}
          {field && (
            <Field label={`${field.label} is`}>
              {(id) => (
                <select id={id} value={fieldValue} onChange={(e) => setFieldValue(e.target.value)} required>
                  <option value="">Choose…</option>
                  {(field.kind === "yesno" ? ["yes", "no"] : field.choices).map((c) => (
                    <option key={c} value={c}>
                      {c === "yes" ? "Yes" : c === "no" ? "No" : c}
                    </option>
                  ))}
                </select>
              )}
            </Field>
          )}
        </div>
      ) : (
        <div className="stack">
          <Field label="Find a learner">{(id) => <input id={id} value={find} onChange={(e) => setFind(e.target.value)} />}</Field>
          <p className="small muted">{picked.length} picked</p>
          <div className="table-wrap pick-list">
            <ul className="plain">
              {roll
                .filter((r) => matches(r, find))
                .slice(0, 200)
                .map((r) => (
                  <li key={r.learner_id}>
                    <label className="row">
                      <input type="checkbox" checked={picked.includes(r.learner_id)} onChange={() => toggle(picked, setPicked, r.learner_id)} />
                      {r.surname}, {r.first_name} <span className="small muted">· {r.class_name ?? r.year_code}</span>
                    </label>
                  </li>
                ))}
            </ul>
          </div>
        </div>
      )}
      <label className="row">
        <input type="checkbox" checked={shared} onChange={(e) => setShared(e.target.checked)} /> Share with the school's staff
      </label>
      <div className="form-actions">
        <ErrorNote error={go.error} />
        <Button kind="secondary" type="button" onClick={() => done()}>
          Cancel
        </Button>
        <Button busy={go.busy}>Save the list</Button>
      </div>
    </form>
  );
}

export function ListPage() {
  const s = useSession();
  const { id = "" } = useParams();
  const nav = useNavigate();
  const d = useLoad(() => api<{ saved: SavedList; learners: RollLine[] }>(`/v1/lists/${id}`), [id]);
  const change = useAction((body: Record<string, unknown>) => api(`/v1/lists/${id}`, { method: "PATCH", json: body }), d.reload);
  const remove = useAction(() => api(`/v1/lists/${id}`, { method: "DELETE" }), () => nav("/lists"));
  const csv = useAction(async () => {
    const f = await download(`/v1/lists/${id}`, { format: "csv" });
    saveBlob(f.blob, `${d.data?.saved.name ?? "list"}.csv`);
  });
  if (d.loading && !d.data) return <Loading what="Loading the list" />;
  if (d.error && !d.data) return <ErrorNote error={d.error} />;
  const x = d.data!;
  const l = x.saved;
  return (
    <div className="page">
      <PageHead eyebrow="List" title={l.name}>
        <Link className="btn btn-secondary" to="/lists">
          All lists
        </Link>
        <Button kind="secondary" busy={csv.busy} onClick={() => void csv.run()}>
          Download CSV
        </Button>
      </PageHead>
      <p className="small muted">
        {l.kind === "filter" ? "Follows the roll: everyone who matches today." : "Picked by hand; learners who leave the school drop off."} {l.shared ? "Shared with the school's staff." : "Only you see it."}
      </p>
      <ErrorNote error={change.error ?? remove.error ?? csv.error} />
      {l.mine && (
        <div className="row wrap">
          <Button kind="quiet" onClick={() => void change.run({ shared: !l.shared })}>
            {l.shared ? "Stop sharing" : "Share with the school's staff"}
          </Button>
          <Button kind="danger" onClick={() => void remove.run()}>
            Delete the list
          </Button>
        </div>
      )}
      <section className="panel" aria-label="Learners in the list">
        <h2>
          {x.learners.length} learner{x.learners.length === 1 ? "" : "s"}
        </h2>
        {x.learners.length === 0 ? (
          <Empty title="Nobody is in the list now" />
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Learner</th>
                  <th>{s.term("class")}</th>
                  <th>Number</th>
                  {l.mine && l.kind === "static" && <th />}
                </tr>
              </thead>
              <tbody>
                {x.learners.map((r) => (
                  <tr key={r.learner_id}>
                    <td>
                      <Link to={`/learners/${r.learner_id}`}>
                        {r.surname}, {r.first_name}
                      </Link>
                    </td>
                    <td>{r.class_name ?? r.year_code}</td>
                    <td className="mono small">{r.learner_number}</td>
                    {l.mine && l.kind === "static" && (
                      <td>
                        <button className="link bad" onClick={() => void change.run({ remove: [r.learner_id] })}>
                          Take {r.first_name} off
                        </button>
                      </td>
                    )}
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
