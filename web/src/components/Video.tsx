/**
 * Video evidence, the same everywhere on the platform (ADR-056): every video is sent with the
 * name of the event, when it happened and a description of what is being reported. The server
 * checks all three, the file type and size, scans the file and holds it until it is clean.
 */
import { useState, type ReactNode } from "react";
import { api, download, saveBlob } from "../api";
import { bytes, dateTime } from "../format";
import { Button, ErrorNote, Field, Status, useAction } from "./ui";

export const MAX_VIDEO_MB = 50;
export const VIDEO_ACCEPT = "video/mp4,video/quicktime,video/3gpp,video/webm";

export interface VideoFile {
  id: string;
  stage: "evidence" | "reported" | "completed";
  area_code: string | null;
  title: string;
  occurred_at: string;
  description: string;
  filename: string;
  mime: string;
  size: number;
  sha256: string;
  scan_status: "clean" | "pending" | "infected";
  uploaded_at: string;
  uploaded_by_id: string | null;
}

export interface VideoItem {
  video: VideoFile;
  uploaded_by: string | null;
}

/** "2026-12-14T09:30" for a datetime-local input, in the device's time. */
export function localNow(at: Date = new Date()): string {
  const d = new Date(at.getTime() - at.getTimezoneOffset() * 60_000);
  return d.toISOString().slice(0, 16);
}

/** The name, time and description every video needs, checked before anything is sent. */
export function videoProblem(file: File | null, title: string, when: string, description: string, now: Date = new Date()): string | null {
  if (!file) return "Choose the video.";
  if (!file.type.startsWith("video/")) return "Choose a video (MP4, MOV, 3GP or WebM).";
  if (file.size > MAX_VIDEO_MB * 1024 * 1024) return `The video is larger than ${MAX_VIDEO_MB} MB. Record a shorter clip.`;
  if (title.trim().length < 3) return "Name the event (at least 3 characters).";
  if (!when) return "Say when the event happened.";
  if (new Date(when).getTime() > now.getTime() + 5 * 60_000) return "The event cannot be in the future.";
  if (description.trim().length < 10) return "Describe the event being reported (at least 10 characters).";
  return null;
}

/** The form fields for one video, returned as FormData with any extra fields. */
export function VideoForm({
  path,
  heading,
  submit,
  extra,
  children,
  done,
}: {
  path: string;
  heading: string;
  submit: string;
  extra?: () => Record<string, string>;
  children?: ReactNode;
  done: (result: unknown) => void;
}) {
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [when, setWhen] = useState(localNow());
  const [description, setDescription] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [inputKey, setInputKey] = useState(0);
  const act = useAction(
    async () => {
      const form = new FormData();
      for (const [k, v] of Object.entries(extra?.() ?? {})) form.set(k, v);
      form.set("title", title.trim());
      form.set("occurred_at", new Date(when).toISOString());
      form.set("description", description.trim());
      form.set("file", file as File);
      return api(path, { form });
    },
    (r) => {
      setFile(null);
      setTitle("");
      setDescription("");
      setWhen(localNow());
      setInputKey((k) => k + 1);
      done(r);
    },
  );
  return (
    <form
      className="stack"
      onSubmit={(e) => {
        e.preventDefault();
        const p = videoProblem(file, title, when, description);
        setProblem(p);
        if (!p) void act.run();
      }}
    >
      <h3>{heading}</h3>
      <p className="small muted">
        Every video carries the name of the event, when it happened and what it shows. MP4, MOV, 3GP or WebM, at most {MAX_VIDEO_MB} MB. It is checked for
        malware before anyone can open it, and kept unchanged.
      </p>
      {children}
      <Field label="Name of the event">{(id) => <input id={id} value={title} onChange={(e) => setTitle(e.target.value)} minLength={3} maxLength={200} required />}</Field>
      <Field label="When it happened">
        {(id) => <input id={id} type="datetime-local" value={when} max={localNow()} onChange={(e) => setWhen(e.target.value)} required />}
      </Field>
      <Field label="Description of the event" hint="What the video shows and why it is being reported.">
        {(id) => <textarea id={id} rows={3} minLength={10} maxLength={2000} value={description} onChange={(e) => setDescription(e.target.value)} required />}
      </Field>
      <Field label="Video">
        {(id) => (
          <input key={inputKey} id={id} type="file" accept={VIDEO_ACCEPT} capture="environment" onChange={(e) => setFile(e.target.files?.[0] ?? null)} required />
        )}
      </Field>
      {problem && (
        <div className="note-error" role="alert">
          <strong>{problem}</strong>
        </div>
      )}
      <ErrorNote error={act.error} />
      <div className="row">
        <Button busy={act.busy}>{submit}</Button>
      </div>
    </form>
  );
}

const STAGE: Record<VideoFile["stage"], string> = { evidence: "Evidence", reported: "Reported", completed: "Finished work" };

/** Videos with their name, time and description; downloaded once scanned clean. */
export function VideoList({ items, href }: { items: VideoItem[]; href: (id: string) => string }) {
  const get = useAction(async (v: VideoFile) => {
    const f = await download(href(v.id));
    saveBlob(f.blob, f.name || v.filename);
  });
  if (items.length === 0) return null;
  return (
    <ul className="list" aria-label="Videos">
      {items.map(({ video: v, uploaded_by }) => (
        <li key={v.id} className="stack">
          <div className="row wrap">
            <strong>{v.title}</strong>
            <span className="small muted">{STAGE[v.stage]}</span>
            {v.area_code && <span className="mono small">{v.area_code}</span>}
            {v.scan_status === "clean" ? <span className="small tone-good">Checked: no malware</span> : <Status value={v.scan_status} />}
          </div>
          <p className="small">{v.description}</p>
          <p className="small muted">
            Happened {dateTime(v.occurred_at)} · sent {dateTime(v.uploaded_at)}
            {uploaded_by ? ` by ${uploaded_by}` : ""} · {bytes(v.size)}
          </p>
          {v.scan_status === "clean" ? (
            <button className="link" onClick={() => void get.run(v)}>
              Download {v.filename}
            </button>
          ) : (
            <span className="small muted">{v.scan_status === "pending" ? "Held until the malware check has run." : "Refused: malware found."}</span>
          )}
        </li>
      ))}
      <ErrorNote error={get.error} />
    </ul>
  );
}
