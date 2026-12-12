/**
 * Army education for the Army's own people (ADR-051).
 *
 * - Wards of personnel: each learner whose parent or guardian is a member of the Army, with the
 *   sponsor's Army number, rank, unit, formation and service status; verified by an Education
 *   Corps officer. The school's registrar and head and the Army authorities see them; a parent
 *   sees only their own child's.
 * - Fee concessions: the Directorate's rules by service status, approved by a second officer;
 *   a ward's concession becomes the learner's funding in the fees module once approved.
 * - Postings: a sponsor's posting order and the ward's transfer to a Command School near the new
 *   posting; the receiving school sees why.
 * - The Education Corps' courses, their sittings and each member's course record.
 * - The Army College of Education's programmes, intakes and students.
 */
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { api } from "../api";
import { date, dateTime, words } from "../format";
import { useLoad, useSession } from "../session";
import { Button, DemoBadge, Dl, Empty, ErrorNote, Field, Loading, PageHead, Status, useAction } from "../components/ui";
import { naira, toMinor } from "./Fees";

// --------------------------------------------------------------------------- types

export interface Person {
  id: string;
  army_number: string;
  rank_code: string;
  rank_name: string;
  rank_group: "officers" | "soldiers";
  name: string;
  unit: string;
  formation: string;
  service_status: "serving" | "retired" | "deceased" | "discharged";
  killed_in_service: boolean;
  linked_to_parent: boolean;
  demo: boolean;
}

interface TrailEvent {
  action: string;
  at: string;
  by: string | null;
  note: string | null;
}

export interface Concession {
  id: string;
  rule_id: string;
  rule_name: string;
  percent_bp: number | null;
  amount_minor: number | null;
  starts_on: string;
  status: string;
  award_id: string | null;
  note: string | null;
}

interface Ward {
  id: string;
  learner_id: string;
  learner_name: string;
  learner_number: string;
  institution_id: string | null;
  institution_name: string | null;
  year_name: string | null;
  sponsor: Person;
  relationship: string;
  status: string;
  verified_by: string | null;
  verified_at: string | null;
  note: string | null;
  demo: boolean;
  concessions: Concession[];
  trail: TrailEvent[];
}

interface Rule {
  id: string;
  name: string;
  basis: string;
  percent_bp: number | null;
  amount_minor: number | null;
  charges: string[] | null;
  status: string;
  verification: "confirmed" | "to_confirm";
  proposed_by: string | null;
  approved_by: string | null;
}

interface Welfare {
  personnel: Record<string, number>;
  wards: Record<string, number>;
  wards_by_school: Record<string, number>;
  rules: Record<string, number>;
  concessions: Record<string, number>;
  postings: Record<string, number>;
  posting_transfers: Record<string, number>;
  transfers_by_formation: Record<string, number>;
}

interface Incoming {
  transfer_id: string;
  learner_name: string;
  learner_number: string;
  from_institution: string;
  year_code: string;
  effective_on: string;
  status: string;
  order_ref: string;
  sponsor_rank: string;
  sponsor_unit: string;
  to_formation: string;
  posting_reason: string;
}

interface Reference {
  ranks: { code: string; name: string; group: string }[];
  ranks_verification: string;
  ranks_note: string;
  service_statuses: string[];
  concession_bases: string[];
  charges: Record<string, string>;
  course_categories: string[];
  nacoe_note: string;
}

// --------------------------------------------------------------------------- helpers

/** "25%" or "₦5,000.00 a period": what a concession takes off. */
export function concessionValue(c: { percent_bp: number | null; amount_minor: number | null }): string {
  if (c.percent_bp != null) {
    const p = c.percent_bp / 100;
    return `${Number.isInteger(p) ? p : p.toFixed(2)}%`;
  }
  return c.amount_minor != null ? `${naira(c.amount_minor)} a period` : "—";
}

const BASIS: Record<string, string> = {
  serving: "Serving personnel",
  retired: "Retired personnel",
  deceased: "Deceased personnel",
  discharged: "Discharged personnel",
  killed_in_service: "Killed in service",
};

/** How a member's service reads on a screen: "Serving", "Deceased (killed in service)". */
export function serviceLabel(p: Pick<Person, "service_status" | "killed_in_service">): string {
  return p.killed_in_service ? "Deceased (killed in service)" : words(p.service_status);
}

/** Percentage typed on the form (e.g. "12.5") as basis points, or null. */
export function toBasisPoints(text: string): number | null {
  const t = text.replace(/[%\s]/g, "");
  if (!/^\d+(\.\d{1,2})?$/.test(t)) return null;
  const bp = Math.round(Number(t) * 100);
  return bp >= 1 && bp <= 10_000 ? bp : null;
}

function Tiles({ title, counts }: { title: string; counts: Record<string, number> }) {
  const rows = Object.entries(counts);
  return (
    <div className="card">
      <h3>{title}</h3>
      {rows.length === 0 ? (
        <p className="muted small">None yet.</p>
      ) : (
        <div className="tiles">
          {rows.map(([k, v]) => (
            <div className="tile" key={k}>
              <span className="tile-label">{words(k)}</span>
              <span className="tile-value">{v.toLocaleString()}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function Trail({ events }: { events: TrailEvent[] }) {
  if (events.length === 0) return null;
  return (
    <section className="card" aria-label="Trail">
      <h2>Trail</h2>
      <ol className="small">
        {events.map((e, i) => (
          <li key={i}>
            {dateTime(e.at)}: <strong>{e.action}</strong>
            {e.by ? ` by ${e.by}` : ""}
            {e.note ? `: ${e.note}` : ""}
          </li>
        ))}
      </ol>
    </section>
  );
}

/** The member of the Army with this number (the API says when there is none). */
async function member(number: string): Promise<Person> {
  const [p] = await api<Person[]>("/v1/defence/personnel", { query: { army_number: number } });
  if (!p) throw new Error("No member of the Army with that number is recorded.");
  return p;
}

function ToConfirm({ v }: { v: string }) {
  return v === "to_confirm" ? <span className="status tone-warn">To confirm</span> : <span className="status tone-good">Confirmed</span>;
}

// --------------------------------------------------------------------------- wards

export function ArmyWardsPage() {
  const s = useSession();
  const staff = s.can("army_ward:view");
  const [status, setStatus] = useState("");
  const wards = useLoad(() => api<Ward[]>("/v1/defence/wards", { query: status ? { status } : {} }), [status]);
  const welfare = useLoad(() => (staff ? api<Welfare>("/v1/defence/army/welfare") : Promise.resolve(null)), [staff]);
  const inst = s.institution;
  const incoming = useLoad(
    () =>
      inst && s.can("learner:register", "army_ward:view")
        ? api<Incoming[]>(`/v1/defence/schools/${inst.id}/posting-transfers`)
        : Promise.resolve([] as Incoming[]),
    [inst?.id],
  );
  if (wards.loading && !wards.data) return <Loading what="Loading wards of personnel" />;
  if (wards.error && !wards.data) return <ErrorNote error={wards.error} />;
  const rows = wards.data ?? [];
  return (
    <div className="page">
      <PageHead eyebrow="Army education" title={staff ? "Wards of personnel" : "Your child's Army sponsor"}>
        {staff && s.can("army_posting:manage") && <Link to="/army/postings">Postings</Link>}
      </PageHead>
      {!staff && (
        <p className="muted">
          The member of the Army your child's school has recorded as their sponsor, and any fee concession the
          Directorate has approved. Speak to the school's registrar if anything is wrong.
        </p>
      )}
      {staff && welfare.data && (
        <section aria-label="Counts" className="grid-2">
          <Tiles title="Wards" counts={welfare.data.wards} />
          <Tiles title="Sponsors' service" counts={welfare.data.personnel} />
          <Tiles title="Concessions" counts={welfare.data.concessions} />
          <Tiles title="Transfers from postings" counts={welfare.data.posting_transfers} />
        </section>
      )}
      {staff && (
        <div className="filters">
          <Field label="Status">
            {(id) => (
              <select id={id} value={status} onChange={(e) => setStatus(e.target.value)}>
                <option value="">Every status</option>
                {["pending", "verified", "rejected", "ended"].map((v) => (
                  <option key={v} value={v}>
                    {words(v)}
                  </option>
                ))}
              </select>
            )}
          </Field>
        </div>
      )}
      <section className="card" aria-label="Wards">
        {rows.length === 0 ? (
          <Empty title="No wards recorded">A learner is recorded as a ward by the school's registrar or the Army.</Empty>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>Learner</th>
                <th>School and year</th>
                <th>Sponsor</th>
                <th>Service</th>
                <th>Ward</th>
                <th>Concession</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((w) => {
                const live = w.concessions.find((c) => c.status === "approved" || c.status === "proposed");
                return (
                  <tr key={w.id}>
                    <td>
                      <Link to={`/army/wards/${w.id}`}>{w.learner_name}</Link> <DemoBadge demo={w.demo} />
                      <div className="small muted">{w.learner_number}</div>
                    </td>
                    <td className="small">
                      {w.institution_name ?? "Not enrolled"}
                      {w.year_name ? `, ${w.year_name}` : ""}
                    </td>
                    <td className="small">
                      {w.sponsor.rank_name} {w.sponsor.name}
                      <div className="muted">
                        {w.sponsor.army_number} · {w.sponsor.unit}
                      </div>
                    </td>
                    <td className="small">{serviceLabel(w.sponsor)}</td>
                    <td>
                      <Status value={w.status} />
                    </td>
                    <td className="small">
                      {live ? (
                        <>
                          {concessionValue(live)} <Status value={live.status} />
                        </>
                      ) : (
                        "—"
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </section>
      {(incoming.data?.length ?? 0) > 0 && (
        <section className="card" aria-label="Transfers from postings">
          <h2>Coming to {inst?.name} after a posting</h2>
          <p className="small muted">Accept or decline each transfer on the school's transfers screen, as any other.</p>
          <table className="table">
            <thead>
              <tr>
                <th>Learner</th>
                <th>From</th>
                <th>Posting order</th>
                <th>Why</th>
                <th>Transfer</th>
              </tr>
            </thead>
            <tbody>
              {incoming.data!.map((t) => (
                <tr key={t.transfer_id}>
                  <td>
                    {t.learner_name}
                    <div className="small muted">
                      {t.learner_number} · {t.year_code}
                    </div>
                  </td>
                  <td className="small">{t.from_institution}</td>
                  <td className="small">
                    {t.order_ref}
                    <div className="muted">
                      {t.sponsor_rank}, {t.sponsor_unit} ({t.to_formation}) from {date(t.effective_on)}
                    </div>
                  </td>
                  <td className="small">{t.posting_reason}</td>
                  <td>
                    <Status value={t.status} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
      {staff && <ConcessionRules />}
      {s.can("army_ward:record") && <RecordWard onDone={wards.reload} />}
    </div>
  );
}

function RecordWard({ onDone }: { onDone: () => void }) {
  const ref = useLoad(() => api<Reference>("/v1/defence/army/reference"), []);
  const [number, setNumber] = useState("");
  const [found, setFound] = useState<Person | null>(null);
  const [rank, setRank] = useState("");
  const [name, setName] = useState("");
  const [unit, setUnit] = useState("");
  const [formation, setFormation] = useState("");
  const [learner, setLearner] = useState("");
  const [rel, setRel] = useState("child");
  const find = useAction(
    () => api<Person[]>("/v1/defence/personnel", { query: { army_number: number } }),
    (r) => setFound(r[0] ?? null),
  );
  const add = useAction(
    () =>
      api<Person>("/v1/defence/personnel", {
        method: "POST",
        json: { army_number: number, rank_code: rank, name, unit, formation },
      }),
    (p) => setFound(p),
  );
  const ward = useAction(
    () => api("/v1/defence/wards", { method: "POST", json: { learner_id: learner.trim(), sponsor_id: found!.id, relationship: rel } }),
    () => {
      setLearner("");
      onDone();
    },
  );
  return (
    <section className="card" aria-label="Record a ward">
      <h2>Record a ward</h2>
      <p className="small muted">
        Find the member by Army number, or record them; then give the learner's record ID. An Education Corps officer
        verifies it. {ref.data?.ranks_verification === "to_confirm" && ref.data.ranks_note}
      </p>
      <div className="filters">
        <Field label="Army number">{(id) => <input id={id} value={number} onChange={(e) => setNumber(e.target.value)} />}</Field>
        <Button kind="secondary" busy={find.busy} disabled={number.trim().length < 3} onClick={() => void find.run()}>
          Find
        </Button>
      </div>
      <ErrorNote error={find.error} />
      {found ? (
        <p>
          <strong>
            {found.rank_name} {found.name}
          </strong>{" "}
          ({found.army_number}), {found.unit}, {found.formation}. {serviceLabel(found)}.
        </p>
      ) : (
        find.error != null && (
          <div className="filters">
            <Field label="Rank">
              {(id) => (
                <select id={id} value={rank} onChange={(e) => setRank(e.target.value)}>
                  <option value="">Choose</option>
                  {(ref.data?.ranks ?? []).map((r) => (
                    <option key={r.code} value={r.code}>
                      {r.name}
                    </option>
                  ))}
                </select>
              )}
            </Field>
            <Field label="Name">{(id) => <input id={id} value={name} onChange={(e) => setName(e.target.value)} />}</Field>
            <Field label="Unit">{(id) => <input id={id} value={unit} onChange={(e) => setUnit(e.target.value)} />}</Field>
            <Field label="Formation">{(id) => <input id={id} value={formation} onChange={(e) => setFormation(e.target.value)} />}</Field>
            <Button busy={add.busy} disabled={!rank || !name || !unit || !formation} onClick={() => void add.run()}>
              Record the member
            </Button>
            <ErrorNote error={add.error} />
          </div>
        )
      )}
      {found && (
        <div className="filters">
          <Field label="Learner record ID">{(id) => <input id={id} value={learner} onChange={(e) => setLearner(e.target.value)} />}</Field>
          <Field label="Relationship">
            {(id) => (
              <select id={id} value={rel} onChange={(e) => setRel(e.target.value)}>
                <option value="child">Child</option>
                <option value="ward">Ward</option>
                <option value="dependant">Dependant</option>
              </select>
            )}
          </Field>
          <Button busy={ward.busy} disabled={learner.trim().length < 30} onClick={() => void ward.run()}>
            Record the ward
          </Button>
          <ErrorNote error={ward.error} />
        </div>
      )}
    </section>
  );
}

function ConcessionRules() {
  const s = useSession();
  const rules = useLoad(() => api<Rule[]>("/v1/defence/concession-rules"), []);
  const ref = useLoad(() => api<Reference>("/v1/defence/army/reference"), []);
  const [name, setName] = useState("");
  const [basis, setBasis] = useState("serving");
  const [pct, setPct] = useState("");
  const [amount, setAmount] = useState("");
  const [tuitionOnly, setTuitionOnly] = useState(true);
  const decide = useAction(
    (id: string, approve: boolean) =>
      api(`/v1/defence/concession-rules/${id}/decide`, {
        method: "POST",
        json: { approve, note: approve ? null : "Not approved by the Directorate" },
      }),
    rules.reload,
  );
  const propose = useAction(
    () =>
      api("/v1/defence/concession-rules", {
        method: "POST",
        json: {
          name,
          basis,
          percent_bp: pct ? toBasisPoints(pct) : null,
          amount_minor: amount ? toMinor(amount) : null,
          charges: tuitionOnly ? ["TUITION"] : null,
          verification: "to_confirm",
        },
      }),
    () => {
      setName("");
      setPct("");
      setAmount("");
      rules.reload();
    },
  );
  const list = rules.data ?? [];
  return (
    <section className="card" aria-label="Fee concessions">
      <h2>Fee concessions</h2>
      <p className="small muted">
        Set by the Directorate of Command Schools Services and active once a second officer approves. A ward's
        concession becomes the learner's funding in the fees module, so each billing run applies it.
      </p>
      <ErrorNote error={rules.error ?? decide.error} />
      <table className="table">
        <thead>
          <tr>
            <th>Concession</th>
            <th>For</th>
            <th>Worth</th>
            <th>Rate</th>
            <th>Status</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {list.map((r) => (
            <tr key={r.id}>
              <td>{r.name}</td>
              <td className="small">{BASIS[r.basis] ?? r.basis}</td>
              <td className="small">
                {concessionValue(r)}
                {r.charges ? ` of ${r.charges.map((c) => ref.data?.charges[c] ?? c).join(", ").toLowerCase()}` : " of every charge"}
              </td>
              <td>
                <ToConfirm v={r.verification} />
              </td>
              <td>
                <Status value={r.status} />
                {r.approved_by && <div className="small muted">by {r.approved_by}</div>}
              </td>
              <td>
                {r.status === "proposed" && s.can("army_concession:approve") && (
                  <>
                    <Button kind="secondary" busy={decide.busy} onClick={() => void decide.run(r.id, true)}>
                      Approve
                    </Button>{" "}
                    <Button kind="quiet" busy={decide.busy} onClick={() => void decide.run(r.id, false)}>
                      Reject
                    </Button>
                  </>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {s.can("army_concession:set") && (
        <div className="filters">
          <Field label="Name">{(id) => <input id={id} value={name} onChange={(e) => setName(e.target.value)} />}</Field>
          <Field label="For">
            {(id) => (
              <select id={id} value={basis} onChange={(e) => setBasis(e.target.value)}>
                {Object.entries(BASIS).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Field label="Percentage" hint="or a fixed amount">
            {(id) => <input id={id} value={pct} inputMode="decimal" onChange={(e) => setPct(e.target.value)} />}
          </Field>
          <Field label="Amount a period (₦)">
            {(id) => <input id={id} value={amount} inputMode="decimal" onChange={(e) => setAmount(e.target.value)} />}
          </Field>
          <label className="check">
            <input type="checkbox" checked={tuitionOnly} onChange={(e) => setTuitionOnly(e.target.checked)} /> Tuition only
          </label>
          <Button busy={propose.busy} disabled={name.trim().length < 3 || (!pct && !amount)} onClick={() => void propose.run()}>
            Propose the concession
          </Button>
          <ErrorNote error={propose.error} />
        </div>
      )}
    </section>
  );
}

export function ArmyWardPage() {
  const { id } = useParams();
  const s = useSession();
  const w = useLoad(() => api<Ward>(`/v1/defence/wards/${id}`), [id]);
  const eligible = useLoad(
    () => (s.can("army_concession:set") ? api<Rule[]>(`/v1/defence/wards/${id}/rules`) : Promise.resolve([] as Rule[])),
    [id],
  );
  const [note, setNote] = useState("");
  const [rule, setRule] = useState("");
  const verify = useAction(
    (accept: boolean) => api<Ward>(`/v1/defence/wards/${id}/verify`, { method: "POST", json: { accept, note: note || null } }),
    () => {
      setNote("");
      w.reload();
      eligible.reload();
    },
  );
  const propose = useAction(
    () => api<Ward>(`/v1/defence/wards/${id}/concessions`, { method: "POST", json: { rule_id: rule } }),
    w.reload,
  );
  const decide = useAction(
    (cid: string, approve: boolean) =>
      api<Ward>(`/v1/defence/concessions/${cid}/decide`, {
        method: "POST",
        json: { approve, note: approve ? null : note || "Not approved" },
      }),
    w.reload,
  );
  if (w.loading && !w.data) return <Loading />;
  if (w.error && !w.data) return <ErrorNote error={w.error} />;
  const x = w.data!;
  const live = x.concessions.some((c) => c.status === "approved" || c.status === "proposed");
  return (
    <div className="page">
      <PageHead eyebrow="Ward of personnel" title={x.learner_name}>
        <Link to="/army/wards">All wards</Link>
      </PageHead>
      <DemoBadge demo={x.demo} />
      <section className="card" aria-label="Ward">
        <h2>
          Ward <Status value={x.status} />
        </h2>
        <Dl
          rows={[
            ["Learner number", x.learner_number],
            ["School", `${x.institution_name ?? "Not enrolled"}${x.year_name ? `, ${x.year_name}` : ""}`],
            ["Relationship", words(x.relationship)],
            ["Verified", x.verified_by ? `${x.verified_by}, ${dateTime(x.verified_at)}` : "Not yet"],
            ["Note", x.note ?? "—"],
          ]}
        />
        {x.status === "pending" && s.can("army_ward:verify") && (
          <div className="filters">
            <Field label="Note" hint="needed to reject">
              {(nid) => <input id={nid} value={note} onChange={(e) => setNote(e.target.value)} />}
            </Field>
            <Button busy={verify.busy} onClick={() => void verify.run(true)}>
              Verify the ward
            </Button>
            <Button kind="danger" busy={verify.busy} onClick={() => void verify.run(false)}>
              Reject
            </Button>
            <ErrorNote error={verify.error} />
          </div>
        )}
      </section>
      <section className="card" aria-label="Sponsor">
        <h2>Sponsor</h2>
        <Dl
          rows={[
            ["Army number", x.sponsor.army_number],
            ["Rank", `${x.sponsor.rank_name} (${words(x.sponsor.rank_group)})`],
            ["Name", x.sponsor.name],
            ["Unit", x.sponsor.unit],
            ["Formation", x.sponsor.formation],
            ["Service", serviceLabel(x.sponsor)],
          ]}
        />
      </section>
      <section className="card" aria-label="Fee concession">
        <h2>Fee concession</h2>
        {x.concessions.length === 0 && <p className="muted">No concession yet.</p>}
        {x.concessions.length > 0 && (
          <table className="table">
            <thead>
              <tr>
                <th>Concession</th>
                <th>Worth</th>
                <th>From</th>
                <th>Status</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {x.concessions.map((c) => (
                <tr key={c.id}>
                  <td>{c.rule_name}</td>
                  <td>{concessionValue(c)}</td>
                  <td>{date(c.starts_on)}</td>
                  <td>
                    <Status value={c.status} />
                    {c.award_id && <div className="small muted">in the fees module</div>}
                  </td>
                  <td>
                    {c.status === "proposed" && s.can("army_concession:approve") && (
                      <>
                        <Button kind="secondary" busy={decide.busy} onClick={() => void decide.run(c.id, true)}>
                          Approve the concession
                        </Button>{" "}
                        <Button kind="quiet" busy={decide.busy} onClick={() => void decide.run(c.id, false)}>
                          Reject
                        </Button>
                      </>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <ErrorNote error={decide.error} />
        {x.status === "verified" && !live && s.can("army_concession:set") && (
          <div className="filters">
            <Field label="Concession">
              {(rid) => (
                <select id={rid} value={rule} onChange={(e) => setRule(e.target.value)}>
                  <option value="">Choose</option>
                  {(eligible.data ?? []).map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.name} ({concessionValue(r)})
                    </option>
                  ))}
                </select>
              )}
            </Field>
            <Button busy={propose.busy} disabled={!rule} onClick={() => void propose.run()}>
              Propose
            </Button>
            <ErrorNote error={propose.error} />
          </div>
        )}
      </section>
      <Trail events={x.trail} />
    </div>
  );
}

// --------------------------------------------------------------------------- postings

interface PostingWard {
  ward_id: string;
  learner_name: string;
  institution_name: string | null;
  year_name: string | null;
  enrolment_id: string | null;
  choices: { institution_id: string; name: string; why: string }[];
  transfer_id: string | null;
  transfer_status: string | null;
  to_institution: string | null;
}

interface Posting {
  id: string;
  sponsor: Person;
  order_ref: string;
  from_formation: string;
  from_unit: string;
  to_formation: string;
  to_unit: string;
  to_state: string | null;
  effective_on: string;
  reason: string;
  status: string;
  wards: PostingWard[];
  trail: TrailEvent[];
}

export function ArmyPostingsPage() {
  const nav = useNavigate();
  const list = useLoad(() => api<Posting[]>("/v1/defence/postings"), []);
  const [number, setNumber] = useState("");
  const [ref, setRef] = useState("");
  const [formation, setFormation] = useState("");
  const [unit, setUnit] = useState("");
  const [state, setState] = useState("");
  const [on, setOn] = useState("");
  const [reason, setReason] = useState("");
  const record = useAction(
    async () => {
      const p = await member(number);
      return api<Posting>("/v1/defence/postings", {
        method: "POST",
        json: {
          sponsor_id: p.id,
          order_ref: ref,
          to_formation: formation,
          to_unit: unit,
          to_state: state || null,
          effective_on: on,
          reason,
        },
      });
    },
    (p) => nav(`/army/postings/${p.id}`),
  );
  if (list.loading && !list.data) return <Loading what="Loading posting orders" />;
  if (list.error && !list.data) return <ErrorNote error={list.error} />;
  return (
    <div className="page">
      <PageHead eyebrow="Army education" title="Postings">
        <Link to="/army/wards">Wards of personnel</Link>
      </PageHead>
      <p className="muted">
        When a member is posted, each verified ward's transfer to a Command School near the new posting starts from the
        posting order. The receiving school accepts it as any transfer, and sees the posting's reason.
      </p>
      <section className="card" aria-label="Posting orders">
        {(list.data ?? []).length === 0 ? (
          <Empty title="No posting orders recorded" />
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>Order</th>
                <th>Member</th>
                <th>From</th>
                <th>To</th>
                <th>Effective</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {list.data!.map((p) => (
                <tr key={p.id}>
                  <td>
                    <Link to={`/army/postings/${p.id}`}>{p.order_ref}</Link>
                  </td>
                  <td className="small">
                    {p.sponsor.rank_name} {p.sponsor.name} <DemoBadge demo={p.sponsor.demo} />
                  </td>
                  <td className="small">
                    {p.from_unit} ({p.from_formation})
                  </td>
                  <td className="small">
                    {p.to_unit} ({p.to_formation})
                  </td>
                  <td>{date(p.effective_on)}</td>
                  <td>
                    <Status value={p.status} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
      <section className="card" aria-label="Record a posting order">
        <h2>Record a posting order</h2>
        <div className="filters">
          <Field label="Army number">{(id) => <input id={id} value={number} onChange={(e) => setNumber(e.target.value)} />}</Field>
          <Field label="Order reference">{(id) => <input id={id} value={ref} onChange={(e) => setRef(e.target.value)} />}</Field>
          <Field label="New formation">{(id) => <input id={id} value={formation} onChange={(e) => setFormation(e.target.value)} />}</Field>
          <Field label="New unit">{(id) => <input id={id} value={unit} onChange={(e) => setUnit(e.target.value)} />}</Field>
          <Field label="State">{(id) => <input id={id} value={state} onChange={(e) => setState(e.target.value)} />}</Field>
          <Field label="Effective">{(id) => <input id={id} type="date" value={on} onChange={(e) => setOn(e.target.value)} />}</Field>
          <Field label="Reason">{(id) => <input id={id} value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
          <Button busy={record.busy} disabled={!number || !ref || !formation || !unit || !on || reason.length < 3} onClick={() => void record.run()}>
            Record the posting
          </Button>
        </div>
        <ErrorNote error={record.error} />
      </section>
    </div>
  );
}

export function ArmyPostingPage() {
  const { id } = useParams();
  const p = useLoad(() => api<Posting>(`/v1/defence/postings/${id}`), [id]);
  const [picked, setPicked] = useState<Record<string, string>>({});
  const start = useAction(
    () =>
      api<Posting>(`/v1/defence/postings/${id}/transfers`, {
        method: "POST",
        json: { choices: Object.entries(picked).filter(([, v]) => v).map(([ward_id, institution_id]) => ({ ward_id, institution_id })) },
      }),
    () => {
      setPicked({});
      p.reload();
    },
  );
  if (p.loading && !p.data) return <Loading />;
  if (p.error && !p.data) return <ErrorNote error={p.error} />;
  const x = p.data!;
  const open = x.wards.filter((w) => !w.transfer_id && w.enrolment_id);
  return (
    <div className="page">
      <PageHead eyebrow="Posting order" title={x.order_ref}>
        <Link to="/army/postings">All postings</Link>
      </PageHead>
      <section className="card" aria-label="Posting">
        <h2>
          Posting <Status value={x.status} />
        </h2>
        <Dl
          rows={[
            ["Member", `${x.sponsor.rank_name} ${x.sponsor.name} (${x.sponsor.army_number})`],
            ["From", `${x.from_unit}, ${x.from_formation}`],
            ["To", `${x.to_unit}, ${x.to_formation}${x.to_state ? `, ${x.to_state} State` : ""}`],
            ["Effective", date(x.effective_on)],
            ["Reason", x.reason],
          ]}
        />
      </section>
      <section className="card" aria-label="Wards">
        <h2>Wards</h2>
        {x.wards.length === 0 && <p className="muted">The member has no verified wards.</p>}
        {x.wards.length > 0 && (
          <table className="table">
            <thead>
              <tr>
                <th>Learner</th>
                <th>Now at</th>
                <th>Transfer to</th>
              </tr>
            </thead>
            <tbody>
              {x.wards.map((w) => (
                <tr key={w.ward_id}>
                  <td>{w.learner_name}</td>
                  <td className="small">
                    {w.institution_name ?? "Not enrolled"}
                    {w.year_name ? `, ${w.year_name}` : ""}
                  </td>
                  <td className="small">
                    {w.transfer_id ? (
                      <>
                        {w.to_institution} <Status value={w.transfer_status ?? ""} />
                      </>
                    ) : w.enrolment_id && x.status !== "cancelled" ? (
                      <select
                        aria-label={`School for ${w.learner_name}`}
                        value={picked[w.ward_id] ?? ""}
                        onChange={(e) => setPicked({ ...picked, [w.ward_id]: e.target.value })}
                      >
                        <option value="">Choose a school</option>
                        {w.choices.map((c) => (
                          <option key={c.institution_id} value={c.institution_id}>
                            {c.name} ({c.why})
                          </option>
                        ))}
                      </select>
                    ) : (
                      "—"
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {open.length > 0 && x.status !== "cancelled" && (
          <Button busy={start.busy} disabled={!Object.values(picked).some(Boolean)} onClick={() => void start.run()}>
            Start the transfers
          </Button>
        )}
        <ErrorNote error={start.error} />
      </section>
      <Trail events={x.trail} />
    </div>
  );
}

// --------------------------------------------------------------------------- NAEC courses

interface Course {
  id: string;
  code: string;
  title: string;
  category: string;
  course_for: string;
  weeks: number;
  pass_mark: number;
  verification: string;
  note: string | null;
  sittings: number;
  trained: number;
}

interface Sitting {
  id: string;
  course_id: string;
  course_code: string;
  course_title: string;
  institution_name: string;
  name: string;
  starts_on: string;
  ends_on: string;
  capacity: number;
  status: string;
  enrolled: number;
  results: Record<string, number>;
  students: { id: string; person: Person; result: string; score: number | null; remarks: string | null }[];
  trail: TrailEvent[];
}

export function ArmyCoursesPage() {
  const cs = useLoad(() => api<Course[]>("/v1/defence/naec/courses"), []);
  const ss = useLoad(() => api<Sitting[]>("/v1/defence/naec/sittings"), []);
  if (cs.loading && !cs.data) return <Loading what="Loading the Corps' courses" />;
  if (cs.error && !cs.data) return <ErrorNote error={cs.error} />;
  return (
    <div className="page">
      <PageHead eyebrow="Nigerian Army Education Corps" title="Courses" />
      <p className="small muted">
        Courses marked to confirm are illustrative until the Corps supplies its own catalogue; the catalogue is data, so a
        correction is made there, not in the program.
      </p>
      <section className="card" aria-label="Catalogue">
        <h2>Catalogue</h2>
        <table className="table">
          <thead>
            <tr>
              <th>Code</th>
              <th>Course</th>
              <th>For</th>
              <th className="num">Weeks</th>
              <th className="num">Pass mark</th>
              <th>Record</th>
              <th className="num">Sittings</th>
              <th className="num">Passed</th>
            </tr>
          </thead>
          <tbody>
            {cs.data!.map((c) => (
              <tr key={c.id}>
                <td>{c.code}</td>
                <td>{c.title}</td>
                <td className="small">{words(c.course_for)}</td>
                <td className="num">{c.weeks}</td>
                <td className="num">{c.pass_mark}</td>
                <td>
                  <ToConfirm v={c.verification} />
                </td>
                <td className="num">{c.sittings}</td>
                <td className="num">{c.trained}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
      <section className="card" aria-label="Sittings">
        <h2>Sittings</h2>
        <ErrorNote error={ss.error} />
        <table className="table">
          <thead>
            <tr>
              <th>Course</th>
              <th>Sitting</th>
              <th>Where</th>
              <th>Dates</th>
              <th className="num">Students</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {(ss.data ?? []).map((x) => (
              <tr key={x.id}>
                <td>{x.course_code}</td>
                <td>
                  <Link to={`/army/courses/sittings/${x.id}`}>{x.name}</Link>
                </td>
                <td className="small">{x.institution_name}</td>
                <td className="small">
                  {date(x.starts_on)} to {date(x.ends_on)}
                </td>
                <td className="num">
                  {x.enrolled} of {x.capacity}
                </td>
                <td>
                  <Status value={x.status} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}

export function ArmySittingPage() {
  const { id } = useParams();
  const s = useSession();
  const x = useLoad(() => api<Sitting>(`/v1/defence/naec/sittings/${id}`), [id]);
  const [number, setNumber] = useState("");
  const [scores, setScores] = useState<Record<string, string>>({});
  const enrol = useAction(async () => {
    const p = await member(number);
    return api<Sitting>(`/v1/defence/naec/sittings/${id}/enrol`, { method: "POST", json: { person_id: p.id } });
  }, () => {
    setNumber("");
    x.reload();
  });
  const result = useAction(
    (eid: string) =>
      api<Sitting>(`/v1/defence/naec/enrolments/${eid}/result`, { method: "POST", json: { score: Number(scores[eid]) } }),
    x.reload,
  );
  const close = useAction(() => api<Sitting>(`/v1/defence/naec/sittings/${id}/close`, { method: "POST" }), x.reload);
  if (x.loading && !x.data) return <Loading />;
  if (x.error && !x.data) return <ErrorNote error={x.error} />;
  const d = x.data!;
  const manage = s.can("naec_course:manage") && d.status === "open";
  return (
    <div className="page">
      <PageHead eyebrow={`${d.course_code} · ${d.institution_name}`} title={`${d.course_title}, ${d.name}`}>
        <Link to="/army/courses">All courses</Link>
      </PageHead>
      <section className="card" aria-label="Students">
        <h2>
          Students <Status value={d.status} />
        </h2>
        <table className="table">
          <thead>
            <tr>
              <th>Member</th>
              <th>Unit</th>
              <th>Result</th>
              <th className="num">Score</th>
            </tr>
          </thead>
          <tbody>
            {d.students.map((e) => (
              <tr key={e.id}>
                <td>
                  {e.person.rank_name} {e.person.name} <DemoBadge demo={e.person.demo} />
                  <div className="small muted">{e.person.army_number}</div>
                </td>
                <td className="small">{e.person.unit}</td>
                <td>
                  <Status value={e.result} />
                </td>
                <td className="num">
                  {manage && e.result === "enrolled" ? (
                    <span>
                      <input
                        aria-label={`Score for ${e.person.name}`}
                        size={4}
                        inputMode="numeric"
                        value={scores[e.id] ?? ""}
                        onChange={(ev) => setScores({ ...scores, [e.id]: ev.target.value })}
                      />{" "}
                      <Button kind="secondary" busy={result.busy} disabled={!scores[e.id]} onClick={() => void result.run(e.id)}>
                        Record
                      </Button>
                    </span>
                  ) : (
                    (e.score ?? "—")
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <ErrorNote error={result.error} />
        {manage && (
          <div className="filters">
            <Field label="Army number">{(fid) => <input id={fid} value={number} onChange={(e) => setNumber(e.target.value)} />}</Field>
            <Button kind="secondary" busy={enrol.busy} disabled={number.trim().length < 3} onClick={() => void enrol.run()}>
              Put on the course
            </Button>
            <Button busy={close.busy} onClick={() => void close.run()}>
              Close the sitting
            </Button>
          </div>
        )}
        <ErrorNote error={enrol.error ?? close.error} />
      </section>
      <Trail events={d.trail} />
    </div>
  );
}

// --------------------------------------------------------------------------- NACOE

interface Programme {
  id: string;
  institution_id: string;
  code: string;
  name: string;
  award: string;
  level: string;
  entry_year: string;
  years: number;
  affiliate: string | null;
  verification: string;
  students: number;
  intakes: { id: string; session_id: string; session_name: string; quota: number; admitted: number; status: string }[];
}

interface Student {
  id: string;
  learner_id: string;
  learner_number: string;
  name: string;
  matric_number: string;
  programme_code: string;
  programme_name: string;
  session_name: string;
  year_name: string;
  status: string;
  service: Person | null;
  demo: boolean;
}

export function NacoePage() {
  const s = useSession();
  const overview = useLoad(
    () => (s.can("monitoring:view") ? api<{ schools: { institution_id: string; school_type: string }[] }>("/v1/defence/overview") : Promise.resolve(null)),
    [],
  );
  const college =
    overview.data?.schools.find((x) => x.school_type === "NACOE")?.institution_id ??
    (s.institution?.level_codes.includes("nce") ? s.institution.id : undefined);
  const ps = useLoad(
    () => (college ? api<Programme[]>(`/v1/defence/nacoe/${college}/programmes`) : Promise.resolve([] as Programme[])),
    [college],
  );
  const st = useLoad(
    () => (college ? api<Student[]>("/v1/defence/nacoe/students") : Promise.resolve([] as Student[])),
    [college],
  );
  const [intake, setIntake] = useState("");
  const [given, setGiven] = useState("");
  const [family, setFamily] = useState("");
  const [born, setBorn] = useState("");
  const [sex, setSex] = useState("F");
  const [kin, setKin] = useState("");
  const [phone, setPhone] = useState("");
  const admit = useAction(
    () =>
      api<Student>(`/v1/defence/nacoe/intakes/${intake}/students`, {
        method: "POST",
        json: {
          given_name: given,
          family_name: family,
          date_of_birth: born,
          sex,
          guardian_name: kin,
          guardian_phone: phone,
          guardian_relationship: "other",
        },
      }),
    () => {
      setGiven("");
      setFamily("");
      st.reload();
      ps.reload();
    },
  );
  if ((ps.loading && !ps.data) || (overview.loading && !overview.data)) return <Loading what="Loading the College's programmes" />;
  const open = (ps.data ?? []).flatMap((p) => p.intakes.filter((i) => i.status === "open").map((i) => ({ p, i })));
  return (
    <div className="page">
      <PageHead eyebrow="Nigerian Army College of Education" title="Programmes and students" />
      {!college && <p className="muted">Choose the College as your institution to see its programmes.</p>}
      <ErrorNote error={ps.error} />
      <section className="card" aria-label="Programmes">
        <h2>Programmes</h2>
        <table className="table">
          <thead>
            <tr>
              <th>Code</th>
              <th>Programme</th>
              <th>Award</th>
              <th>Entry</th>
              <th>In affiliation with</th>
              <th>Record</th>
              <th>Intakes</th>
              <th className="num">Students</th>
            </tr>
          </thead>
          <tbody>
            {(ps.data ?? []).map((p) => (
              <tr key={p.id}>
                <td>{p.code}</td>
                <td>{p.name}</td>
                <td className="small">{p.award}</td>
                <td className="small">{p.entry_year}</td>
                <td className="small">{p.affiliate ?? "—"}</td>
                <td>
                  <ToConfirm v={p.verification} />
                </td>
                <td className="small">
                  {p.intakes.map((i) => `${i.session_name}: ${i.admitted} of ${i.quota}`).join("; ") || "—"}
                </td>
                <td className="num">{p.students}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
      <section className="card" aria-label="Students">
        <h2>Students</h2>
        <ErrorNote error={st.error} />
        <table className="table">
          <thead>
            <tr>
              <th>Matric number</th>
              <th>Student</th>
              <th>Programme</th>
              <th>Year</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {(st.data ?? []).map((x) => (
              <tr key={x.id}>
                <td>{x.matric_number}</td>
                <td>
                  {x.name} <DemoBadge demo={x.demo} />
                  {x.service && (
                    <div className="small muted">
                      {x.service.rank_name}, {x.service.army_number}
                    </div>
                  )}
                </td>
                <td className="small">{x.programme_name}</td>
                <td className="small">{x.year_name}</td>
                <td>
                  <Status value={x.status} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
      {open.length > 0 && s.can("learner:register") && (
        <section className="card" aria-label="Admit a student">
          <h2>Admit a student</h2>
          <div className="filters">
            <Field label="Intake">
              {(id) => (
                <select id={id} value={intake} onChange={(e) => setIntake(e.target.value)}>
                  <option value="">Choose</option>
                  {open.map(({ p, i }) => (
                    <option key={i.id} value={i.id}>
                      {p.code} {i.session_name} ({i.quota - i.admitted} places left)
                    </option>
                  ))}
                </select>
              )}
            </Field>
            <Field label="Given name">{(id) => <input id={id} value={given} onChange={(e) => setGiven(e.target.value)} />}</Field>
            <Field label="Family name">{(id) => <input id={id} value={family} onChange={(e) => setFamily(e.target.value)} />}</Field>
            <Field label="Date of birth">{(id) => <input id={id} type="date" value={born} onChange={(e) => setBorn(e.target.value)} />}</Field>
            <Field label="Sex">
              {(id) => (
                <select id={id} value={sex} onChange={(e) => setSex(e.target.value)}>
                  <option value="F">Female</option>
                  <option value="M">Male</option>
                </select>
              )}
            </Field>
            <Field label="Next of kin">{(id) => <input id={id} value={kin} onChange={(e) => setKin(e.target.value)} />}</Field>
            <Field label="Next of kin's phone">{(id) => <input id={id} value={phone} onChange={(e) => setPhone(e.target.value)} />}</Field>
            <Button busy={admit.busy} disabled={!intake || !given || !family || !born || kin.length < 3 || phone.length < 7} onClick={() => void admit.run()}>
              Admit
            </Button>
          </div>
          <ErrorNote error={admit.error} />
        </section>
      )}
    </div>
  );
}
