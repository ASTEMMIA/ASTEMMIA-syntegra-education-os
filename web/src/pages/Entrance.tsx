/**
 * Entrance examinations, Primary 6 to JSS 1 (ADR-045): the State placement examination, the
 * National Common Entrance Examination (NECO) and a school's own entrance test. Organisers set
 * the papers from the item bank and the places; registrars register pupils and print slips;
 * examiners mark theory blind; the head or the State approves the places, which become offers.
 */
import { useState } from "react";
import { Link, useParams } from "react-router";
import { api, download, saveBlob } from "../api";
import { useAcademicSession } from "../academic";
import { useLoad, useSession } from "../session";
import { Button, Dl, Empty, ErrorNote, Field, Loading, PageHead, useAction } from "../components/ui";
import { date } from "../format";
import type { Items } from "../types";

export const KIND: Record<string, string> = {
  ncee: "National Common Entrance (NECO)",
  state_placement: "State placement examination",
  school_entrance: "School entrance test",
};
export const STATUS: Record<string, string> = {
  draft: "Being set",
  open: "Registration open",
  sitting: "Being sat",
  marking: "Marking",
  published: "Results published",
  placed: "Places offered",
};
export const AREA: Record<string, string> = {
  mathematics: "Mathematics",
  english: "English Language",
  basic_science: "Basic Science and Technology",
  social_studies: "Social Studies and National Values",
  quantitative: "Quantitative Reasoning",
  verbal: "Verbal Reasoning",
  composition: "Composition",
  maths_workings: "Mathematics workings",
};
export const OUTCOME: Record<string, string> = {
  qualified: "Qualified",
  below_cut_off: "Below the cut-off",
  absent: "Absent",
};
export const ROUTE: Record<string, string> = { merit: "Merit", state: "State of origin", catchment: "Catchment" };
export const DOCUMENT: Record<string, string> = {
  birth_certificate: "Birth certificate",
  age_declaration: "Sworn declaration of age",
  ca_records: "Primary 5 and 6 continuous assessment records",
  registration_slip: "Registration slip",
};
/** What the organisers do next, by the examination's status. */
export const NEXT: Record<string, { action: string; label: string; hint: string }> = {
  draft: { action: "open", label: "Open registration", hint: "Locks the items in every section." },
  open: { action: "start", label: "Start the sitting", hint: "Candidates can sign in at the CBT kiosk." },
  sitting: { action: "end", label: "End the sitting", hint: "Hands in every open section and marks absentees." },
  marking: { action: "publish", label: "Publish results", hint: "Scores everyone and tells the families." },
};

interface Section {
  id: string;
  paper: number;
  area: string;
  name: string;
  minutes: number;
  weight: number;
  theory: boolean;
  items: number;
}

interface Places {
  institution_id: string;
  school: string;
  lga: string;
  places: number;
}

export interface Exam {
  id: string;
  kind: string;
  name: string;
  year: number;
  provider: string;
  institution_id: string | null;
  status: string;
  registration_opens: string;
  registration_closes: string;
  exam_on: string;
  venue: string | null;
  min_age: number;
  age_on: string;
  allow_primary5: boolean;
  cut_off: number;
  interview: boolean;
  shares: { merit: number; state: number; catchment: number };
  sections: Section[];
  places: Places[];
  candidates: number;
  proposed_by: string | null;
  approved_by: string | null;
  can_manage: boolean;
  can_register: boolean;
  can_mark: boolean;
  can_approve: boolean;
}

interface Item {
  id: string;
  area: string;
  topic: string;
  level: string;
  stem: string;
  options: string[];
  answer_key: number | null;
  max_marks: number;
  status: string;
  locked: boolean;
}

interface Candidate {
  id: string;
  number: string;
  name: string;
  date_of_birth: string;
  sex: string;
  year_code: string;
  primary_school: string;
  state_of_origin: string;
  lga: string;
  choices: string[];
  documents: string[];
  status: string;
  locked: boolean;
  pin: string | null;
}

interface Slip {
  exam: string;
  number: string;
  name: string;
  exam_on: string;
  venue: string | null;
  pin: string;
  sections: string[];
}

interface ResultRow {
  candidate_id: string;
  number: string;
  name: string;
  sections: Record<string, string>;
  total: string;
  rank: number | null;
  outcome: string;
  placed_at: string | null;
  route: string | null;
  application: string | null;
}

interface ItemStat {
  item_id: string;
  position: number;
  topic: string;
  stem: string;
  answered: number;
  p: number | null;
  d: number | null;
  choices: number[];
  key: number;
  flags: string[];
}

interface SectionStats {
  area: string;
  name: string;
  sat: number;
  mean: number | null;
  items: ItemStat[];
}

interface ToMark {
  response_id: string;
  section: string;
  stem: string;
  max_marks: number;
  text: string;
  words: number;
  marks: number | null;
}

interface FamilyResult {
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

interface PupilHit {
  learner_id: string;
  learner_name: string;
  year_name: string;
  class_name: string | null;
}

interface PupilRecord {
  id: string;
  first_name: string;
  surname: string;
  sex: string;
  date_of_birth: string | null;
  current: { year_code: string } | null;
  guardians: { name: string; relationship: string; phone: string | null }[];
}

export const LETTERS = "ABCDE";

/** A word or a topic code in plain words: "word_problems" → "Word problems". */
export function topicText(code: string): string {
  const t = code.replace(/_/g, " ");
  return t.charAt(0).toUpperCase() + t.slice(1);
}

/** What a family is told about a child's entrance examination. */
export function familyText(r: Pick<FamilyResult, "published" | "outcome" | "placed_at" | "interview" | "status">): string {
  if (r.status === "absent") return "Did not sit the examination";
  if (!r.published) return "Results are not out yet";
  if (r.placed_at) return r.interview ? `Invited to an interview at ${r.placed_at}` : `Offered a JSS 1 place at ${r.placed_at}`;
  return OUTCOME[r.outcome ?? ""] ?? "Results published";
}

// --------------------------------------------------------------------------- examinations

export function EntrancePage() {
  const s = useSession();
  const v = useLoad(() => api<Items<Exam>>("/v1/entrance/exams"), []);
  return (
    <div className="page">
      <PageHead eyebrow="Primary 6 to JSS 1" title="Entrance examinations">
        {s.can("entrance:manage") && (
          <Link className="btn btn-quiet" to="/entrance/items">
            Item bank
          </Link>
        )}
      </PageHead>
      <p className="small muted">
        Paper I covers Mathematics, English, Basic Science and Technology, and Social Studies; Paper II covers quantitative and verbal reasoning. Candidates sit on the computer (CBT) or on OMR answer sheets.
      </p>
      {v.loading && !v.data && <Loading />}
      <ErrorNote error={v.error} />
      {v.data && v.data.items.length === 0 && <Empty title="No entrance examinations yet" />}
      {v.data && v.data.items.length > 0 && (
        <table className="table">
          <thead>
            <tr>
              <th>Examination</th>
              <th>Set by</th>
              <th>Date</th>
              <th>Candidates</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {v.data.items.map((e) => (
              <tr key={e.id}>
                <td>
                  <Link to={`/entrance/${e.id}`}>{e.name}</Link>
                  <div className="small muted">{KIND[e.kind] ?? e.kind}</div>
                </td>
                <td>{e.provider}</td>
                <td>{date(e.exam_on)}</td>
                <td>{e.candidates}</td>
                <td>{STATUS[e.status] ?? e.status}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {s.can("entrance:manage") && <CreateExam done={v.reload} />}
    </div>
  );
}

function CreateExam({ done }: { done: () => void }) {
  const s = useSession();
  const sess = useAcademicSession();
  const year = new Date().getFullYear() + 1;
  const [kind, setKind] = useState(s.institution ? "school_entrance" : "state_placement");
  const [name, setName] = useState("");
  const [session, setSession] = useState("");
  const [opens, setOpens] = useState("");
  const [closes, setCloses] = useState("");
  const [on, setOn] = useState("");
  const [venue, setVenue] = useState("");
  const [cutOff, setCutOff] = useState("50");
  const [p5, setP5] = useState(false);
  const [interview, setInterview] = useState(false);
  const school = kind === "school_entrance";
  const create = useAction(
    () =>
      api("/v1/entrance/exams", {
        json: {
          kind,
          name: name.trim(),
          year,
          session_id: session || sess.sessions[0]?.id,
          registration_opens: opens,
          registration_closes: closes,
          exam_on: on,
          age_on: `${year}-09-01`,
          venue: venue.trim() || null,
          cut_off: Number(cutOff),
          allow_primary5: school && p5,
          interview: school && interview,
          institution_id: school ? s.institution?.id : null,
        },
      }),
    () => {
      setName("");
      done();
    },
  );
  return (
    <form
      className="panel stack"
      aria-label="Set up an examination"
      onSubmit={(e) => {
        e.preventDefault();
        void create.run();
      }}
    >
      <h2>Set up an examination for {year}</h2>
      <div className="grid-2">
        <Field label="Kind">
          {(id) => (
            <select id={id} value={kind} onChange={(e) => setKind(e.target.value)}>
              <option value="state_placement">{KIND.state_placement}</option>
              <option value="ncee">{KIND.ncee}</option>
              {s.institution && <option value="school_entrance">{`${KIND.school_entrance}: ${s.institution.name}`}</option>}
            </select>
          )}
        </Field>
        <Field label="Name">{(id) => <input id={id} required minLength={5} maxLength={160} value={name} onChange={(e) => setName(e.target.value)} />}</Field>
        <Field label="JSS 1 session">
          {(id) => (
            <select id={id} value={session} onChange={(e) => setSession(e.target.value)}>
              {sess.sessions.map((x) => (
                <option key={x.id} value={x.id}>
                  {x.name}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label="Venue">{(id) => <input id={id} maxLength={200} value={venue} onChange={(e) => setVenue(e.target.value)} />}</Field>
        <Field label="Registration opens">{(id) => <input id={id} type="date" required value={opens} onChange={(e) => setOpens(e.target.value)} />}</Field>
        <Field label="Registration closes">{(id) => <input id={id} type="date" required value={closes} onChange={(e) => setCloses(e.target.value)} />}</Field>
        <Field label="Examination day">{(id) => <input id={id} type="date" required value={on} onChange={(e) => setOn(e.target.value)} />}</Field>
        <Field label="Cut-off (%)" hint="Schools usually set 50-70.">
          {(id) => <input id={id} type="number" min={0} max={100} value={cutOff} onChange={(e) => setCutOff(e.target.value)} />}
        </Field>
      </div>
      {school && (
        <div className="row small">
          <label>
            <input type="checkbox" checked={p5} onChange={(e) => setP5(e.target.checked)} /> Advanced Primary 5 pupils may sit
          </label>
          <label>
            <input type="checkbox" checked={interview} onChange={(e) => setInterview(e.target.checked)} /> Interview the shortlist before offering places
          </label>
        </div>
      )}
      <p className="small muted">
        {school
          ? "A school's own test places on merit alone."
          : "Places are shared between merit, state of origin and catchment; the State confirms the shares."}
      </p>
      <ErrorNote error={create.error} />
      <Button busy={create.busy} type="submit">
        Set up the examination
      </Button>
    </form>
  );
}

export function EntranceExamPage() {
  const { id } = useParams();
  const v = useLoad(() => api<Exam>(`/v1/entrance/exams/${id}`), [id]);
  if (v.loading && !v.data) return <Loading />;
  if (v.error) return <ErrorNote error={v.error} />;
  const e = v.data!;
  const next = NEXT[e.status];
  return (
    <div className="page">
      <PageHead eyebrow={KIND[e.kind] ?? e.kind} title={e.name}>
        <Link className="btn btn-quiet" to="/entrance">
          All examinations
        </Link>
      </PageHead>
      <section className="panel stack" aria-label="The examination">
        <Dl
          rows={[
            ["Set by", e.provider],
            ["Status", STATUS[e.status] ?? e.status],
            ["Registration", `${date(e.registration_opens)} to ${date(e.registration_closes)}`],
            ["Examination day", `${date(e.exam_on)}${e.venue ? ` · ${e.venue}` : ""}`],
            ["Who may sit", `${e.allow_primary5 ? "Primary 6 and advanced Primary 5" : "Primary 6"}, ${e.min_age} or older on ${date(e.age_on)}`],
            ["Cut-off", `${e.cut_off}%${e.interview ? ", then an interview" : ""}`],
            ["Places shared", `Merit ${e.shares.merit}% · State of origin ${e.shares.state}% · Catchment ${e.shares.catchment}%`],
            ["Candidates", String(e.candidates)],
            ...(e.proposed_by ? ([["Allocation proposed by", e.proposed_by]] as [string, string][]) : []),
            ...(e.approved_by ? ([["Approved by", e.approved_by]] as [string, string][]) : []),
          ]}
        />
        {e.can_manage && next && <Advance exam={e} next={next} done={v.reload} />}
      </section>
      <Sections exam={e} done={v.reload} />
      <PlacesPanel exam={e} done={v.reload} />
      {(e.can_register || e.can_manage) && e.status !== "draft" && <Candidates exam={e} done={v.reload} />}
      {e.can_manage && ["sitting", "marking"].includes(e.status) && <Omr exam={e} />}
      {e.can_mark && e.status === "marking" && <Marking exam={e} />}
      {["published", "placed"].includes(e.status) && <Results exam={e} done={v.reload} />}
    </div>
  );
}

function Advance({ exam, next, done }: { exam: Exam; next: { action: string; label: string; hint: string }; done: () => void }) {
  const go = useAction(() => api(`/v1/entrance/exams/${exam.id}/advance`, { json: { action: next.action } }), done);
  return (
    <div className="stack">
      <ErrorNote error={go.error} />
      <div className="row">
        <Button busy={go.busy} onClick={() => go.run()}>
          {next.label}
        </Button>
        <span className="small muted">{next.hint}</span>
      </div>
    </div>
  );
}

function Sections({ exam, done }: { exam: Exam; done: () => void }) {
  const [open, setOpen] = useState<string | null>(null);
  const editable = exam.can_manage && exam.status === "draft";
  return (
    <section className="panel stack" aria-label="Papers and sections">
      <h2>Papers and sections</h2>
      <table className="table">
        <thead>
          <tr>
            <th>Paper</th>
            <th>Section</th>
            <th>Time</th>
            <th>Weight</th>
            <th>Items</th>
            {editable && <th />}
          </tr>
        </thead>
        <tbody>
          {exam.sections.map((x) => (
            <tr key={x.id}>
              <td>{x.theory ? "Theory" : x.paper === 1 ? "I (core)" : "II (aptitude)"}</td>
              <td>{x.name}</td>
              <td>{x.minutes} minutes</td>
              <td>{x.weight}</td>
              <td className={x.items < 5 ? "tone-bad" : undefined}>{x.items}</td>
              {editable && (
                <td>
                  <button type="button" className="link" onClick={() => setOpen(open === x.area ? null : x.area)}>
                    {open === x.area ? "Close" : "Choose items"}
                  </button>
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
      {editable && open && <ChooseItems exam={exam} area={open} done={done} />}
      {editable && exam.kind === "school_entrance" && !exam.sections.some((x) => x.theory) && <AddTheory exam={exam} done={done} />}
    </section>
  );
}

function ChooseItems({ exam, area, done }: { exam: Exam; area: string; done: () => void }) {
  const section = exam.sections.find((x) => x.area === area)!;
  const bank = useLoad(() => api<Items<Item>>("/v1/entrance/items", { query: { area } }), [area]);
  const [chosen, setChosen] = useState<string[] | null>(null);
  const [minutes, setMinutes] = useState(String(section.minutes));
  const [weight, setWeight] = useState(String(section.weight));
  const ids = chosen ?? bank.data?.items.map((i) => i.id) ?? [];
  const save = useAction(
    () => api(`/v1/entrance/exams/${exam.id}/sections/${area}`, { method: "PUT", json: { items: ids, minutes: Number(minutes), weight: Number(weight) } }),
    done,
  );
  if (bank.loading && !bank.data) return <Loading />;
  return (
    <div className="stack" aria-label={`Items for ${AREA[area]}`}>
      <h3>{AREA[area]}</h3>
      <div className="grid-2">
        <Field label="Minutes" hint="45-60 minutes; the computer hands the section in at the end.">
          {(id) => <input id={id} type="number" min={45} max={60} value={minutes} onChange={(e) => setMinutes(e.target.value)} />}
        </Field>
        <Field label="Weight" hint="English, Mathematics and reasoning carry the most.">
          {(id) => <input id={id} type="number" min={1} max={5} value={weight} onChange={(e) => setWeight(e.target.value)} />}
        </Field>
      </div>
      {bank.data && bank.data.items.length === 0 && <Empty title="No items in the bank for this section yet" />}
      <ul className="list">
        {bank.data?.items.map((i) => (
          <li key={i.id}>
            <label>
              <input
                type="checkbox"
                checked={ids.includes(i.id)}
                onChange={(e) => setChosen(e.target.checked ? [...ids, i.id] : ids.filter((x) => x !== i.id))}
              />{" "}
              {i.stem} <span className="small muted">· {topicText(i.topic)} · {i.level}</span>
            </label>
          </li>
        ))}
      </ul>
      <ErrorNote error={save.error} />
      <Button busy={save.busy} onClick={() => save.run()}>
        Save the section ({ids.length} items)
      </Button>
    </div>
  );
}

function AddTheory({ exam, done }: { exam: Exam; done: () => void }) {
  const add = useAction(
    (area: string) => api(`/v1/entrance/exams/${exam.id}/sections/${area}`, { method: "PUT", json: { minutes: 45 } }),
    done,
  );
  return (
    <div className="row small">
      <ErrorNote error={add.error} />
      <span>Add a theory section:</span>
      <Button kind="secondary" busy={add.busy} onClick={() => add.run("composition")}>
        Composition (100-150 words)
      </Button>
      <Button kind="secondary" busy={add.busy} onClick={() => add.run("maths_workings")}>
        Mathematics workings
      </Button>
    </div>
  );
}

function PlacesPanel({ exam, done }: { exam: Exam; done: () => void }) {
  const s = useSession();
  const [school, setSchool] = useState(exam.institution_id ?? "");
  const [n, setN] = useState("40");
  const editable = exam.can_manage && ["draft", "open", "sitting", "marking"].includes(exam.status);
  const set = useAction(() => api(`/v1/entrance/exams/${exam.id}/places`, { method: "PUT", json: { institution_id: school, places: Number(n) } }), done);
  const options = s.institutions.filter((i) => i.level_codes.includes("jss"));
  return (
    <section className="panel stack" aria-label="JSS 1 places">
      <h2>JSS 1 places</h2>
      {exam.places.length === 0 && <Empty title="No places yet" />}
      {exam.places.length > 0 && (
        <table className="table">
          <thead>
            <tr>
              <th>School</th>
              <th>Local government area</th>
              <th>Places</th>
            </tr>
          </thead>
          <tbody>
            {exam.places.map((p) => (
              <tr key={p.institution_id}>
                <td>{p.school}</td>
                <td>{p.lga}</td>
                <td>{p.places}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {editable && (
        <form
          className="row"
          aria-label="Set places"
          onSubmit={(e) => {
            e.preventDefault();
            void set.run();
          }}
        >
          <Field label="School">
            {(id) => (
              <select id={id} value={school} required onChange={(e) => setSchool(e.target.value)}>
                <option value="">Choose a school</option>
                {(exam.institution_id ? options.filter((i) => i.id === exam.institution_id) : options).map((i) => (
                  <option key={i.id} value={i.id}>
                    {i.name} · {i.lga}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Field label="Places" hint="0 removes the school.">
            {(id) => <input id={id} type="number" min={0} max={2000} value={n} onChange={(e) => setN(e.target.value)} />}
          </Field>
          <Button kind="secondary" busy={set.busy} type="submit">
            Set places
          </Button>
          <ErrorNote error={set.error} />
        </form>
      )}
    </section>
  );
}

// --------------------------------------------------------------------------- candidates

function Candidates({ exam, done }: { exam: Exam; done: () => void }) {
  const v = useLoad(() => api<Items<Candidate> & { states: string[] }>(`/v1/entrance/exams/${exam.id}/candidates`), [exam.id]);
  const [slip, setSlip] = useState<Slip | null>(null);
  const reissue = useAction((c: Candidate) => api<Slip>(`/v1/entrance/candidates/${c.id}/pin`, { json: {} }), (x) => {
    setSlip(x);
    v.reload();
  });
  const withdraw = useAction((c: Candidate) => api(`/v1/entrance/candidates/${c.id}/withdraw`, { json: {} }), () => {
    v.reload();
    done();
  });
  return (
    <section className="panel stack" aria-label="Candidates">
      <h2>Candidates</h2>
      {slip && <SlipCard slip={slip} close={() => setSlip(null)} />}
      {v.loading && !v.data && <Loading />}
      <ErrorNote error={v.error ?? reissue.error ?? withdraw.error} />
      {v.data && v.data.items.length === 0 && <Empty title="No candidates registered yet" />}
      {v.data && v.data.items.length > 0 && (
        <table className="table">
          <thead>
            <tr>
              <th>Number</th>
              <th>Name</th>
              <th>Class</th>
              <th>From</th>
              <th>Choices</th>
              <th>Status</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {v.data.items.map((c) => (
              <tr key={c.id}>
                <td>{c.number}</td>
                <td>{c.name}</td>
                <td>{c.year_code === "P5" ? "Primary 5" : "Primary 6"}</td>
                <td>
                  {c.state_of_origin} · {c.lga}
                </td>
                <td>{c.choices.join("; ")}</td>
                <td>
                  {c.status}
                  {c.locked && <span className="tone-bad"> · sign-in locked</span>}
                </td>
                <td className="row">
                  {["open", "sitting"].includes(exam.status) && c.status !== "withdrawn" && (
                    <button type="button" className="link" onClick={() => reissue.run(c)}>
                      New slip
                    </button>
                  )}
                  {exam.status === "open" && c.status === "registered" && (
                    <button type="button" className="link" onClick={() => withdraw.run(c)}>
                      Withdraw
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {exam.can_register && exam.status === "open" && v.data && (
        <Register
          exam={exam}
          states={v.data.states}
          done={(c) => {
            setSlip({
              exam: exam.name,
              number: c.number,
              name: c.name,
              exam_on: exam.exam_on,
              venue: exam.venue,
              pin: c.pin ?? "",
              sections: exam.sections.map((x) => `${x.theory ? "Theory" : `Paper ${x.paper === 1 ? "I" : "II"}`}: ${x.name}, ${x.minutes} minutes`),
            });
            v.reload();
            done();
          }}
        />
      )}
    </section>
  );
}

function SlipCard({ slip, close }: { slip: Slip; close: () => void }) {
  return (
    <article className="card stack slip" aria-label="Examination slip">
      <h3>Examination slip</h3>
      <Dl
        rows={[
          ["Examination", slip.exam],
          ["Candidate", slip.name],
          ["Examination number", <strong key="n">{slip.number}</strong>],
          ["PIN", <strong key="p">{slip.pin}</strong>],
          ["Day", `${date(slip.exam_on)}${slip.venue ? ` · ${slip.venue}` : ""}`],
        ]}
      />
      <ul className="list small">
        {slip.sections.map((x) => (
          <li key={x}>{x}</li>
        ))}
      </ul>
      <p className="small muted">The PIN is shown only now. Print the slip and give it to the family; a lost slip means a new PIN.</p>
      <div className="row">
        <Button onClick={() => window.print()}>Print the slip</Button>
        <Button kind="secondary" onClick={close}>
          Done
        </Button>
      </div>
    </article>
  );
}

const BLANK = {
  given_name: "",
  family_name: "",
  date_of_birth: "",
  sex: "F",
  year_code: "P6",
  state_of_origin: "Abia",
  lga: "",
  guardian_name: "",
  guardian_phone: "",
  guardian_relationship: "mother",
};

function Register({ exam, states, done }: { exam: Exam; states: string[]; done: (c: Candidate) => void }) {
  const s = useSession();
  const [f, setF] = useState(BLANK);
  const [docs, setDocs] = useState<string[]>(["birth_certificate", "ca_records"]);
  const [choices, setChoices] = useState<string[]>(exam.institution_id ? [exam.institution_id] : []);
  const [learner, setLearner] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<PupilHit[]>([]);
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const find = useAction(() => api<Items<PupilHit>>("/v1/learners", { query: { q, institution_id: s.institution?.id } }), (r) => setHits(r.items));
  const pick = useAction(
    (h: PupilHit) => api<PupilRecord>(`/v1/learners/${h.learner_id}`),
    (v) => {
      const g = v.guardians[0];
      setF({
        ...f,
        given_name: v.first_name,
        family_name: v.surname,
        date_of_birth: v.date_of_birth ?? "",
        sex: v.sex === "M" ? "M" : "F",
        year_code: v.current?.year_code === "P5" ? "P5" : "P6",
        guardian_name: g?.name ?? f.guardian_name,
        guardian_phone: g?.phone ?? f.guardian_phone,
        guardian_relationship: g?.relationship ?? f.guardian_relationship,
      });
      setLearner(v.id);
      setHits([]);
    },
  );
  const reg = useAction(
    () =>
      api<Candidate>(`/v1/entrance/exams/${exam.id}/candidates`, {
        json: { ...f, learner_id: learner, primary_school: s.institution?.name ?? "", documents: docs, choices: choices.filter(Boolean) },
      }),
    (c) => {
      setF(BLANK);
      setLearner(null);
      setQ("");
      done(c);
    },
  );
  return (
    <form
      className="stack"
      aria-label="Register a pupil"
      onSubmit={(e) => {
        e.preventDefault();
        void reg.run();
      }}
    >
      <h3>Register a pupil</h3>
      {s.institution && (
        <div className="stack small" aria-label="Find the pupil">
          <div className="row">
            <Field label="Find the pupil in this school's records" hint="So the family can follow the result in the parent portal.">
              {(id) => <input id={id} value={q} onChange={(e) => setQ(e.target.value)} />}
            </Field>
            <Button kind="secondary" type="button" busy={find.busy} disabled={q.trim().length < 2} onClick={() => find.run()}>
              Find
            </Button>
          </div>
          <ErrorNote error={find.error ?? pick.error} />
          {hits.length > 0 && (
            <ul className="list">
              {hits.map((h) => (
                <li key={h.learner_id}>
                  <button type="button" className="link" onClick={() => pick.run(h)}>
                    {h.learner_name}
                  </button>{" "}
                  · {h.year_name}
                  {h.class_name ? ` · ${h.class_name}` : ""}
                </li>
              ))}
            </ul>
          )}
          {learner && <p className="tone-good">Linked to the school's record for {f.given_name} {f.family_name}.</p>}
        </div>
      )}
      <div className="grid-2">
        <Field label="First name">{(id) => <input id={id} required value={f.given_name} onChange={set("given_name")} />}</Field>
        <Field label="Surname">{(id) => <input id={id} required value={f.family_name} onChange={set("family_name")} />}</Field>
        <Field label="Date of birth">{(id) => <input id={id} type="date" required value={f.date_of_birth} onChange={set("date_of_birth")} />}</Field>
        <Field label="Sex">
          {(id) => (
            <select id={id} value={f.sex} onChange={set("sex")}>
              <option value="F">Female</option>
              <option value="M">Male</option>
            </select>
          )}
        </Field>
        <Field label="Class">
          {(id) => (
            <select id={id} value={f.year_code} onChange={set("year_code")}>
              <option value="P6">Primary 6</option>
              {exam.allow_primary5 && <option value="P5">Primary 5 (advanced)</option>}
            </select>
          )}
        </Field>
        <Field label="State of origin">
          {(id) => (
            <select id={id} value={f.state_of_origin} onChange={set("state_of_origin")}>
              {states.map((x) => (
                <option key={x}>{x}</option>
              ))}
            </select>
          )}
        </Field>
        <Field label="Local government area where the family lives">{(id) => <input id={id} required value={f.lga} onChange={set("lga")} />}</Field>
        <Field label="Parent or guardian">{(id) => <input id={id} required value={f.guardian_name} onChange={set("guardian_name")} />}</Field>
        <Field label="Their phone">{(id) => <input id={id} required value={f.guardian_phone} onChange={set("guardian_phone")} />}</Field>
        <Field label="Relationship">
          {(id) => (
            <select id={id} value={f.guardian_relationship} onChange={set("guardian_relationship")}>
              <option value="mother">Mother</option>
              <option value="father">Father</option>
              <option value="guardian">Guardian</option>
              <option value="grandparent">Grandparent</option>
              <option value="other">Other</option>
            </select>
          )}
        </Field>
      </div>
      {!exam.institution_id &&
        [0, 1, 2].map((n) => (
          <Field key={n} label={`Choice ${n + 1}${n ? " (optional)" : ""}`}>
            {(id) => (
              <select
                id={id}
                value={choices[n] ?? ""}
                onChange={(e) => {
                  const next = [...choices];
                  next[n] = e.target.value;
                  setChoices(next);
                }}
              >
                <option value="">—</option>
                {exam.places.map((p) => (
                  <option key={p.institution_id} value={p.institution_id}>
                    {p.school} · {p.lga}
                  </option>
                ))}
              </select>
            )}
          </Field>
        ))}
      <fieldset className="stack small">
        <legend>Documents seen</legend>
        {Object.entries(DOCUMENT).map(([k, label]) => (
          <label key={k}>
            <input type="checkbox" checked={docs.includes(k)} onChange={(e) => setDocs(e.target.checked ? [...docs, k] : docs.filter((x) => x !== k))} /> {label}
          </label>
        ))}
      </fieldset>
      <ErrorNote error={reg.error} />
      <Button busy={reg.busy} type="submit">
        Register and print the slip
      </Button>
    </form>
  );
}

// --------------------------------------------------------------------------- sitting, marking, results

function Omr({ exam }: { exam: Exam }) {
  const [text, setText] = useState("number,area,answers\n");
  const [got, setGot] = useState<{ imported: number; problems: string[] } | null>(null);
  const go = useAction(() => api<{ imported: number; problems: string[] }>(`/v1/entrance/exams/${exam.id}/omr`, { json: { csv: text } }), setGot);
  return (
    <section className="panel stack" aria-label="OMR answer sheets">
      <h2>OMR answer sheets</h2>
      <p className="small muted">Paste the scanner's file: one row per candidate and section, the letters in the section's own order, and "-" for no answer.</p>
      <textarea rows={5} aria-label="Answer sheets (CSV)" value={text} onChange={(e) => setText(e.target.value)} />
      <ErrorNote error={go.error} />
      <Button kind="secondary" busy={go.busy} onClick={() => go.run()}>
        Import the sheets
      </Button>
      {got && (
        <p role="status" className="small">
          {got.imported} sheets imported.{got.problems.length ? ` Not imported: ${got.problems.join("; ")}.` : ""}
        </p>
      )}
    </section>
  );
}

function Marking({ exam }: { exam: Exam }) {
  const v = useLoad(() => api<Items<ToMark>>(`/v1/entrance/exams/${exam.id}/marking`), [exam.id]);
  const [marks, setMarks] = useState<Record<string, string>>({});
  const mark = useAction((r: ToMark) => api(`/v1/entrance/exams/${exam.id}/marking/${r.response_id}`, { method: "PUT", json: { marks: Number(marks[r.response_id]) } }), v.reload);
  if (v.loading && !v.data) return <Loading />;
  const items = v.data?.items ?? [];
  return (
    <section className="panel stack" aria-label="Marking">
      <h2>Theory answers</h2>
      <p className="small muted">Marking is blind: no names or numbers are shown.</p>
      {items.length === 0 && <Empty title="No theory answers to mark" />}
      <ErrorNote error={mark.error} />
      {items.map((r, n) => (
        <article key={r.response_id} className="card stack">
          <strong>
            Answer {n + 1} · {r.section} · {r.words} words
          </strong>
          <p className="small muted">{r.stem}</p>
          <p className="prewrap">{r.text}</p>
          <div className="row">
            <Field label={`Marks out of ${r.max_marks}`}>
              {(id) => (
                <input
                  id={id}
                  type="number"
                  min={0}
                  max={r.max_marks}
                  value={marks[r.response_id] ?? (r.marks === null ? "" : String(r.marks))}
                  onChange={(e) => setMarks({ ...marks, [r.response_id]: e.target.value })}
                />
              )}
            </Field>
            <Button kind="secondary" busy={mark.busy} onClick={() => mark.run(r)}>
              {r.marks === null ? "Mark" : "Change"}
            </Button>
          </div>
        </article>
      ))}
    </section>
  );
}

function Results({ exam, done }: { exam: Exam; done: () => void }) {
  const v = useLoad(() => api<Items<ResultRow>>(`/v1/entrance/exams/${exam.id}/results`), [exam.id, exam.status, exam.proposed_by]);
  const [analysis, setAnalysis] = useState(false);
  const propose = useAction(() => api(`/v1/entrance/exams/${exam.id}/proposal`, { json: {} }), () => {
    v.reload();
    done();
  });
  const approve = useAction(() => api(`/v1/entrance/exams/${exam.id}/approval`, { json: {} }), done);
  const csv = useAction(async () => {
    const f = await download(`/v1/entrance/exams/${exam.id}/results.csv`);
    saveBlob(f.blob, f.name);
  });
  const areas = exam.sections.map((x) => x.area);
  return (
    <section className="panel stack" aria-label="Results">
      <div className="row">
        <h2>Results</h2>
        <Button kind="secondary" busy={csv.busy} onClick={() => csv.run()}>
          Download CSV
        </Button>
        {exam.can_manage && (
          <Button kind="secondary" onClick={() => setAnalysis(!analysis)}>
            {analysis ? "Hide item analysis" : "Item analysis"}
          </Button>
        )}
      </div>
      {v.loading && !v.data && <Loading />}
      <ErrorNote error={v.error ?? csv.error} />
      {v.data && (
        <table className="table">
          <thead>
            <tr>
              <th>Rank</th>
              <th>Candidate</th>
              {areas.map((a) => (
                <th key={a}>{AREA[a] ?? a}</th>
              ))}
              <th>Total</th>
              <th>Outcome</th>
              <th>Place</th>
            </tr>
          </thead>
          <tbody>
            {v.data.items.map((r) => (
              <tr key={r.candidate_id}>
                <td>{r.rank ?? "—"}</td>
                <td>
                  {r.name}
                  <div className="small muted">{r.number}</div>
                </td>
                {areas.map((a) => (
                  <td key={a}>{r.sections[a] ?? ""}</td>
                ))}
                <td>
                  <strong>{r.total}</strong>
                </td>
                <td>{OUTCOME[r.outcome] ?? r.outcome}</td>
                <td>
                  {r.placed_at ? `${r.placed_at} (${ROUTE[r.route ?? ""] ?? r.route})` : "—"}
                  {r.application && <div className="small muted">{r.application}</div>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {analysis && <Analysis exam={exam} />}
      {exam.status === "published" && (
        <div className="stack">
          <ErrorNote error={propose.error ?? approve.error} />
          <div className="row">
            {exam.can_manage && (
              <Button kind={exam.proposed_by ? "secondary" : "primary"} busy={propose.busy} onClick={() => propose.run()}>
                {exam.proposed_by ? "Run the selection again" : "Propose the allocation"}
              </Button>
            )}
            {exam.can_approve && exam.proposed_by && (
              <Button busy={approve.busy} onClick={() => approve.run()}>
                Approve and offer the places
              </Button>
            )}
          </div>
          <p className="small muted">Whoever proposed the allocation cannot approve it. Approval sends each place to the receiving school as an admission {exam.interview ? "waiting for the interview" : "offer"}.</p>
        </div>
      )}
    </section>
  );
}

function Analysis({ exam }: { exam: Exam }) {
  const v = useLoad(() => api<Items<SectionStats>>(`/v1/entrance/exams/${exam.id}/analysis`), [exam.id]);
  if (v.loading && !v.data) return <Loading />;
  if (v.error) return <ErrorNote error={v.error} />;
  return (
    <div className="stack" aria-label="Item analysis">
      <p className="small muted">p is the share answering correctly; D compares the top and bottom 27% of candidates. Review items flagged too hard (p below 0.2), too easy (above 0.9), or not discriminating (D below 0.2).</p>
      {v.data!.items.map((x) => (
        <details key={x.area} className="card">
          <summary>
            {x.name} · {x.sat} sat · mean {x.mean ?? "—"}%
          </summary>
          <table className="table small">
            <thead>
              <tr>
                <th>#</th>
                <th>Item</th>
                <th>p</th>
                <th>D</th>
                <th>Chosen (A-E)</th>
                <th>Review</th>
              </tr>
            </thead>
            <tbody>
              {x.items.map((i) => (
                <tr key={i.item_id}>
                  <td>{i.position}</td>
                  <td>
                    {i.stem}
                    <div className="muted">{topicText(i.topic)}</div>
                  </td>
                  <td>{i.p ?? "—"}</td>
                  <td>{i.d ?? "—"}</td>
                  <td>{i.choices.map((n, k) => `${LETTERS[k]}${k === i.key ? "*" : ""} ${n}`).join(" · ")}</td>
                  <td className={i.flags.length ? "tone-bad" : undefined}>{i.flags.join("; ") || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </details>
      ))}
    </div>
  );
}

// --------------------------------------------------------------------------- item bank

export function ItemBankPage() {
  const [area, setArea] = useState("mathematics");
  const v = useLoad(() => api<Items<Item> & { syllabus: Record<string, string[]> }>("/v1/entrance/items", { query: { area } }), [area]);
  const retire = useAction((i: Item) => api(`/v1/entrance/items/${i.id}/retire`, { json: {} }), v.reload);
  return (
    <div className="page">
      <PageHead eyebrow="Entrance examinations" title="Item bank">
        <Link className="btn btn-quiet" to="/entrance">
          Examinations
        </Link>
      </PageHead>
      <p className="small muted">Questions are written against the Primary 4-6 syllabus. An item used in an examination is locked; to correct it, retire it and write a new one.</p>
      <Field label="Section">
        {(id) => (
          <select id={id} value={area} onChange={(e) => setArea(e.target.value)}>
            {Object.entries(AREA).map(([k, label]) => (
              <option key={k} value={k}>
                {label}
              </option>
            ))}
          </select>
        )}
      </Field>
      {v.loading && !v.data && <Loading />}
      <ErrorNote error={v.error ?? retire.error} />
      {v.data && v.data.items.length === 0 && <Empty title="No items for this section yet" />}
      {v.data && v.data.items.length > 0 && (
        <ol className="stack">
          {v.data.items.map((i) => (
            <li key={i.id} className="card stack small">
              <strong>{i.stem}</strong>
              {i.options.length > 0 && (
                <ol type="A">
                  {i.options.map((o, k) => (
                    <li key={o} className={k === i.answer_key ? "tone-good" : undefined}>
                      {o}
                      {k === i.answer_key && " (key)"}
                    </li>
                  ))}
                </ol>
              )}
              <span className="muted">
                {topicText(i.topic)} · {i.level} · {i.max_marks} mark{i.max_marks === 1 ? "" : "s"}
                {i.locked && " · used, locked"}
              </span>
              <div>
                <button type="button" className="link" onClick={() => retire.run(i)}>
                  Retire
                </button>
              </div>
            </li>
          ))}
        </ol>
      )}
      {v.data && <AddItem area={area} topics={v.data.syllabus[area] ?? []} done={v.reload} />}
    </div>
  );
}

function AddItem({ area, topics, done }: { area: string; topics: string[]; done: () => void }) {
  const theory = area === "composition" || area === "maths_workings";
  const [topic, setTopic] = useState("");
  const [level, setLevel] = useState("P6");
  const [stem, setStem] = useState("");
  const [options, setOptions] = useState(["", "", "", ""]);
  const [key, setKey] = useState(0);
  const [marks, setMarks] = useState("10");
  const add = useAction(
    () =>
      api("/v1/entrance/items", {
        json: theory
          ? { area, topic: topic || topics[0], level, stem: stem.trim(), max_marks: Number(marks) }
          : { area, topic: topic || topics[0], level, stem: stem.trim(), options: options.map((o) => o.trim()).filter(Boolean), answer_key: key },
      }),
    () => {
      setStem("");
      setOptions(["", "", "", ""]);
      done();
    },
  );
  return (
    <form
      className="panel stack"
      aria-label="Write an item"
      onSubmit={(e) => {
        e.preventDefault();
        void add.run();
      }}
    >
      <h2>Write an item: {AREA[area]}</h2>
      <div className="grid-2">
        <Field label="Topic">
          {(id) => (
            <select id={id} value={topic || topics[0]} onChange={(e) => setTopic(e.target.value)}>
              {topics.map((t) => (
                <option key={t} value={t}>
                  {topicText(t)}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label="Level">
          {(id) => (
            <select id={id} value={level} onChange={(e) => setLevel(e.target.value)}>
              <option value="P4">Primary 4</option>
              <option value="P5">Primary 5</option>
              <option value="P6">Primary 6</option>
            </select>
          )}
        </Field>
      </div>
      <Field label="Question">{(id) => <textarea id={id} rows={2} required minLength={5} maxLength={1000} value={stem} onChange={(e) => setStem(e.target.value)} />}</Field>
      {theory ? (
        <Field label="Marks">{(id) => <input id={id} type="number" min={2} max={50} value={marks} onChange={(e) => setMarks(e.target.value)} />}</Field>
      ) : (
        <fieldset className="stack">
          <legend>Options (4 or 5); choose the key</legend>
          {[0, 1, 2, 3, 4].map((k) => (
            <div key={k} className="row">
              <input type="radio" name="key" aria-label={`Option ${LETTERS[k]} is the key`} checked={key === k} onChange={() => setKey(k)} />
              <input
                aria-label={`Option ${LETTERS[k]}${k === 4 ? " (optional)" : ""}`}
                maxLength={200}
                value={options[k] ?? ""}
                onChange={(e) => {
                  const next = [...options];
                  next[k] = e.target.value;
                  setOptions(next);
                }}
              />
            </div>
          ))}
        </fieldset>
      )}
      <ErrorNote error={add.error} />
      <Button busy={add.busy} type="submit">
        Add to the bank
      </Button>
    </form>
  );
}

// --------------------------------------------------------------------------- families

export function MyEntrancePage() {
  const v = useLoad(() => api<Items<FamilyResult>>("/v1/my/entrance"), []);
  return (
    <div className="page">
      <PageHead eyebrow="Primary 6 to JSS 1" title="Entrance examinations" />
      {v.loading && !v.data && <Loading />}
      <ErrorNote error={v.error} />
      {v.data && v.data.items.length === 0 && <Empty title="Your children are not registered for an entrance examination" />}
      {v.data?.items.map((r) => (
        <article key={r.number} className="card stack">
          <h2>{r.name}</h2>
          <Dl
            rows={[
              ["Examination", r.exam],
              ["Examination number", r.number],
              ["Result", familyText(r)],
              ...(r.total ? ([["Score", `${r.total}%`]] as [string, string][]) : []),
              ...(r.application ? ([["Admission reference", r.application]] as [string, string][]) : []),
            ]}
          />
          {r.placed_at && !r.interview && <p className="small muted">Accept the place with the school before the offer expires.</p>}
        </article>
      ))}
    </div>
  );
}
