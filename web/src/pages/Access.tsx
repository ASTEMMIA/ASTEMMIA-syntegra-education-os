/**
 * Staff access and privileges (ADR-057). Administrators give teaching and non-teaching staff
 * and education administrators their accounts and roles at the places they work; administrator
 * roles wait for a second administrator; suspending an account stops it at once.
 */
import { useState } from "react";
import { useSearchParams } from "react-router";
import { api } from "../api";
import { useLoad, useSession } from "../session";
import { Button, Empty, ErrorNote, Field, Loading, PageHead, useAction } from "../components/ui";
import { date, dateTime } from "../format";
import type { Items } from "../types";

interface RoleCard {
  code: string;
  name: string;
  group: string;
  group_name: string;
  clearance: number;
  approval: boolean;
  permissions: [string, string, string][];
}
interface GrantRow {
  id: string;
  role: string;
  role_name: string;
  scope_node_id: string;
  place: string;
  valid_from: string;
  valid_to: string | null;
}
interface RequestRow {
  id: string;
  user_id: string;
  person: string;
  role: string;
  role_name: string;
  scope_node_id: string;
  place: string;
  valid_to: string | null;
  reason: string;
  status: string;
  requested_by: string | null;
  requested_at: string;
  decided_by: string | null;
  decision_note: string | null;
  mine: boolean;
}
export interface StaffAccess {
  staff_id: string;
  staff_number: string;
  name: string;
  category: "teaching" | "non_teaching";
  position: string | null;
  place: string | null;
  place_scope_id: string | null;
  user_id: string | null;
  login: string | null;
  account_status: "active" | "suspended" | null;
  last_sign_in: string | null;
  grants: GrantRow[];
  pending: RequestRow[];
}
interface Assigned {
  grant_id: string | null;
  request_id: string | null;
}

type Tab = "staff" | "approvals" | "roles";

/** What happened, in words: granted now, or waiting for a second administrator. */
export function assignedNote(a: Assigned | null | undefined): string {
  if (!a) return "Account made; the invitation is on its way.";
  return a.grant_id ? "Done: the role is theirs now." : "Sent for approval: a second administrator must approve this role.";
}

export function AccessPage() {
  const s = useSession();
  const [params, setParams] = useSearchParams();
  const tab = (params.get("tab") as Tab) || "staff";
  const tabs: [Tab, string][] = [
    ["staff", "Staff"],
    ["approvals", "Approvals"],
    ["roles", "Roles and privileges"],
  ];
  if (!s.can("user:manage")) return <Empty title="Not available">Only administrators manage staff access.</Empty>;
  return (
    <div className="page">
      <PageHead eyebrow="Administration" title="Staff access" />
      <p className="muted">
        Accounts and roles for teaching and non-teaching staff and education administrators. Each role is given at a place; administrator roles need a
        second administrator; nobody changes their own access.
      </p>
      <div className="tabs" role="tablist">
        {tabs.map(([t, label]) => (
          <button key={t} role="tab" aria-selected={tab === t} onClick={() => setParams({ tab: t })}>
            {label}
          </button>
        ))}
      </div>
      {tab === "staff" && <StaffTab />}
      {tab === "approvals" && <ApprovalsTab />}
      {tab === "roles" && <RolesTab />}
    </div>
  );
}

// --------------------------------------------------------------------------- staff

function StaffTab() {
  const s = useSession();
  const [category, setCategory] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const list = useLoad(() => api<Items<StaffAccess>>("/v1/access/staff", { query: { category } }), [category, s.me?.active_scope_id]);
  return (
    <section className="stack">
      <div className="row">
        <Field label="Staff">
          {(id) => (
            <select id={id} value={category} onChange={(e) => setCategory(e.target.value)}>
              <option value="">Everyone</option>
              <option value="teaching">Teaching staff</option>
              <option value="non_teaching">Non-teaching staff</option>
            </select>
          )}
        </Field>
      </div>
      {list.loading && !list.data ? (
        <Loading what="Loading staff" />
      ) : list.error ? (
        <ErrorNote error={list.error} />
      ) : list.data!.items.length === 0 ? (
        <Empty title="No staff here">Staff appear once HR records them.</Empty>
      ) : (
        <ul className="list" aria-label="Staff and their access">
          {list.data!.items.map((x) => (
            <li key={x.staff_id} className="stack">
              <div className="row wrap">
                <strong>{x.name}</strong>
                <span className="small muted">
                  {x.category === "teaching" ? "Teaching" : "Non-teaching"} · {x.position ?? "No current post"}
                  {x.place ? ` · ${x.place}` : ""}
                </span>
                {x.account_status === "active" ? (
                  <span className="status tone-good">Active</span>
                ) : x.account_status === "suspended" ? (
                  <span className="status tone-bad">Suspended</span>
                ) : (
                  <span className="small muted">No account</span>
                )}
                <button className="link" onClick={() => setOpen(open === x.staff_id ? null : x.staff_id)} aria-expanded={open === x.staff_id}>
                  {open === x.staff_id ? "Close" : "Manage access"}
                </button>
              </div>
              <div className="small">
                {x.grants.length ? x.grants.map((g) => `${g.role_name} (${g.place})`).join("; ") : x.user_id ? "No roles" : ""}
                {x.pending.length > 0 && <span className="tone-warn"> · waiting for approval: {x.pending.map((p) => p.role_name).join(", ")}</span>}
              </div>
              {open === x.staff_id && <StaffPanel x={x} done={list.reload} />}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function useGrantable(scope: string | null) {
  return useLoad(() => (scope ? api<Items<string>>("/v1/access/grantable", { query: { scope_id: scope } }) : Promise.resolve({ items: [] as string[] })), [scope]);
}

function useCards() {
  return useLoad(() => api<Items<RoleCard>>("/v1/access/roles"), []);
}

function RoleSelect({ id, value, onChange, allowed, cards, optional }: { id: string; value: string; onChange: (v: string) => void; allowed: string[]; cards: RoleCard[]; optional?: boolean }) {
  return (
    <select id={id} value={value} onChange={(e) => onChange(e.target.value)}>
      {optional && <option value="">No role yet</option>}
      {cards
        .filter((c) => allowed.includes(c.code))
        .map((c) => (
          <option key={c.code} value={c.code}>
            {c.name}
            {c.approval ? " (needs approval)" : ""}
          </option>
        ))}
    </select>
  );
}

function StaffPanel({ x, done }: { x: StaffAccess; done: () => void }) {
  const s = useSession();
  const here = s.me?.active_scope_id ?? null;
  const places: [string, string][] = [];
  if (x.place_scope_id) places.push([x.place_scope_id, x.place ?? "Their place of work"]);
  if (here && here !== x.place_scope_id) places.push([here, "Where I am working now (my scope)"]);
  const [scope, setScope] = useState(places[0]?.[0] ?? "");
  const allowed = useGrantable(scope || null);
  const cards = useCards();
  const [email, setEmail] = useState("");
  const [role, setRole] = useState("");
  const [until, setUntil] = useState("");
  const [reason, setReason] = useState("");
  const [why, setWhy] = useState("");
  const [note, setNote] = useState<string | null>(null);
  const finish = (r: Assigned | null) => {
    setNote(assignedNote(r));
    setReason("");
    done();
  };
  const make = useAction(
    () => api<{ user_id: string; assigned: Assigned | null }>(`/v1/access/staff/${x.staff_id}/account`, { json: { email, role: role || null, scope_id: scope || null, reason: reason || null } }),
    (r) => finish(r.assigned),
  );
  const give = useAction(() => api<Assigned>(`/v1/access/users/${x.user_id}/roles`, { json: { role, scope_id: scope, valid_to: until || null, reason } }), finish);
  const revoke = useAction((g: GrantRow) => api(`/v1/access/grants/${g.id}/revoke`, { json: { reason: why } }), () => {
    setNote("Role withdrawn.");
    done();
  });
  const status = useAction((active: boolean) => api(`/v1/access/users/${x.user_id}/${active ? "reactivate" : "suspend"}`, { json: { reason: why } }), () => {
    setNote("Account updated.");
    done();
  });
  const list = allowed.data?.items ?? [];
  const placeField = places.length > 1 && (
    <Field label="Where">
      {(id) => (
        <select id={id} value={scope} onChange={(e) => setScope(e.target.value)}>
          {places.map(([v, l]) => (
            <option key={v} value={v}>
              {l}
            </option>
          ))}
        </select>
      )}
    </Field>
  );
  return (
    <div className="panel stack" aria-label={`Access for ${x.name}`}>
      {note && (
        <p className="tone-good" role="status">
          {note}
        </p>
      )}
      {!x.user_id ? (
        <form
          className="stack"
          onSubmit={(e) => {
            e.preventDefault();
            void make.run();
          }}
        >
          <h3>Give {x.name} an account</h3>
          <Field label="Work email address" hint="They sign in with it through the State's sign-in, with a second factor.">
            {(id) => <input id={id} type="email" value={email} onChange={(e) => setEmail(e.target.value)} required />}
          </Field>
          {placeField}
          <Field label="First role">{(id) => <RoleSelect id={id} value={role} onChange={setRole} allowed={list} cards={cards.data?.items ?? []} optional />}</Field>
          {role && <Field label="Reason">{(id) => <input id={id} value={reason} onChange={(e) => setReason(e.target.value)} minLength={5} maxLength={500} required />}</Field>}
          <ErrorNote error={make.error} />
          <div className="row">
            <Button busy={make.busy}>Make the account</Button>
          </div>
        </form>
      ) : (
        <>
          <p className="small muted">
            {x.login} · {x.account_status === "active" ? "active" : "suspended"} · last signed in {x.last_sign_in ? dateTime(x.last_sign_in) : "never"}
          </p>
          {x.grants.length > 0 && (
            <ul className="list" aria-label="Roles">
              {x.grants.map((g) => (
                <li key={g.id} className="row wrap">
                  <strong>{g.role_name}</strong> <span className="small muted">at {g.place} · from {date(g.valid_from)}{g.valid_to ? ` to ${date(g.valid_to)}` : ""}</span>
                  <button className="link" disabled={why.trim().length < 5} onClick={() => void revoke.run(g)} title={why.trim().length < 5 ? "Give a reason below first" : ""}>
                    Withdraw
                  </button>
                </li>
              ))}
            </ul>
          )}
          {x.account_status === "active" && (
            <form
              className="stack"
              onSubmit={(e) => {
                e.preventDefault();
                void give.run();
              }}
            >
              <h3>Give a role</h3>
              <div className="grid-2">
                {placeField}
                <Field label="Role">{(id) => <RoleSelect id={id} value={role} onChange={setRole} allowed={list} cards={cards.data?.items ?? []} optional />}</Field>
                <Field label="Until (optional)">{(id) => <input id={id} type="date" value={until} onChange={(e) => setUntil(e.target.value)} />}</Field>
              </div>
              <Field label="Reason">{(id) => <input id={id} value={reason} onChange={(e) => setReason(e.target.value)} minLength={5} maxLength={500} required />}</Field>
              <ErrorNote error={give.error} />
              <div className="row">
                <Button busy={give.busy} disabled={!role}>
                  Give the role
                </Button>
              </div>
            </form>
          )}
          <div className="stack">
            <Field label="Reason to withdraw a role or suspend" hint="Kept in the audit record.">
              {(id) => <input id={id} value={why} onChange={(e) => setWhy(e.target.value)} maxLength={500} />}
            </Field>
            <ErrorNote error={revoke.error || status.error} />
            <div className="row">
              {x.account_status === "active" ? (
                <Button kind="danger" busy={status.busy} disabled={why.trim().length < 5} onClick={() => void status.run(false)}>
                  Suspend the account
                </Button>
              ) : (
                <Button kind="secondary" busy={status.busy} disabled={why.trim().length < 5} onClick={() => void status.run(true)}>
                  Restore the account
                </Button>
              )}
            </div>
          </div>
        </>
      )}
    </div>
  );
}

// --------------------------------------------------------------------------- approvals

function ApprovalsTab() {
  const list = useLoad(() => api<Items<RequestRow>>("/v1/access/requests"), []);
  return (
    <section className="stack" aria-label="Approvals">
      {list.loading && !list.data ? (
        <Loading what="Loading requests" />
      ) : list.error ? (
        <ErrorNote error={list.error} />
      ) : list.data!.items.length === 0 ? (
        <Empty title="Nothing waiting">Administrator roles asked for at your places appear here for a second administrator.</Empty>
      ) : (
        <ul className="list">
          {list.data!.items.map((r) => (
            <Request key={r.id} r={r} done={list.reload} />
          ))}
        </ul>
      )}
    </section>
  );
}

function Request({ r, done }: { r: RequestRow; done: () => void }) {
  const [note, setNote] = useState("");
  const decide = useAction((approve: boolean) => api(`/v1/access/requests/${r.id}/decide`, { json: { approve, note: note || null } }), done);
  const cancel = useAction(() => api(`/v1/access/requests/${r.id}/cancel`, { method: "POST" }), done);
  return (
    <li className="stack">
      <div>
        <strong>
          {r.role_name} for {r.person}
        </strong>{" "}
        <span className="small muted">
          at {r.place}
          {r.valid_to ? ` until ${date(r.valid_to)}` : ""} · asked by {r.requested_by ?? "—"} on {dateTime(r.requested_at)}
        </span>
      </div>
      <p className="small">{r.reason}</p>
      {r.mine ? (
        <div className="row">
          <span className="small muted">Your request: another administrator decides.</span>
          <Button kind="quiet" busy={cancel.busy} onClick={() => void cancel.run()}>
            Withdraw it
          </Button>
        </div>
      ) : (
        <div className="row wrap">
          <Field label="Note">{(id) => <input id={id} value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} />}</Field>
          <Button busy={decide.busy} onClick={() => void decide.run(true)}>
            Approve
          </Button>
          <Button kind="quiet" busy={decide.busy} onClick={() => void decide.run(false)}>
            Refuse
          </Button>
        </div>
      )}
      <ErrorNote error={decide.error || cancel.error} />
    </li>
  );
}

// --------------------------------------------------------------------------- roles

function RolesTab() {
  const cards = useCards();
  if (cards.loading && !cards.data) return <Loading what="Loading roles" />;
  if (cards.error) return <ErrorNote error={cards.error} />;
  const groups = [...new Set(cards.data!.items.map((c) => c.group_name))];
  return (
    <section className="stack" aria-label="Roles and privileges">
      {groups.map((g) => (
        <div key={g} className="panel stack">
          <h2>{g}</h2>
          {cards
            .data!.items.filter((c) => c.group_name === g)
            .map((c) => (
              <details key={c.code}>
                <summary>
                  <strong>{c.name}</strong> <span className="mono small">{c.code}</span>
                  {c.approval && <span className="small tone-warn"> · needs a second administrator</span>}
                  <span className="small muted"> · {c.permissions.length} privileges</span>
                </summary>
                <ul className="small">
                  {c.permissions.map(([code, label, cell]) => (
                    <li key={code}>
                      {label}
                      {cell === "P" ? " (in part)" : ""}
                    </li>
                  ))}
                </ul>
              </details>
            ))}
        </div>
      ))}
    </section>
  );
}
