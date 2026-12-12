/**
 * The rubric builder (ADR-048): a school's rubrics, built and changed by its teachers.
 *
 * - Every rubric of the school, with what it is out of and how much it is used.
 * - Build a rubric: criteria in order, each with 2 to 6 levels (best first) and their points,
 *   and a preview of the marking grid as learners and families will read it.
 * - Change a rubric in place until work has been graded with it; after that it is kept as it is
 *   (a grade always shows the rubric it was given by) and a copy is made instead. While
 *   assignments use it, its highest total stays what they are marked out of.
 */
import { useState } from "react";
import { Link, useParams } from "react-router";
import { api } from "../api";
import { useLoad, useSession } from "../session";
import { Button, Empty, ErrorNote, Field, Loading, PageHead, useAction } from "../components/ui";

// --------------------------------------------------------------------------- types

export interface RubricLevel {
  label: string;
  points: string;
  descriptor?: string;
}

export interface SchoolRubric {
  id: string;
  title: string;
  description: string | null;
  max_points: string;
  criteria: { id: string; title: string; levels: RubricLevel[] }[];
  assignments: number;
  graded: number;
}

export interface DraftLevel {
  label: string;
  points: string;
  descriptor: string;
}

export interface DraftCriterion {
  key: string; // for React only
  id: string | null; // the criterion it keeps, when changing a rubric
  title: string;
  levels: DraftLevel[];
}

export interface Draft {
  title: string;
  description: string;
  criteria: DraftCriterion[];
}

// --------------------------------------------------------------------------- the rules

export const MAX_CRITERIA = 10;
export const MIN_LEVELS = 2;
export const MAX_LEVELS = 6;

let seq = 0;
const key = () => `c${++seq}`;

export function blankCriterion(): DraftCriterion {
  return {
    key: key(),
    id: null,
    title: "",
    levels: [
      { label: "Good", points: "2", descriptor: "" },
      { label: "Not yet", points: "0", descriptor: "" },
    ],
  };
}

export function blankDraft(): Draft {
  return { title: "", description: "", criteria: [blankCriterion()] };
}

/** A rubric to change (its criteria kept) or to copy (all new, "(copy)" in the title). */
export function fromRubric(r: SchoolRubric, copy: boolean): Draft {
  return {
    title: copy ? `${r.title} (copy)`.slice(0, 160) : r.title,
    description: r.description ?? "",
    criteria: r.criteria.map((c) => ({
      key: key(),
      id: copy ? null : c.id,
      title: c.title,
      levels: c.levels.map((lv) => ({ label: lv.label, points: trim(lv.points), descriptor: lv.descriptor ?? "" })),
    })),
  };
}

/** 17.00 → 17, 12.50 → 12.5. */
export function trim(v: string): string {
  return v.includes(".") ? v.replace(/\.?0+$/, "") : v;
}

const num = (v: string) => (v.trim() === "" ? NaN : Number(v));
const POINTS = /^\d{1,4}(\.\d{1,2})?$/;

/** The highest total: the best level of every criterion. Null while a points value is not a number. */
export function maxPoints(criteria: DraftCriterion[]): number | null {
  let total = 0;
  for (const c of criteria) {
    const pts = c.levels.map((lv) => num(lv.points));
    if (pts.length === 0 || pts.some((p) => Number.isNaN(p))) return null;
    total += Math.max(...pts);
  }
  return Math.round(total * 100) / 100;
}

/**
 * What stops the rubric being saved, as the school's rules say (the API checks them again).
 * `outOf` is what the assignments using it are marked out of, when it is in use.
 */
export function rubricProblems(d: Draft, outOf: string | null = null): string[] {
  const out: string[] = [];
  if (d.title.trim().length < 3) out.push("Give the rubric a title of at least 3 characters.");
  if (d.criteria.length < 1 || d.criteria.length > MAX_CRITERIA) out.push(`A rubric has between 1 and ${MAX_CRITERIA} criteria.`);
  d.criteria.forEach((c, i) => {
    const n = i + 1;
    if (!c.title.trim()) out.push(`Criterion ${n} needs a title.`);
    if (c.levels.length < MIN_LEVELS || c.levels.length > MAX_LEVELS)
      out.push(`Criterion ${n} needs between ${MIN_LEVELS} and ${MAX_LEVELS} levels.`);
    c.levels.forEach((lv, j) => {
      if (!lv.label.trim()) out.push(`Criterion ${n}, level ${j + 1} needs a label.`);
      if (!POINTS.test(lv.points.trim()) || num(lv.points) > 1000)
        out.push(`Criterion ${n}, level ${j + 1}: points are a number from 0 to 1000, to two decimal places.`);
    });
  });
  const top = maxPoints(d.criteria);
  if (top === 0 && d.criteria.length > 0) out.push("The best levels must add up to more than 0.");
  if (outOf != null && top != null && top !== Number(outOf))
    out.push(`Assignments are marked out of ${trim(outOf)} with this rubric: keep its highest total at ${trim(outOf)}, or make a copy.`);
  return out;
}

/** Move item `i` one place up (-1) or down (+1); out of range leaves the list as it is. */
export function move<T>(list: T[], i: number, by: -1 | 1): T[] {
  const j = i + by;
  if (i < 0 || i >= list.length || j < 0 || j >= list.length) return list;
  const out = [...list];
  [out[i], out[j]] = [list[j] as T, list[i] as T];
  return out;
}

/** The body the API takes. */
export function toBody(d: Draft) {
  return {
    title: d.title.trim(),
    description: d.description.trim() || null,
    criteria: d.criteria.map((c) => ({
      ...(c.id ? { id: c.id } : {}),
      title: c.title.trim(),
      levels: c.levels.map((lv) => ({ label: lv.label.trim(), points: lv.points.trim(), descriptor: lv.descriptor.trim() })),
    })),
  };
}

/** How much a rubric is used, in words. */
export function usage(r: Pick<SchoolRubric, "assignments" | "graded">): string {
  if (r.assignments === 0) return "Not used yet";
  const a = `${r.assignments} assignment${r.assignments === 1 ? "" : "s"}`;
  return r.graded ? `${a} · ${r.graded} graded with it` : a;
}

// --------------------------------------------------------------------------- the preview

export function RubricGrid({ title, criteria, caption }: { title: string; criteria: { title: string; levels: RubricLevel[] }[]; caption?: string }) {
  const top = maxPoints(criteria.map((c) => ({ key: "", id: null, title: c.title, levels: c.levels.map((lv) => ({ ...lv, descriptor: lv.descriptor ?? "" })) })));
  return (
    <div className="table-wrap">
      <table className="table">
        <caption className="sr-only">{caption ?? `The rubric ${title}`}</caption>
        <thead>
          <tr>
            <th scope="col">Criterion</th>
            <th scope="col">Levels, best first</th>
          </tr>
        </thead>
        <tbody>
          {criteria.map((c, i) => (
            <tr key={i}>
              <th scope="row">{c.title || <span className="muted">Criterion {i + 1}</span>}</th>
              <td>
                <ul className="levels">
                  {c.levels.map((lv, j) => (
                    <li key={j}>
                      <strong>
                        {lv.label || "—"} ({trim(lv.points || "0")})
                      </strong>
                      {lv.descriptor && <span className="muted"> {lv.descriptor}</span>}
                    </li>
                  ))}
                </ul>
              </td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr>
            <th scope="row">Out of</th>
            <td>
              <strong>{top == null ? "—" : top}</strong>
            </td>
          </tr>
        </tfoot>
      </table>
    </div>
  );
}

// --------------------------------------------------------------------------- the builder

function Builder({
  institutionId,
  editing,
  start,
  done,
  cancel,
}: {
  institutionId: string;
  editing: SchoolRubric | null; // changing this one in place, else a new rubric
  start: Draft;
  done: (r: SchoolRubric) => void;
  cancel: () => void;
}) {
  const [d, setD] = useState<Draft>(start);
  const outOf = editing && editing.assignments > 0 ? editing.max_points : null;
  const problems = rubricProblems(d, outOf);
  const top = maxPoints(d.criteria);
  const save = useAction(
    () =>
      editing
        ? api<SchoolRubric>(`/v1/lms/rubrics/${editing.id}`, { method: "PUT", json: toBody(d) })
        : api<SchoolRubric>("/v1/lms/rubrics", { json: { institution_id: institutionId, ...toBody(d) } }),
    done,
  );
  const setCrit = (i: number, c: Partial<DraftCriterion>) =>
    setD({ ...d, criteria: d.criteria.map((x, k) => (k === i ? { ...x, ...c } : x)) });
  const setLevel = (i: number, j: number, lv: Partial<DraftLevel>) =>
    setCrit(i, { levels: (d.criteria[i]?.levels ?? []).map((x, k) => (k === j ? { ...x, ...lv } : x)) });
  const name = editing ? "Change the rubric" : "Build a rubric";
  return (
    <form
      className="stack"
      aria-label={name}
      onSubmit={(e) => {
        e.preventDefault();
        if (problems.length === 0) void save.run();
      }}
    >
      <h2>{editing ? `Change “${editing.title}”` : "Build a rubric"}</h2>
      {outOf && (
        <p className="note-info">
          {usage(editing!)} use this rubric, so its highest total stays {trim(outOf)}. Criteria and levels can still be changed until work is graded with it.
        </p>
      )}
      <div className="form-grid">
        <Field label="Rubric title">
          {(id) => <input id={id} value={d.title} maxLength={160} onChange={(e) => setD({ ...d, title: e.target.value })} required minLength={3} />}
        </Field>
        <Field label="Description" hint="Optional: what it is for.">
          {(id) => <input id={id} value={d.description} maxLength={1000} onChange={(e) => setD({ ...d, description: e.target.value })} />}
        </Field>
      </div>
      {d.criteria.map((c, i) => {
        const n = i + 1;
        return (
          <fieldset key={c.key} className="checks criterion">
            <legend>
              Criterion {n}
              {c.title.trim() ? `: ${c.title.trim()}` : ""}
            </legend>
            <div className="row wrap">
              <Field label={`Criterion ${n} title`}>
                {(id) => <input id={id} value={c.title} maxLength={160} onChange={(e) => setCrit(i, { title: e.target.value })} required />}
              </Field>
              <div className="row wrap" role="group" aria-label={`Arrange criterion ${n}`}>
                <Button type="button" kind="quiet" disabled={i === 0} onClick={() => setD({ ...d, criteria: move(d.criteria, i, -1) })} aria-label={`Move criterion ${n} up`}>
                  Move up
                </Button>
                <Button
                  type="button"
                  kind="quiet"
                  disabled={i === d.criteria.length - 1}
                  onClick={() => setD({ ...d, criteria: move(d.criteria, i, 1) })}
                  aria-label={`Move criterion ${n} down`}
                >
                  Move down
                </Button>
                <Button
                  type="button"
                  kind="quiet"
                  disabled={d.criteria.length === 1}
                  onClick={() => setD({ ...d, criteria: d.criteria.filter((_, k) => k !== i) })}
                  aria-label={`Remove criterion ${n}`}
                >
                  Remove
                </Button>
              </div>
            </div>
            <p className="hint">Levels from best to weakest. The best level’s points count towards what the rubric is out of.</p>
            {c.levels.map((lv, j) => {
              const where = `Criterion ${n}, level ${j + 1}`;
              return (
                <div key={j} className="row wrap level-row" role="group" aria-label={where}>
                  <Field label={`${where} label`}>
                    {(id) => <input id={id} value={lv.label} maxLength={60} onChange={(e) => setLevel(i, j, { label: e.target.value })} required />}
                  </Field>
                  <Field label={`${where} points`}>
                    {(id) => (
                      <input
                        id={id}
                        type="number"
                        inputMode="decimal"
                        min="0"
                        max="1000"
                        step="0.01"
                        value={lv.points}
                        onChange={(e) => setLevel(i, j, { points: e.target.value })}
                        required
                      />
                    )}
                  </Field>
                  <Field label={`${where} description`}>
                    {(id) => <input id={id} value={lv.descriptor} maxLength={300} onChange={(e) => setLevel(i, j, { descriptor: e.target.value })} />}
                  </Field>
                  <Button
                    type="button"
                    kind="quiet"
                    disabled={c.levels.length <= MIN_LEVELS}
                    onClick={() => setCrit(i, { levels: c.levels.filter((_, k) => k !== j) })}
                    aria-label={`Remove ${where.toLowerCase()}`}
                  >
                    Remove level
                  </Button>
                </div>
              );
            })}
            <div>
              <Button
                type="button"
                kind="secondary"
                disabled={c.levels.length >= MAX_LEVELS}
                onClick={() => setCrit(i, { levels: [...c.levels, { label: "", points: "0", descriptor: "" }] })}
                aria-label={`Add a level to criterion ${n}`}
              >
                Add a level
              </Button>
            </div>
          </fieldset>
        );
      })}
      <div>
        <Button type="button" kind="secondary" disabled={d.criteria.length >= MAX_CRITERIA} onClick={() => setD({ ...d, criteria: [...d.criteria, blankCriterion()] })}>
          Add a criterion
        </Button>
      </div>

      <section className="stack" aria-label="Preview">
        <h3>Preview</h3>
        <p className="small muted">As teachers mark with it and families read a grade. Out of {top == null ? "—" : top}.</p>
        <RubricGrid title={d.title || "being built"} criteria={d.criteria} caption="Preview of the rubric" />
      </section>

      <div aria-live="polite">
        {problems.length > 0 && (
          <div className="note-warn">
            <strong>Before it can be saved:</strong>
            <ul>
              {problems.map((p) => (
                <li key={p}>{p}</li>
              ))}
            </ul>
          </div>
        )}
      </div>
      <ErrorNote error={save.error} />
      <div className="row wrap">
        <Button busy={save.busy} disabled={problems.length > 0}>
          {editing ? "Save the changes" : "Save the rubric"}
        </Button>
        <Button type="button" kind="quiet" onClick={cancel}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

// --------------------------------------------------------------------------- the page

export function RubricsPage() {
  const { institutionId = "" } = useParams();
  const s = useSession();
  const canBuild = s.can("markbook:edit");
  const list = useLoad(() => api<{ items: SchoolRubric[] }>("/v1/lms/rubrics", { query: { institution_id: institutionId } }), [institutionId]);
  const [open, setOpen] = useState<{ editing: SchoolRubric | null; start: Draft } | null>(null);
  const [viewing, setViewing] = useState("");
  const [saved, setSaved] = useState("");
  if (list.loading && !list.data) return <Loading what="Loading the school's rubrics" />;
  if (list.error && !list.data) return <ErrorNote error={list.error} />;
  const items = list.data!.items;
  const shown = items.find((r) => r.id === viewing);
  const start = (editing: SchoolRubric | null, d: Draft) => {
    setSaved("");
    setViewing("");
    setOpen({ editing, start: d });
  };
  return (
    <div className="page">
      <PageHead eyebrow="Learning" title="Rubrics">
        <Link className="btn btn-secondary" to="/courses">
          Courses
        </Link>
        {canBuild && !open && <Button onClick={() => start(null, blankDraft())}>Build a rubric</Button>}
      </PageHead>
      <p className="muted">
        The school’s marking guides. A teacher chooses one when drafting an assignment; a rubric is kept as it is once work has been graded with it.
      </p>
      <div role="status" aria-live="polite">
        {saved && <p className="note-info">{saved}</p>}
      </div>

      {open && (
        <section className="card" aria-label="Rubric builder">
          <Builder
            key={open.editing?.id ?? "new"}
            institutionId={institutionId}
            editing={open.editing}
            start={open.start}
            cancel={() => setOpen(null)}
            done={(r) => {
              setOpen(null);
              setSaved(`Saved “${r.title}”, out of ${trim(r.max_points)}.`);
              setViewing(r.id);
              list.reload();
            }}
          />
        </section>
      )}

      <section className="card" aria-label="The school's rubrics">
        <h2>The school’s rubrics</h2>
        {items.length === 0 ? (
          <Empty title="No rubrics yet">{canBuild ? "Build one: it can then be chosen when drafting an assignment." : "The school’s teachers build them."}</Empty>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <caption className="sr-only">The school’s rubrics</caption>
              <thead>
                <tr>
                  <th scope="col">Rubric</th>
                  <th scope="col" className="num">
                    Criteria
                  </th>
                  <th scope="col" className="num">
                    Out of
                  </th>
                  <th scope="col">Used by</th>
                  <th scope="col">
                    <span className="sr-only">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {items.map((r) => (
                  <tr key={r.id} aria-current={r.id === viewing ? "true" : undefined}>
                    <th scope="row">
                      {r.title}
                      {r.description && <div className="small muted">{r.description}</div>}
                    </th>
                    <td className="num">{r.criteria.length}</td>
                    <td className="num">{trim(r.max_points)}</td>
                    <td className="small">
                      {usage(r)}
                      {r.graded > 0 && <div className="muted">Kept as it is</div>}
                    </td>
                    <td>
                      <div className="row wrap">
                        <Button
                          kind="quiet"
                          aria-expanded={r.id === viewing}
                          aria-label={`Preview ${r.title}`}
                          onClick={() => setViewing(r.id === viewing ? "" : r.id)}
                        >
                          Preview
                        </Button>
                        {canBuild && r.graded === 0 && (
                          <Button kind="quiet" aria-label={`Change ${r.title}`} onClick={() => start(r, fromRubric(r, false))}>
                            Change
                          </Button>
                        )}
                        {canBuild && (
                          <Button kind="quiet" aria-label={`Make a copy of ${r.title}`} onClick={() => start(null, fromRubric(r, true))}>
                            Make a copy
                          </Button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {shown && (
          <section className="stack" aria-label={`Rubric ${shown.title}`}>
            <h3>{shown.title}</h3>
            <RubricGrid title={shown.title} criteria={shown.criteria} />
          </section>
        )}
      </section>
    </div>
  );
}
