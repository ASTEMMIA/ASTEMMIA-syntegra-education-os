/**
 * Certificate 360 (CEDA §9.3, ADR-047). The State's certificate authority keeps qualifications
 * and approves award lists; a school checks eligibility, resolves exceptions with a reason and
 * submits its list; families download the signed certificate; anyone can check one on /verify.
 */
import { useState } from "react";
import { Link, useParams } from "react-router";
import { api, download, saveBlob, toError } from "../api";
import { useAcademicSession } from "../academic";
import { useLoad, useSession } from "../session";
import { Button, Dl, Empty, ErrorNote, Field, Loading, PageHead, Status, useAction } from "../components/ui";
import { date, dateTime } from "../format";

export interface Rules {
  min_average?: number;
  pass_mark?: number;
  min_subjects?: number;
  required_subjects?: string[];
  min_attendance?: number;
  all_terms?: boolean;
  no_conduct_hold?: boolean;
}
interface Qualification {
  id: string;
  code: string;
  name: string;
  kind: "certificate" | "micro_credential";
  year_code: string | null;
  year_name: string | null;
  description: string;
  rules: Rules;
  status: string;
  can_manage: boolean;
}
interface CheckLine {
  rule: string;
  label: string;
  ok: boolean;
  found: string;
}
interface Candidate {
  learner_id: string;
  name: string;
  learner_number: string;
  eligible: boolean | null;
  checks: CheckLine[];
  decision: "award" | "withhold";
  reason: string | null;
  exception: boolean;
  certificate_id: string | null;
  certificate_no: string | null;
}
interface Round {
  id: string;
  qualification: string;
  kind: string;
  school: string;
  session: string;
  status: string;
  checked_at: string | null;
  submitted_by: string | null;
  submitted_at: string | null;
  decided_by: string | null;
  decided_at: string | null;
  returned_reason: string | null;
  awarded: number;
  withheld: number;
  exceptions: number;
  candidates: Candidate[];
  can_prepare: boolean;
  can_decide: boolean;
}
interface Request {
  id: string;
  certificate_id: string;
  certificate_no: string;
  holder: string;
  award: string;
  kind: "reissue" | "revoke";
  reason: string;
  evidence: string;
  status: string;
  requested_by: string | null;
  requested_at: string;
  decided_by: string | null;
  decision_note: string | null;
  new_certificate_no: string | null;
  can_decide: boolean;
}
interface Certificate {
  id: string;
  certificate_no: string;
  learner_id: string;
  holder: string;
  award: string;
  kind: string;
  school: string;
  session: string;
  issued_on: string;
  status: string;
  content_hash: string;
  verify_url: string;
  superseded_by_no: string | null;
  supersedes_no: string | null;
  events: { kind: string; at: string; by: string | null; reason: string | null }[];
  requests: Request[];
  verifications: number;
  last_verified_at: string | null;
  can_request: boolean;
}
export interface Verified {
  outcome: "valid" | "revoked" | "superseded" | "not_found" | "invalid";
  certificate_no: string;
  initials: string | null;
  award: string | null;
  issued_on: string | null;
  issuer: string | null;
  replaces?: string | null; // a reissue (ADR-058)
  qr_signed?: boolean | null; // the QR code's signature was checked
}
type Items<T> = { items: T[] };

/** The award rules in a sentence each, as the school and the authority read them. */
export function rulesText(r: Rules): string[] {
  if (r.min_average === undefined) return ["Awarded on nomination by the school"];
  const out = [
    `Average of at least ${r.min_average}% across the session`,
    `At least ${r.min_subjects} subjects passed at ${r.pass_mark}% or more`,
  ];
  if (r.required_subjects?.length) out.push(`Must pass ${r.required_subjects.join(", ")}`);
  out.push(`Attendance of at least ${r.min_attendance}%`);
  if (r.all_terms) out.push("A published report card for every term");
  if (r.no_conduct_hold) out.push("No suspension or exclusion still to be served");
  return out;
}

/** What a verifier is told, in plain words. */
export function outcomeText(
  v: Pick<Verified, "outcome" | "award" | "initials" | "issued_on" | "issuer"> & Partial<Pick<Verified, "replaces" | "qr_signed">>,
): { tone: string; text: string } {
  const what = v.award ? `${v.award}, awarded to ${v.initials} on ${date(v.issued_on)} by ${v.issuer}` : "";
  const reissue = v.replaces ? ` Reissued: it replaces certificate ${v.replaces}, which is no longer valid.` : "";
  const signed = v.qr_signed ? " The QR code carries the authority's signature." : "";
  switch (v.outcome) {
    case "valid":
      return { tone: "good", text: `Valid. ${what}.${reissue}${signed}` };
    case "revoked":
      return { tone: "bad", text: `Revoked: this certificate is no longer valid. ${what}.` };
    case "superseded":
      return { tone: "warn", text: `Replaced by a newer certificate; ask the holder for it. ${what}.` };
    case "invalid":
      return { tone: "bad", text: "Not genuine: the credential has been changed or was not issued by the authority." };
    default:
      return { tone: "bad", text: "No certificate has that number and code. Check both against the certificate." };
  }
}

const KIND = { certificate: "Certificate", micro_credential: "Micro-credential" } as const;

// --------------------------------------------------------------------------- the hub

export function CertificatesPage() {
  const s = useSession();
  const authority = s.can("certificate:issue");
  const quals = useLoad(() => api<Items<Qualification>>("/v1/certificates/qualifications"), []);
  const lists = useLoad(() => api<Items<Round>>("/v1/certificates/lists", { query: { institution_id: s.institution?.id } }), [s.institution?.id]);
  return (
    <>
      <PageHead eyebrow="Certificate 360" title="Certificates">
        {s.can("certificate:revoke") && (
          <Link className="btn btn-secondary" to="/certificates/requests">
            Reissue and revocation requests
          </Link>
        )}
        {s.can("certificate:revoke") && (
          <Link className="btn btn-secondary" to="/certificates/reissues">
            Past students' reissue applications
          </Link>
        )}
        {s.institution && s.can("certificate:prepare") && (
          <Link className="btn btn-secondary" to={`/certificates/school/${s.institution.id}`}>
            Certificates held
          </Link>
        )}
      </PageHead>
      <div className="panels">
        <section className="panel" aria-label="Award lists">
          <h2>Award lists</h2>
          {lists.loading && <Loading />}
          <ErrorNote error={lists.error} />
          {lists.data && !lists.data.items.length && <Empty title="No award lists yet" />}
          {!!lists.data?.items.length && (
            <table className="table">
              <thead>
                <tr>
                  <th>Award</th>
                  <th>School</th>
                  <th>Session</th>
                  <th>Award / withhold</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {lists.data.items.map((r) => (
                  <tr key={r.id}>
                    <td>
                      <Link to={`/certificates/lists/${r.id}`}>{r.qualification}</Link>
                    </td>
                    <td>{r.school}</td>
                    <td>{r.session}</td>
                    <td>
                      {r.awarded} / {r.withheld}
                      {r.exceptions > 0 && <span className="muted"> · {r.exceptions} by exception</span>}
                    </td>
                    <td>
                      <Status value={r.status} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {s.institution && s.can("certificate:prepare") && quals.data && <OpenList quals={quals.data.items} done={lists.reload} />}
        </section>
        <section className="panel" aria-label="Qualifications">
          <h2>Qualifications</h2>
          {quals.loading && <Loading />}
          <ErrorNote error={quals.error} />
          {quals.data?.items.map((q) => (
            <article key={q.id} className="panel-soft stack">
              <div>
                <strong>{q.name}</strong> <span className="muted mono">{q.code}</span> <Status value={q.status} />
                <div className="muted">
                  {KIND[q.kind]}
                  {q.year_name ? ` · end of ${q.year_name}` : ""}
                </div>
              </div>
              <p>{q.description}</p>
              <ul>
                {rulesText(q.rules).map((t) => (
                  <li key={t}>{t}</li>
                ))}
              </ul>
            </article>
          ))}
          {authority && <NewQualification done={quals.reload} />}
        </section>
      </div>
    </>
  );
}

function OpenList({ quals, done }: { quals: Qualification[]; done: () => void }) {
  const s = useSession();
  const sess = useAcademicSession();
  const active = quals.filter((q) => q.status === "active");
  const [qid, setQid] = useState("");
  const open = useAction(
    () =>
      api<Round>("/v1/certificates/lists", {
        json: { qualification_id: qid || active[0]?.id, institution_id: s.institution!.id, session_id: sess.session?.id },
      }),
    done,
  );
  if (!active.length) return null;
  return (
    <form
      className="row wrap"
      aria-label="Open an award list"
      onSubmit={(e) => {
        e.preventDefault();
        void open.run();
      }}
    >
      <Field label="Award">
        {(id) => (
          <select id={id} value={qid || active[0]!.id} onChange={(e) => setQid(e.target.value)}>
            {active.map((q) => (
              <option key={q.id} value={q.id}>
                {q.name}
              </option>
            ))}
          </select>
        )}
      </Field>
      <Field label="Session">
        {(id) => (
          <select id={id} value={sess.session?.id ?? ""} onChange={(e) => sess.choose(e.target.value)}>
            {sess.sessions.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        )}
      </Field>
      <Button busy={open.busy}>Open and check eligibility</Button>
      <ErrorNote error={open.error} />
    </form>
  );
}

function NewQualification({ done }: { done: () => void }) {
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [kind, setKind] = useState<"certificate" | "micro_credential">("certificate");
  const [year, setYear] = useState("P6");
  const [description, setDescription] = useState("");
  const add = useAction(
    () =>
      api("/v1/certificates/qualifications", {
        json: { code, name, kind, year_code: kind === "certificate" ? year : null, description },
      }),
    () => {
      setCode("");
      setName("");
      setDescription("");
      done();
    },
  );
  return (
    <form
      className="stack"
      aria-label="Add a qualification"
      onSubmit={(e) => {
        e.preventDefault();
        void add.run();
      }}
    >
      <h3>Add a qualification</h3>
      <div className="grid-2">
        <Field label="Code">{(id) => <input id={id} value={code} onChange={(e) => setCode(e.target.value)} />}</Field>
        <Field label="Name">{(id) => <input id={id} value={name} onChange={(e) => setName(e.target.value)} />}</Field>
        <Field label="Kind">
          {(id) => (
            <select id={id} value={kind} onChange={(e) => setKind(e.target.value as typeof kind)}>
              <option value="certificate">Certificate (eligibility rules)</option>
              <option value="micro_credential">Micro-credential (nomination)</option>
            </select>
          )}
        </Field>
        {kind === "certificate" && (
          <Field label="Closes">
            {(id) => (
              <select id={id} value={year} onChange={(e) => setYear(e.target.value)}>
                <option value="P6">Primary 6</option>
                <option value="JSS3">JSS 3</option>
                <option value="SSS3">SSS 3</option>
              </select>
            )}
          </Field>
        )}
      </div>
      <Field label="Description" hint="The State's default rules apply; change them once it is added.">
        {(id) => <textarea id={id} rows={2} value={description} onChange={(e) => setDescription(e.target.value)} />}
      </Field>
      <Button busy={add.busy}>Add</Button>
      <ErrorNote error={add.error} />
    </form>
  );
}

// --------------------------------------------------------------------------- one award list

export function AwardListPage() {
  const { id } = useParams();
  const r = useLoad(() => api<Round>(`/v1/certificates/lists/${id}`), [id]);
  const [reason, setReason] = useState("");
  const act = useAction((path: string, json?: unknown) => api<Round>(`/v1/certificates/lists/${id}/${path}`, { json: json ?? {} }), r.reload);
  if (r.loading && !r.data) return <Loading />;
  if (!r.data) return <ErrorNote error={r.error} />;
  const v = r.data;
  return (
    <>
      <PageHead eyebrow={`${v.school} · ${v.session}`} title={v.qualification}>
        <Status value={v.status} />
      </PageHead>
      <Dl
        rows={[
          ["To be awarded", `${v.awarded}${v.exceptions ? `, ${v.exceptions} against the eligibility check` : ""}`],
          ["Withheld", String(v.withheld)],
          ["Checked", v.checked_at ? dateTime(v.checked_at) : "On nomination"],
          ["Submitted", v.submitted_at ? `${dateTime(v.submitted_at)} by ${v.submitted_by}` : "Not yet"],
          ["Decided", v.decided_at ? `${dateTime(v.decided_at)} by ${v.decided_by}` : "Not yet"],
        ]}
      />
      {v.returned_reason && (
        <p className="note-warn">
          <strong>Returned:</strong> {v.returned_reason}
        </p>
      )}
      <ErrorNote error={act.error} />
      {v.can_prepare && (
        <div className="row wrap">
          {v.kind === "certificate" && (
            <Button kind="secondary" busy={act.busy} onClick={() => void act.run("check")}>
              Check eligibility again
            </Button>
          )}
          <Button busy={act.busy} onClick={() => void act.run("submit")}>
            Submit to the certificate authority
          </Button>
        </div>
      )}
      {v.can_decide && (
        <form
          className="panel"
          aria-label="Decide the list"
          onSubmit={(e) => {
            e.preventDefault();
            void act.run("return", { reason });
          }}
        >
          <p>Approving signs and issues a certificate to everyone marked to be awarded, and tells their families.</p>
          <Field label="Reason, if you return it">{(fid) => <input id={fid} value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
          <div className="row">
            <Button type="button" busy={act.busy} onClick={() => void act.run("approve")}>
              Approve and issue
            </Button>
            <Button kind="secondary" busy={act.busy}>
              Return to the school
            </Button>
          </div>
        </form>
      )}
      {v.kind === "micro_credential" && v.can_prepare && <Nominate id={v.id} done={r.reload} />}
      {!v.candidates.length && <Empty title="No one on the list" />}
      <div className="stack">
        {v.candidates.map((c) => (
          <CandidateRow key={c.learner_id} round={v} c={c} done={r.reload} />
        ))}
      </div>
    </>
  );
}

function CandidateRow({ round, c, done }: { round: Round; c: Candidate; done: () => void }) {
  const [reason, setReason] = useState(c.reason ?? "");
  const decide = useAction(
    (decision: string) => api(`/v1/certificates/lists/${round.id}/candidates/${c.learner_id}`, { method: "PUT", json: { decision, reason: reason.trim() || null } }),
    done,
  );
  const flip = c.decision === "award" ? "withhold" : "award";
  return (
    <article className={`panel${c.exception ? " focus" : ""}`} aria-label={c.name}>
      <div className="row wrap" style={{ justifyContent: "space-between" }}>
        <div>
          <strong>{c.name}</strong> <span className="muted mono">{c.learner_number}</span>
          <div>
            {c.eligible === null ? "Nominated" : c.eligible ? "Meets the rules" : "Does not meet the rules"} · <strong>{c.decision === "award" ? "To be awarded" : "Withheld"}</strong>
            {c.exception && <span> · by exception</span>}
          </div>
        </div>
        {c.certificate_id && (
          <Link to={`/certificates/${c.certificate_id}`} className="mono">
            {c.certificate_no}
          </Link>
        )}
      </div>
      {!!c.checks.length && (
        <ul className="checks">
          {c.checks.map((k) => (
            <li key={k.rule}>
              <span aria-label={k.ok ? "met" : "not met"}>{k.ok ? "✓" : "✗"}</span> {k.label}: <span className="muted">{k.found}</span>
            </li>
          ))}
        </ul>
      )}
      {c.reason && !round.can_prepare && <p>Reason: {c.reason}</p>}
      {round.can_prepare && (
        <form
          className="row wrap"
          aria-label={`Decide for ${c.name}`}
          onSubmit={(e) => {
            e.preventDefault();
            void decide.run(flip);
          }}
        >
          <Field label="Reason" hint={c.eligible === null || (flip === "award") !== c.eligible ? "Needed: this goes against the check." : undefined}>
            {(id) => <input id={id} value={reason} onChange={(e) => setReason(e.target.value)} />}
          </Field>
          <Button kind="secondary" busy={decide.busy}>
            {flip === "award" ? "Award" : "Withhold"}
          </Button>
          <ErrorNote error={decide.error} />
        </form>
      )}
    </article>
  );
}

function Nominate({ id, done }: { id: string; done: () => void }) {
  const [number, setNumber] = useState("");
  const [reason, setReason] = useState("");
  const add = useAction(async () => {
    const hits = await api<Items<{ learner_id: string; learner_number: string }>>("/v1/learners", { query: { q: number.trim() } });
    const hit = hits.items.find((h) => h.learner_number === number.trim()) ?? hits.items[0];
    if (!hit) throw new Error("No learner at this school has that number.");
    return api(`/v1/certificates/lists/${id}/nominate`, { json: { learner_id: hit.learner_id, reason } });
  }, done);
  return (
    <form
      className="panel row wrap"
      aria-label="Nominate a learner"
      onSubmit={(e) => {
        e.preventDefault();
        void add.run();
      }}
    >
      <Field label="Learner number">{(fid) => <input id={fid} value={number} onChange={(e) => setNumber(e.target.value)} />}</Field>
      <Field label="What they did">{(fid) => <input id={fid} value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
      <Button busy={add.busy}>Nominate</Button>
      <ErrorNote error={add.error} />
    </form>
  );
}

// --------------------------------------------------------------------------- certificates

async function save(id: string, what: "pdf" | "credential") {
  const f = await download(`/v1/certificates/${id}/${what}`);
  saveBlob(f.blob, f.name);
}

function Downloads({ id }: { id: string }) {
  const dl = useAction(save);
  return (
    <div className="row wrap">
      <Button kind="secondary" busy={dl.busy} onClick={() => void dl.run(id, "pdf")}>
        Download certificate (PDF)
      </Button>
      <Button kind="quiet" busy={dl.busy} onClick={() => void dl.run(id, "credential")}>
        Digital credential
      </Button>
      <ErrorNote error={dl.error} />
    </div>
  );
}

export function CertificatePage() {
  const { id } = useParams();
  const c = useLoad(() => api<Certificate>(`/v1/certificates/${id}`), [id]);
  if (c.loading && !c.data) return <Loading />;
  if (!c.data) return <ErrorNote error={c.error} />;
  const v = c.data;
  return (
    <>
      <PageHead eyebrow={v.certificate_no} title={v.award}>
        <Status value={v.status} />
      </PageHead>
      <Dl
        rows={[
          ["Holder", v.holder],
          ["School", v.school],
          ["Session", v.session],
          ["Issued", date(v.issued_on)],
          ["Kind", KIND[v.kind as keyof typeof KIND] ?? v.kind],
          ...(v.supersedes_no ? [["Replaces", v.supersedes_no] as [string, string]] : []),
          ...(v.superseded_by_no ? [["Replaced by", v.superseded_by_no] as [string, string]] : []),
          ["Check it at", <a href={v.verify_url}>{v.verify_url}</a>],
          ["Content SHA-256", <span className="mono">{v.content_hash}</span>],
        ]}
      />
      <Downloads id={v.id} />
      {!!v.events.length && (
        <section className="panel" aria-label="History">
          <h2>History</h2>
          <ul>
            {v.events.map((e, i) => (
              <li key={i}>
                {dateTime(e.at)} · {e.kind}
                {e.by ? ` by ${e.by}` : ""}
                {e.reason ? `: ${e.reason}` : ""}
              </li>
            ))}
          </ul>
          <p className="muted">
            Checked {v.verifications} {v.verifications === 1 ? "time" : "times"}
            {v.last_verified_at ? `, last on ${dateTime(v.last_verified_at)}` : ""}.
          </p>
        </section>
      )}
      {v.requests.map((r) => (
        <p key={r.id} className="note-info">
          {r.kind === "revoke" ? "Revocation" : "Reissue"} asked by {r.requested_by}: {r.reason} · <Status value={r.status} />
          {r.decision_note ? ` · ${r.decision_note}` : ""}
        </p>
      ))}
      {v.can_request && <AskChange id={v.id} done={c.reload} />}
    </>
  );
}

function AskChange({ id, done }: { id: string; done: () => void }) {
  const [kind, setKind] = useState<"reissue" | "revoke">("reissue");
  const [reason, setReason] = useState("");
  const [evidence, setEvidence] = useState("");
  const ask = useAction(() => api(`/v1/certificates/${id}/requests`, { json: { kind, reason, evidence } }), done);
  return (
    <form
      className="panel stack"
      aria-label="Ask for a reissue or revocation"
      onSubmit={(e) => {
        e.preventDefault();
        void ask.run();
      }}
    >
      <h2>Ask for a reissue or a revocation</h2>
      <p className="muted">The certificate authority decides; never the person who asks.</p>
      <Field label="Request">
        {(fid) => (
          <select id={fid} value={kind} onChange={(e) => setKind(e.target.value as typeof kind)}>
            <option value="reissue">Reissue (a correction, or a lost certificate)</option>
            <option value="revoke">Revoke (awarded in error)</option>
          </select>
        )}
      </Field>
      <Field label="Reason">{(fid) => <input id={fid} value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
      <Field label="Evidence">{(fid) => <textarea id={fid} rows={3} value={evidence} onChange={(e) => setEvidence(e.target.value)} />}</Field>
      <Button busy={ask.busy}>Send to the authority</Button>
      <ErrorNote error={ask.error} />
    </form>
  );
}

export function RequestsPage() {
  const list = useLoad(() => api<Items<Request>>("/v1/certificates/requests"), []);
  return (
    <>
      <PageHead eyebrow="Certificate 360" title="Reissue and revocation requests" />
      {list.loading && <Loading />}
      <ErrorNote error={list.error} />
      {list.data && !list.data.items.length && <Empty title="Nothing waiting" />}
      <div className="stack">
        {list.data?.items.map((r) => (
          <RequestCard key={r.id} r={r} done={list.reload} />
        ))}
      </div>
    </>
  );
}

function RequestCard({ r, done }: { r: Request; done: () => void }) {
  const [note, setNote] = useState("");
  const decide = useAction((approve: boolean) => api(`/v1/certificates/requests/${r.id}/decide`, { json: { approve, note } }), done);
  return (
    <article className="panel" aria-label={`${r.kind} ${r.certificate_no}`}>
      <div>
        <strong>{r.kind === "revoke" ? "Revoke" : "Reissue"}</strong> <Link to={`/certificates/${r.certificate_id}`}>{r.certificate_no}</Link> · {r.holder} · {r.award}
      </div>
      <Dl
        rows={[
          ["Asked by", `${r.requested_by} on ${dateTime(r.requested_at)}`],
          ["Reason", r.reason],
          ["Evidence", r.evidence],
        ]}
      />
      {r.can_decide ? (
        <form
          className="row wrap"
          onSubmit={(e) => {
            e.preventDefault();
            void decide.run(true);
          }}
        >
          <Field label="Note">{(id) => <input id={id} value={note} onChange={(e) => setNote(e.target.value)} />}</Field>
          <Button busy={decide.busy}>Approve</Button>
          <Button type="button" kind="secondary" busy={decide.busy} onClick={() => void decide.run(false)}>
            Reject
          </Button>
          <ErrorNote error={decide.error} />
        </form>
      ) : (
        <p className="muted">You asked for this, so another officer decides it.</p>
      )}
    </article>
  );
}

function CertificateList({ items, empty }: { items: Certificate[]; empty: string }) {
  if (!items.length) return <Empty title={empty} />;
  return (
    <div className="stack">
      {items.map((c) => (
        <article key={c.id} className="panel" aria-label={c.award}>
          <div>
            <Link to={`/certificates/${c.id}`}>
              <strong>{c.award}</strong>
            </Link>{" "}
            <Status value={c.status} />
            <div className="muted">
              {c.holder} · {c.school} · {c.session} · issued {date(c.issued_on)} · <span className="mono">{c.certificate_no}</span>
            </div>
          </div>
          {c.status === "valid" && <Downloads id={c.id} />}
        </article>
      ))}
    </div>
  );
}

export function MyCertificatesPage() {
  const list = useLoad(() => api<Items<Certificate>>("/v1/certificates/mine"), []);
  return (
    <>
      <PageHead eyebrow="Certificate 360" title="Certificates" />
      <p className="muted">Each certificate can be checked by anyone with its number and code, or its QR code. They learn only the award, the date and the holder's initials.</p>
      {list.loading && <Loading />}
      <ErrorNote error={list.error} />
      {list.data && <CertificateList items={list.data.items} empty="No certificates yet" />}
    </>
  );
}

export function SchoolCertificatesPage() {
  const { id } = useParams();
  const list = useLoad(() => api<Items<Certificate>>(`/v1/certificates/school/${id}`), [id]);
  return (
    <>
      <PageHead eyebrow="Certificate 360" title="Certificates held by the school's learners" />
      {list.loading && <Loading />}
      <ErrorNote error={list.error} />
      {list.data && <CertificateList items={list.data.items} empty="No certificates issued yet" />}
    </>
  );
}

// --------------------------------------------------------------------------- public verification

async function check(path: string, body: unknown): Promise<Verified> {
  const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json", Accept: "application/json" }, body: JSON.stringify(body) });
  if (!r.ok) throw await toError(r);
  return (await r.json()) as Verified;
}

/** Anyone can check a certificate: no account, nothing about the holder beyond initials. */
export function VerifyPage() {
  const q = new URLSearchParams(window.location.search);
  const [number, setNumber] = useState(q.get("n") ?? "");
  const [code, setCode] = useState(q.get("c") ?? "");
  const signature = q.get("s"); // the authority's signature, from a scanned QR code (ADR-058)
  const [result, setResult] = useState<Verified | null>(null);
  const run = useAction((path: string, body: unknown) => check(path, body), setResult);
  const shown = result ? outcomeText(result) : null;
  return (
    <div className="cbt">
      <header className="cbt-bar">
        <strong>Check a certificate</strong>
      </header>
      <main className="cbt-main" id="main">
        <form
          className="cbt-card stack"
          aria-label="Check a certificate"
          onSubmit={(e) => {
            e.preventDefault();
            void run.run("/v1/verify", { number: number.trim(), code: code.trim(), ...(signature ? { signature } : {}) });
          }}
        >
          <p>Type the certificate number and the code printed beside it, or scan the QR code.</p>
          {signature && <p className="small muted">From a QR code: its signature will be checked too.</p>}
          <p className="small">
            Lost your own certificate? <a href="/app/certificates/reissue">Apply to have it reissued</a>.
          </p>
          <label className="cbt-field">
            Certificate number
            <input value={number} onChange={(e) => setNumber(e.target.value)} autoComplete="off" />
          </label>
          <label className="cbt-field">
            Code
            <input value={code} onChange={(e) => setCode(e.target.value)} autoComplete="off" />
          </label>
          <button className="cbt-btn" disabled={run.busy || !number || !code}>
            Check
          </button>
          <ErrorNote error={run.error} />
        </form>
        {shown && result && (
          <section className={`cbt-card note-${shown.tone === "good" ? "info" : shown.tone === "warn" ? "warn" : "error"}`} role="status" aria-label="Result">
            <p className="cbt-big">{shown.text}</p>
            <p className="muted mono">{result.certificate_no}</p>
          </section>
        )}
        <section className="cbt-card stack" aria-label="Check a digital credential">
          <p>Or choose the digital credential file (a .json the holder gave you). Its signature is checked against the authority's key.</p>
          <input
            type="file"
            accept=".json,application/json"
            aria-label="Digital credential file"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) void f.text().then((t) => run.run("/v1/verify/credential", JSON.parse(t)));
            }}
          />
        </section>
      </main>
    </div>
  );
}
