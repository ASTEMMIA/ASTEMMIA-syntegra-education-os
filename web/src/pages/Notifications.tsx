/**
 * Notifications (CEDA §26.1, ADR-034): what has happened for me, how I want to be told of each
 * kind of thing, my quiet hours and daily digest, and whether this browser shows push
 * notifications. Emergencies always come by every channel.
 */
import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router";
import { api } from "../api";
import { Button, Empty, ErrorNote, Loading, PageHead, useAction } from "../components/ui";

export interface Notice {
  id: string;
  category: string;
  emergency: boolean;
  title: string;
  body: string;
  link: string | null;
  created_at: string;
  read: boolean;
}

export interface Prefs {
  quiet_start: string | null;
  quiet_end: string | null;
  email_digest: boolean;
  channels: Record<string, string[]>;
  locked: string[];
  reachable: string[];
}

export const CHANNELS: [string, string][] = [
  ["in_app", "In the app"],
  ["push", "Push"],
  ["email", "Email"],
  ["sms", "Text message"],
];

export const CATEGORY: Record<string, string> = {
  message: "Messages",
  announcement: "Announcements",
  emergency: "Emergencies",
  fees: "Fees and payments",
  attendance: "Attendance",
  results: "Results",
  behaviour: "Behaviour and wellbeing",
  send: "Special educational needs",
  system: "Account and system",
  photos: "Photo renewals",
};

const CHANGED = "syn:notifications-changed";

/** Unread notifications for the bell; re-checked every 30 seconds and after changes. */
export function useNotificationCount(): number {
  const [n, setN] = useState(0);
  const check = useCallback(() => {
    api<{ unread: number }>("/v1/notifications", { query: { unread: true, limit: 1 } }).then(
      (r) => setN(r.unread),
      () => {},
    );
  }, []);
  useEffect(() => {
    check();
    window.addEventListener(CHANGED, check);
    window.addEventListener("syn:messages-changed", check); // reading a conversation reads its notices
    const t = setInterval(() => document.visibilityState === "visible" && check(), 30_000);
    return () => {
      window.removeEventListener(CHANGED, check);
      window.removeEventListener("syn:messages-changed", check);
      clearInterval(t);
    };
  }, [check]);
  return n;
}

/** A link the API gives (/app/...) as a route inside this app. */
export function route(link: string | null): string | null {
  if (!link) return null;
  return link.startsWith("/app/") ? link.slice(4) : link.startsWith("/") ? link : null;
}

/** Quiet hours are both set or both cleared. */
export function quietError(start: string, end: string): string | null {
  if (!start && !end) return null;
  if (!start || !end) return "Give both the start and the end of quiet hours, or neither.";
  if (start === end) return "Quiet hours cannot start and end at the same time.";
  return null;
}

function when(s: string): string {
  return new Date(s).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

export function NotificationsPage() {
  const nav = useNavigate();
  const [items, setItems] = useState<Notice[] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const load = useCallback(() => {
    api<{ items: Notice[] }>("/v1/notifications", { query: { limit: 100 } }).then((r) => setItems(r.items), setError);
  }, []);
  useEffect(load, [load]);
  const read = useAction(
    async (ids: string[] | null) => api("/v1/notifications/read", { json: { ids } }),
    () => {
      window.dispatchEvent(new Event(CHANGED));
      load();
    },
  );
  const open = async (n: Notice) => {
    if (!n.read) await read.run([n.id]);
    const to = route(n.link);
    if (to) nav(to);
  };
  const unread = (items ?? []).filter((n) => !n.read).length;
  return (
    <>
      <PageHead eyebrow="For you" title="Notifications">
        {unread > 0 && (
          <Button kind="secondary" busy={read.busy} onClick={() => void read.run(null)}>
            Mark all read
          </Button>
        )}
      </PageHead>
      <ErrorNote error={error ?? read.error} />
      {items === null && !error && <Loading />}
      {items?.length === 0 && <Empty title="Nothing yet">Messages, announcements, fees and results will appear here.</Empty>}
      {items && items.length > 0 && (
        <ul className="notices" aria-label="Notifications">
          {items.map((n) => (
            <li key={n.id} className={`notice ${n.read ? "" : "unread"} ${n.emergency ? "emergency" : ""}`}>
              <button className="notice-open" onClick={() => void open(n)}>
                <span className="eyebrow">
                  {n.emergency ? "Emergency" : CATEGORY[n.category] ?? n.category} · {when(n.created_at)}
                </span>
                <strong>{n.title}</strong>
                {n.body && <span className="small">{n.body}</span>}
              </button>
              {!n.read && <span className="sr">Unread</span>}
            </li>
          ))}
        </ul>
      )}
      <PreferencesPanel />
    </>
  );
}

// --------------------------------------------------------------------------- preferences

export function PreferencesPanel() {
  const [p, setP] = useState<Prefs | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [saved, setSaved] = useState(false);
  const load = useCallback(() => {
    api<Prefs>("/v1/notifications/preferences").then(setP, setError);
  }, []);
  useEffect(load, [load]);
  const save = useAction(
    async (next: Prefs) =>
      api<Prefs>("/v1/notifications/preferences", {
        method: "PUT",
        json: {
          quiet_start: next.quiet_start || null,
          quiet_end: next.quiet_end || null,
          email_digest: next.email_digest,
          channels: Object.fromEntries(Object.entries(next.channels).filter(([c]) => !next.locked.includes(c))),
        },
      }),
    (r) => {
      setP(r);
      setSaved(true);
    },
  );
  if (!p) return error ? <ErrorNote error={error} /> : <Loading what="Loading your preferences" />;
  const qe = quietError(p.quiet_start ?? "", p.quiet_end ?? "");
  const toggle = (cat: string, ch: string) => {
    const now = new Set(p.channels[cat] ?? []);
    if (now.has(ch)) now.delete(ch);
    else now.add(ch);
    setSaved(false);
    setP({ ...p, channels: { ...p.channels, [cat]: [...now].sort() } });
  };
  return (
    <section className="panel stack" aria-labelledby="prefs-h">
      <h2 id="prefs-h">How you are told</h2>
      <table className="table prefs">
        <thead>
          <tr>
            <th scope="col">About</th>
            {CHANNELS.map(([c, label]) => (
              <th key={c} scope="col">
                {label}
                {c !== "in_app" && !p.reachable.includes(c) && <div className="small muted">{c === "push" ? "not set up" : "none on file"}</div>}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {Object.keys(CATEGORY).map((cat) => {
            const locked = p.locked.includes(cat);
            return (
              <tr key={cat}>
                <th scope="row">
                  {CATEGORY[cat]}
                  {locked && <div className="small muted">Always by every channel</div>}
                </th>
                {CHANNELS.map(([c, label]) => (
                  <td key={c}>
                    <input
                      type="checkbox"
                      aria-label={`${CATEGORY[cat]} by ${label}`}
                      checked={(p.channels[cat] ?? []).includes(c)}
                      disabled={locked || c === "in_app"}
                      onChange={() => toggle(cat, c)}
                    />
                  </td>
                ))}
              </tr>
            );
          })}
        </tbody>
      </table>
      <fieldset className="row wrap">
        <legend>Quiet hours (Lagos time): no push or text messages, except emergencies</legend>
        <label>
          From{" "}
          <input type="time" value={p.quiet_start ?? ""} onChange={(e) => (setSaved(false), setP({ ...p, quiet_start: e.target.value || null }))} />
        </label>
        <label>
          to <input type="time" value={p.quiet_end ?? ""} onChange={(e) => (setSaved(false), setP({ ...p, quiet_end: e.target.value || null }))} />
        </label>
      </fieldset>
      <label>
        <input type="checkbox" checked={p.email_digest} onChange={(e) => (setSaved(false), setP({ ...p, email_digest: e.target.checked }))} /> Send my
        emails as one digest at 18:00 each day
      </label>
      {qe && (
        <p className="note-warn" role="alert">
          {qe}
        </p>
      )}
      <ErrorNote error={save.error} />
      <div className="row">
        <Button busy={save.busy} disabled={!!qe} onClick={() => void save.run(p)}>
          Save preferences
        </Button>
        {saved && (
          <span className="small" role="status">
            Saved.
          </span>
        )}
      </div>
      <PushPanel onChange={load} />
    </section>
  );
}

// --------------------------------------------------------------------------- push

/** The browser's subscription, if push is possible here. */
async function registration(): Promise<ServiceWorkerRegistration | null> {
  if (!("serviceWorker" in navigator) || !("PushManager" in window)) return null;
  return navigator.serviceWorker.register("/app/sw.js", { scope: "/app/" });
}

function keyBytes(b64u: string): Uint8Array {
  const pad = "=".repeat((4 - (b64u.length % 4)) % 4);
  const raw = atob((b64u + pad).replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from(raw, (c) => c.charCodeAt(0));
}

function b64u(buf: ArrayBuffer | null): string {
  const s = btoa(String.fromCharCode(...new Uint8Array(buf ?? new ArrayBuffer(0))));
  return s.replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function PushPanel({ onChange }: { onChange: () => void }) {
  const [key, setKey] = useState<string | null | undefined>(undefined);
  const [sub, setSub] = useState<PushSubscription | null>(null);
  useEffect(() => {
    api<{ public_key: string | null }>("/v1/notifications/push/key").then((r) => setKey(r.public_key), () => setKey(null));
    void registration()
      .then((r) => r?.pushManager.getSubscription() ?? null)
      .then(setSub, () => {});
  }, []);
  const on = useAction(async () => {
    const reg = await registration();
    if (!reg || !key) throw new Error("This browser cannot show push notifications.");
    if ((await Notification.requestPermission()) !== "granted") throw new Error("Notifications are blocked for this site in your browser settings.");
    const s = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(key) as BufferSource });
    await api("/v1/notifications/push", {
      json: { endpoint: s.endpoint, p256dh: b64u(s.getKey("p256dh")), auth: b64u(s.getKey("auth")), label: navigator.platform || null },
    });
    return s;
  }, (s) => (setSub(s), onChange()));
  const off = useAction(async () => {
    if (!sub) return;
    await api("/v1/notifications/push/unsubscribe", { json: { endpoint: sub.endpoint } }).catch(() => {});
    await sub.unsubscribe();
  }, () => (setSub(null), onChange()));
  if (key === undefined) return null;
  if (key === null)
    return <p className="small muted">Push notifications are not switched on for this service.</p>;
  return (
    <div className="row wrap">
      {sub ? (
        <>
          <span className="small">This browser shows push notifications.</span>
          <Button kind="secondary" busy={off.busy} onClick={() => void off.run()}>
            Stop on this browser
          </Button>
        </>
      ) : (
        <Button kind="secondary" busy={on.busy} onClick={() => void on.run()}>
          Show push notifications on this browser
        </Button>
      )}
      <ErrorNote error={on.error ?? off.error} />
    </div>
  );
}
