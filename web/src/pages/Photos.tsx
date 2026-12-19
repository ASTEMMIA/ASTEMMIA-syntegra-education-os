import { useEffect, useState } from "react";
import { api } from "../api";
import { useLoad, useSession } from "../session";
import { Button, ErrorNote, Field, Loading, PageHead, Status, useAction } from "../components/ui";
import { date } from "../format";

/* Passport photos at a school (ADR-066): how many learners and staff have a current photo,
 * which are missing, waiting for approval, due for renewal (within 60 days) or expired; and
 * adding, renewing and approving them. A photo is approved by someone other than the person who
 * uploaded it. An expired photo never blocks anyone's access; ID cards and exam uses need a
 * current one. */

type State = "current" | "due" | "overdue" | "pending" | "missing";
interface Counts { current: number; due: number; overdue: number; pending: number; missing: number }
interface Row { subject_type: "learner" | "staff"; subject_id: string; name: string; detail: string; state: State; photo_id: string | null; valid_until: string | null; pending_id: string | null }
interface Status_ { learners: Counts | null; staff: Counts | null; rows: Row[] }
interface Photo { id: string; status: string; valid_until: string; uploaded_on: string; decision_reason: string | null; renewal_due: boolean; overdue: boolean }

export const LABEL: Record<State, string> = { overdue: "Expired", missing: "No photo", due: "Renewal due", pending: "Waiting for approval", current: "Current" };

export function PhotosPage() {
  const s = useSession();
  const inst = s.institution?.id ?? "";
  const st = useLoad(() => api<Status_>(`/v1/institutions/${inst}/photo-status`), [inst]);
  const [show, setShow] = useState<State | "act">("act");
  const [who, setWho] = useState<"all" | "learner" | "staff">("all");
  if (!inst) return <p className="page">Choose a school first.</p>;
  if (st.loading && !st.data) return <Loading />;
  const rows = (st.data?.rows ?? []).filter((r) => (show === "act" ? r.state !== "current" : r.state === show) && (who === "all" || r.subject_type === who));
  return (
    <div className="page">
      <PageHead eyebrow={s.institution?.name ?? ""} title="Passport photos" />
      <ErrorNote error={st.error} />
      <div className="two">
        {st.data?.learners && <Tiles title="Learners" c={st.data.learners} />}
        {st.data?.staff && <Tiles title="Staff" c={st.data.staff} />}
      </div>
      <section className="panel stack" aria-label="People to act on">
        <div className="row wrap">
          <Field label="Show">
            {(id) => (
              <select id={id} value={show} onChange={(e) => setShow(e.target.value as State | "act")}>
                <option value="act">Needing action</option>
                {(Object.keys(LABEL) as State[]).map((k) => (
                  <option key={k} value={k}>{LABEL[k]}</option>
                ))}
              </select>
            )}
          </Field>
          {st.data?.learners && st.data?.staff && (
            <Field label="Who">
              {(id) => (
                <select id={id} value={who} onChange={(e) => setWho(e.target.value as "all" | "learner" | "staff")}>
                  <option value="all">Learners and staff</option>
                  <option value="learner">Learners</option>
                  <option value="staff">Staff</option>
                </select>
              )}
            </Field>
          )}
        </div>
        {rows.length === 0 ? (
          <p className="muted">Nobody here.</p>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr><th>Name</th><th>Class or post</th><th>Photo</th><th>Valid until</th><th>Action</th></tr>
              </thead>
              <tbody>
                {rows.slice(0, 200).map((r) => (
                  <tr key={r.subject_type + r.subject_id}>
                    <td>{r.name}<div className="small muted">{r.subject_type === "staff" ? "Staff" : "Learner"}</div></td>
                    <td>{r.detail}</td>
                    <td><Status value={r.state} label={LABEL[r.state]} /></td>
                    <td>{date(r.valid_until)}</td>
                    <td><RowActions r={r} done={st.reload} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
            {rows.length > 200 && <p className="small muted">The first 200 of {rows.length}.</p>}
          </div>
        )}
      </section>
    </div>
  );
}

export function Tiles({ title, c }: { title: string; c: Counts }) {
  const total = c.current + c.due + c.overdue + c.pending + c.missing;
  return (
    <section className="panel" aria-label={`${title} photos`}>
      <h2>{title}</h2>
      <div className="stats">
        <div className="stat"><b>{total}</b><span>on roll</span></div>
        <div className="stat"><b>{c.current}</b><span>current</span></div>
        <div className={c.due ? "stat stat-warn" : "stat"}><b>{c.due}</b><span>renewal due</span></div>
        <div className={c.overdue ? "stat stat-warn" : "stat"}><b>{c.overdue}</b><span>expired</span></div>
        <div className={c.missing ? "stat stat-warn" : "stat"}><b>{c.missing}</b><span>no photo</span></div>
        <div className="stat"><b>{c.pending}</b><span>waiting</span></div>
      </div>
    </section>
  );
}

function RowActions({ r, done }: { r: Row; done: () => void }) {
  const s = useSession();
  const may = r.subject_type === "staff" ? s.can("staff:edit") : s.can("learner:register");
  const path = r.subject_type === "staff" ? "staff" : "learners";
  const upload = useAction(async (file: File) => {
    const form = new FormData();
    form.set("file", file);
    await api(`/v1/${path}/${r.subject_id}/photo`, { form });
  }, done);
  const decide = useAction((approve: boolean, reason: string | null) => api(`/v1/photos/${r.pending_id}/decision`, { json: { approve, reason } }), done);
  if (!may) return null;
  return (
    <div className="stack small">
      {r.pending_id && (
        <div className="row wrap">
          <PhotoThumb id={r.pending_id} alt={`New photo of ${r.name}`} />
          <Button busy={decide.busy} onClick={() => void decide.run(true, null)}>Approve {r.name}'s photo</Button>
          <Button busy={decide.busy} onClick={() => { const why = window.prompt("Why is the photo not suitable? The person is told."); if (why && why.trim().length >= 3) void decide.run(false, why.trim()); }}>
            Reject
          </Button>
        </div>
      )}
      <Field label={r.state === "missing" ? `Add a photo for ${r.name}` : `New photo for ${r.name}`}>
        {(id) => <input id={id} type="file" accept="image/jpeg,image/png" onChange={(e) => { const f = e.target.files?.[0]; if (f) void upload.run(f); }} />}
      </Field>
      <ErrorNote error={upload.error ?? decide.error} />
    </div>
  );
}

/** A photo shown through its five-minute signed link (each viewing is logged). */
export function PhotoThumb({ id, alt }: { id: string; alt: string }) {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    void api<{ url: string }>(`/v1/photos/${id}/url`).then((r) => live && setUrl(r.url), () => live && setUrl(null));
    return () => {
      live = false;
    };
  }, [id]);
  return <div className="photo-guide small-photo">{url ? <img src={url} alt={alt} /> : <span>…</span>}</div>;
}

/** The photo panel on a learner's or staff member's page: the current photo, its renewal date,
 * any new one waiting for approval, and a new upload. */
export function SubjectPhoto({ kind, id, name }: { kind: "learners" | "staff"; id: string; name: string }) {
  const s = useSession();
  const may = kind === "staff" ? s.can("staff:edit") : s.can("learner:register");
  const ph = useLoad(() => api<{ current: Photo | null; pending: Photo | null }>(`/v1/${kind}/${id}/photos`), [kind, id]);
  const upload = useAction(async (file: File) => {
    const form = new FormData();
    form.set("file", file);
    await api(`/v1/${kind}/${id}/photo`, { form });
  }, ph.reload);
  const decide = useAction((approve: boolean) => api(`/v1/photos/${ph.data?.pending?.id}/decision`, { json: { approve, reason: approve ? null : "Please send a clearer, recent photo." } }), ph.reload);
  const cur = ph.data?.current;
  const pend = ph.data?.pending;
  return (
    <section className="panel stack" aria-label="Passport photograph">
      <h2>Passport photograph</h2>
      <div className="photo-pick">
        {cur ? <PhotoThumb id={cur.id} alt={`Passport photo of ${name}`} /> : <div className="photo-guide small-photo"><span>No photo</span></div>}
        <div className="stack small">
          {cur ? (
            <p>
              {cur.overdue ? <Status value="overdue" label="Photo renewal overdue" /> : cur.renewal_due ? <Status value="due" label="Renewal due" /> : <Status value="current" label="Current" />} Valid until {date(cur.valid_until)}.
            </p>
          ) : (
            <p className="note-info">No approved photo yet.</p>
          )}
          {pend && (
            <div className="row wrap">
              <PhotoThumb id={pend.id} alt={`New photo of ${name}, waiting for approval`} />
              {may && (
                <>
                  <Button busy={decide.busy} onClick={() => void decide.run(true)}>Approve the new photo</Button>
                  <Button busy={decide.busy} onClick={() => void decide.run(false)}>Ask for another</Button>
                </>
              )}
            </div>
          )}
          {may && (
            <Field label={cur ? "Renew the photo" : "Add the photo"}>
              {(fid) => <input id={fid} type="file" accept="image/jpeg,image/png" onChange={(e) => { const f = e.target.files?.[0]; if (f) void upload.run(f); }} />}
            </Field>
          )}
          <ErrorNote error={ph.error ?? upload.error ?? decide.error} />
        </div>
      </div>
    </section>
  );
}
