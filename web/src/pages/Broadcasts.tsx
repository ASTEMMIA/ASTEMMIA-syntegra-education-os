/**
 * Broadcasts (CEDA §26.1, ADR-034): the Ministry to its schools, a board to its heads, a school
 * to all its parents. One person writes, someone else approves, and it goes at once or at the time
 * set. An emergency goes by every channel, text messages included, through quiet hours.
 */
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router";
import { api } from "../api";
import { useSession } from "../session";
import { Button, Empty, ErrorNote, Field, Loading, PageHead, Status, useAction } from "../components/ui";

export interface BroadcastRef {
  id: string;
  audience: "staff" | "parents" | "everyone";
  title: string;
  text: string;
  emergency: boolean;
  institution_id: string | null;
  scheduled_at: string | null;
  status: "submitted" | "approved" | "returned" | "sent" | "cancelled";
  created_by: string;
  created_at: string;
  decided_by: string | null;
  decision_note: string | null;
  sent_at: string | null;
  recipients: number | null;
  conversation_id: string | null;
  mine: boolean;
}

export const AUDIENCE: Record<BroadcastRef["audience"], string> = {
  staff: "Staff",
  parents: "Parents and guardians",
  everyone: "Staff and parents",
};

/** A datetime-local value (the browser's own time) as an ISO time with its zone, or null. */
export function scheduleIso(local: string): string | null {
  if (!local) return null;
  const d = new Date(local);
  return Number.isNaN(d.getTime()) ? null : d.toISOString();
}

function when(s: string | null): string {
  return s ? new Date(s).toLocaleString(undefined, { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" }) : "";
}

export function BroadcastsPage() {
  const s = useSession();
  const [items, setItems] = useState<BroadcastRef[] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const load = useCallback(() => {
    api<{ items: BroadcastRef[] }>("/v1/messaging/broadcasts").then((r) => setItems(r.items), setError);
  }, []);
  useEffect(load, [load]);
  if (!s.can("message:broadcast")) return <Empty title="Not available">Broadcasts are for heads, administrators and education officers.</Empty>;
  return (
    <>
      <PageHead eyebrow="Messages" title="Broadcasts" />
      <NewBroadcast onDone={load} />
      <ErrorNote error={error} />
      {items === null && !error && <Loading />}
      {items?.length === 0 && <Empty title="No broadcasts yet">Write one above; someone else approves it before it goes.</Empty>}
      {items && items.length > 0 && (
        <ul className="stack" aria-label="Broadcasts">
          {items.map((b) => (
            <BroadcastItem key={b.id} b={b} onChange={load} />
          ))}
        </ul>
      )}
    </>
  );
}

function NewBroadcast({ onDone }: { onDone: () => void }) {
  const s = useSession();
  const [audience, setAudience] = useState<BroadcastRef["audience"]>("parents");
  const [title, setTitle] = useState("");
  const [text, setText] = useState("");
  const [at, setAt] = useState("");
  const [emergency, setEmergency] = useState(false);
  const [done, setDone] = useState(false);
  const create = useAction(
    async () =>
      api("/v1/messaging/broadcasts", {
        json: { audience, title, text, emergency, scheduled_at: scheduleIso(at), institution_id: s.institution?.id ?? null },
      }),
    () => {
      setTitle("");
      setText("");
      setAt("");
      setEmergency(false);
      setDone(true);
      onDone();
    },
  );
  return (
    <form
      className="panel stack"
      aria-labelledby="new-bc"
      onSubmit={(e) => {
        e.preventDefault();
        setDone(false);
        void create.run();
      }}
    >
      <h2 id="new-bc">Write a broadcast</h2>
      <p className="small muted">
        To everyone at {s.institution ? s.institution.name : "and beneath your office"}. It goes once someone else with broadcast rights approves it.
      </p>
      <Field label="To">
        {(id) => (
          <select id={id} value={audience} onChange={(e) => setAudience(e.target.value as BroadcastRef["audience"])}>
            {Object.entries(AUDIENCE).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        )}
      </Field>
      <Field label="Title">{(id) => <input id={id} value={title} onChange={(e) => setTitle(e.target.value)} maxLength={120} required />}</Field>
      <Field label="Message">{(id) => <textarea id={id} value={text} onChange={(e) => setText(e.target.value)} rows={4} maxLength={4000} required />}</Field>
      <Field label="Send at (optional)" hint="Leave empty to send as soon as it is approved. At most 90 days ahead.">
        {(id) => <input id={id} type="datetime-local" value={at} onChange={(e) => setAt(e.target.value)} />}
      </Field>
      <label>
        <input type="checkbox" checked={emergency} onChange={(e) => setEmergency(e.target.checked)} /> Emergency: by every channel, text messages
        included, even during quiet hours
      </label>
      <ErrorNote error={create.error} />
      <div className="row">
        <Button busy={create.busy} type="submit">
          Submit for approval
        </Button>
        {done && (
          <span className="small" role="status">
            Submitted. Someone else must approve it.
          </span>
        )}
      </div>
    </form>
  );
}

function BroadcastItem({ b, onChange }: { b: BroadcastRef; onChange: () => void }) {
  const [note, setNote] = useState("");
  const [returning, setReturning] = useState(false);
  const decide = useAction(
    async (approve: boolean) => api(`/v1/messaging/broadcasts/${b.id}/decide`, { json: { approve, note } }),
    onChange,
  );
  const cancel = useAction(async () => api(`/v1/messaging/broadcasts/${b.id}/cancel`, { method: "POST" }), onChange);
  return (
    <li className={`panel stack ${b.emergency ? "emergency" : ""}`}>
      <div className="row wrap">
        <strong>{b.title}</strong>
        <Status value={b.status} />
        {b.emergency && <span className="badge bad">Emergency</span>}
        <span className="small muted">{AUDIENCE[b.audience]}</span>
      </div>
      <p className="pre">{b.text}</p>
      <div className="small muted">
        Written by {b.created_by} · {when(b.created_at)}
        {b.scheduled_at && <> · to go {when(b.scheduled_at)}</>}
        {b.decided_by && (
          <>
            {" "}
            · {b.status === "returned" ? "returned" : "approved"} by {b.decided_by}
          </>
        )}
        {b.sent_at && (
          <>
            {" "}
            · sent {when(b.sent_at)} to {b.recipients} {b.recipients === 1 ? "person" : "people"}
          </>
        )}
      </div>
      {b.decision_note && <p className="note-warn">{b.decision_note}</p>}
      {b.conversation_id && <Link to={`/messages/${b.conversation_id}`}>Open the announcement</Link>}
      <ErrorNote error={decide.error ?? cancel.error} />
      <div className="row wrap">
        {b.status === "submitted" && !b.mine && !returning && (
          <>
            <Button busy={decide.busy} onClick={() => void decide.run(true)}>
              {b.scheduled_at ? "Approve" : "Approve and send"}
            </Button>
            <Button kind="secondary" onClick={() => setReturning(true)}>
              Return
            </Button>
          </>
        )}
        {returning && (
          <form
            className="row wrap"
            onSubmit={(e) => {
              e.preventDefault();
              void decide.run(false);
            }}
          >
            <label>
              Why is it returned?{" "}
              <input value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} required />
            </label>
            <Button busy={decide.busy} type="submit" kind="secondary">
              Return it
            </Button>
          </form>
        )}
        {b.status === "submitted" && b.mine && <span className="small muted">Waiting for someone else to approve it.</span>}
        {["submitted", "approved", "returned"].includes(b.status) && (
          <Button kind="quiet" busy={cancel.busy} onClick={() => void cancel.run()}>
            Cancel
          </Button>
        )}
      </div>
    </li>
  );
}
