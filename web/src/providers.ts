/**
 * The private education providers portal (ADR-054): what the screens send and show.
 *
 * Public calls (sign-up, sign-in, the account-less application and its status) carry no token.
 * Portal calls go through `api()`, so they carry the provider's token and an Idempotency-Key.
 */
import { ApiError, api, toError, type MfaChallenge } from "./api";

export const KINDS = [
  { value: "proprietor", label: "Proprietor" },
  { value: "organisation", label: "Organisation (with a CAC number)" },
  { value: "individual", label: "Individual" },
] as const;

export const DOC_KINDS = [
  { value: "cac_certificate", label: "CAC certificate" },
  { value: "premises", label: "Premises (title, lease or approval)" },
  { value: "safety", label: "Safety (fire, building, health)" },
  { value: "other", label: "Other" },
] as const;

export const ACCEPT = "application/pdf,image/jpeg,image/png";
export const MAX_BYTES = 10 * 1024 * 1024;

export interface ProviderInfo {
  id: string;
  reference: string;
  kind: string;
  name: string;
  cac_number: string | null;
  contact_name: string;
  email: string;
  phone: string;
  status: string;
}

export interface Doc {
  id: string;
  kind: string;
  filename: string;
  mime: string;
  size: number;
  sha256: string;
  scan_status: "clean" | "pending" | "infected";
  uploaded_at: string;
}

export interface HistoryEntry {
  status?: string;
  event?: string;
  at: string;
  note?: string | null;
  by?: string;
}

export interface Application {
  reference: string;
  status: string;
  regulator: string;
  email_verified: boolean;
  school: { name: string; type: string; lga: string; levels: string[]; full_address: string };
  proprietor: { name: string; email: string; phone: string; cac_number: string | null };
  history: HistoryEntry[];
  decision_note: string | null;
  institution_id: string | null;
  allowed_next: string[];
  provider_id: string | null;
  stage_due_at: string | null;
  information_request: { message: string; asked_at: string } | null;
  documents: Doc[];
  fee?: { amount_minor: number; paid: boolean } | null;
}

export interface BillingRow {
  institution_id: string;
  name: string;
  invoices: number;
  invoiced_minor: number;
  collected_minor: number;
  outstanding_minor: number;
  overdue_minor: number;
}

export interface School {
  institution_id: string;
  reference: string;
  name: string;
  institution_code: string;
  lga: string;
  status: string;
}

export interface FormConfig {
  captcha_provider: "dev" | "siteverify";
  captcha_site_key: string | null;
  captcha_script_url: string | null;
  required_address_fields: string[];
  postcode: { label: string; example: string };
}

const STATUS: Record<string, string> = {
  awaiting_email_verification: "Waiting for you to confirm your email",
  submitted: "Submitted, waiting for review",
  under_review: "Under review",
  site_inspection: "Waiting for the site inspection",
  approved: "Approved",
  rejected: "Rejected",
};

/** What a provider reads about an application's state. */
export function statusLabel(a: Pick<Application, "status" | "information_request">): string {
  if (a.information_request) return "The regulator needs more information from you";
  return STATUS[a.status] ?? a.status;
}

export function isOpen(status: string): boolean {
  return status === "submitted" || status === "under_review" || status === "site_inspection";
}

/** The deadline for the regulator's current step, or that the clock is stopped. */
export function dueText(a: Pick<Application, "stage_due_at" | "information_request">, now = new Date()): string | null {
  if (a.information_request) return "The review is paused until you answer.";
  if (!a.stage_due_at) return null;
  const due = new Date(a.stage_due_at.endsWith("Z") ? a.stage_due_at : a.stage_due_at + "Z");
  const days = Math.ceil((due.getTime() - now.getTime()) / 86_400_000);
  const when = due.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
  return days < 0 ? `Overdue since ${when}` : `Due by ${when}`;
}

const EVENT: Record<string, string> = {
  email_verified: "Email confirmed",
  information_requested: "The regulator asked for more information",
  information_provided: "Information sent",
  document_added: "Document added",
};

export function historyLabel(h: HistoryEntry): string {
  if (h.status) return STATUS[h.status] ?? h.status;
  return EVENT[h.event ?? ""] ?? h.event ?? "";
}

const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;
const CAC = /^(RC|BN|IT)?\s?-?\d{4,8}$/i;

export interface SignUpForm {
  kind: string;
  name: string;
  cac_number: string;
  contact_name: string;
  email: string;
  phone: string;
}

/** The checks the server makes, so mistakes show before sending. The server still decides. */
export function checkSignUp(f: SignUpForm): string[] {
  const out: string[] = [];
  if (!KINDS.some((k) => k.value === f.kind)) out.push("Choose what kind of provider you are.");
  if (f.name.trim().length < 3) out.push("Give the provider's name.");
  if (f.contact_name.trim().length < 3) out.push("Give the contact person's name.");
  if (!EMAIL.test(f.email.trim())) out.push("Give a valid email address.");
  if (f.phone.replace(/\D/g, "").length < 7) out.push("Give a valid phone number.");
  if (f.cac_number.trim() && !CAC.test(f.cac_number.trim())) out.push("A CAC number looks like RC 123456, BN 1234567 or IT 12345.");
  if (f.kind === "organisation" && !f.cac_number.trim()) out.push("An organisation needs its CAC number.");
  return out;
}

/** A supporting document's type and size, before uploading. The server checks the bytes. */
export function checkFile(f: { name: string; size: number; type: string }): string | null {
  if (f.size === 0) return "The file is empty.";
  if (f.size > MAX_BYTES) return "The file is larger than 10 MB.";
  if (!ACCEPT.split(",").includes(f.type)) return "Send a PDF, JPEG or PNG file.";
  return null;
}

export function size(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

// --------------------------------------------------------------------------- public calls

async function post<T>(path: string, body: unknown): Promise<T> {
  let r: Response;
  try {
    r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  } catch {
    throw new ApiError(0, "No connection", "The server could not be reached.", "Check your connection and try again.");
  }
  if (!r.ok) throw await toError(r);
  return (await r.json()) as T;
}

const J = (jurisdiction: string) => encodeURIComponent(jurisdiction.trim().toUpperCase());

export function formConfig(jurisdiction: string): Promise<FormConfig> {
  return fetch(`/v1/public/${J(jurisdiction)}/private-school-applications/form`).then(async (r) => {
    if (!r.ok) throw await toError(r);
    return (await r.json()) as FormConfig;
  });
}

export function signUp(jurisdiction: string, f: SignUpForm, captcha: string): Promise<{ detail: string }> {
  return post(`/v1/public/${J(jurisdiction)}/providers`, {
    ...f,
    cac_number: f.cac_number.trim() || null,
    captcha_token: captcha,
  });
}

export function confirmAccount(jurisdiction: string, code: string): Promise<{ verified: boolean; next_action: string }> {
  return post(`/v1/public/${J(jurisdiction)}/providers/verify`, { code: code.trim() });
}

export function askCode(tenant: string, email: string): Promise<{ detail: string }> {
  return post("/v1/auth/provider/email-code", { tenant_code: tenant.trim().toUpperCase(), email: email.trim() });
}

export function sendCode(tenant: string, email: string, code: string): Promise<MfaChallenge> {
  return post("/v1/auth/provider/email-code/verify", {
    tenant_code: tenant.trim().toUpperCase(),
    email: email.trim(),
    code: code.trim(),
  });
}

export function applyWithoutAccount(jurisdiction: string, form: Record<string, string>, captcha: string): Promise<{ reference: string; next_action: string }> {
  const body: Record<string, string | null> = {};
  for (const [k, v] of Object.entries(form)) body[k] = v.trim() === "" ? null : v.trim();
  return post(`/v1/public/${J(jurisdiction)}/private-school-applications`, { ...body, captcha_token: captcha });
}

export function confirmApplication(jurisdiction: string, reference: string, code: string): Promise<{ email_verified: boolean; next_action?: string }> {
  return post(`/v1/public/${J(jurisdiction)}/private-school-applications/${encodeURIComponent(reference.trim().toUpperCase())}/verify-email`, {
    code: code.trim(),
  });
}

export interface PublicStatus {
  reference: string;
  status: string;
  school_name: string;
  submitted_at: string;
  next_action?: string;
  reason?: string;
  information_requested?: boolean;
}

export async function publicStatus(jurisdiction: string, reference: string, email: string): Promise<PublicStatus> {
  const q = new URLSearchParams({ email: email.trim() });
  const r = await fetch(`/v1/public/${J(jurisdiction)}/private-school-applications/${encodeURIComponent(reference.trim().toUpperCase())}?${q}`);
  if (!r.ok) throw await toError(r);
  return (await r.json()) as PublicStatus;
}

// --------------------------------------------------------------------------- portal calls

export interface Administrator {
  id: string | null;
  name: string;
  email: string;
  status: "founding" | "invited" | "expired" | "active" | "removed";
  invited_at: string | null;
  accepted_at: string | null;
  removed_at: string | null;
  removal_reason: string | null;
  is_you: boolean;
}

export const ADMIN_STATUS: Record<Administrator["status"], string> = {
  founding: "Founding administrator",
  invited: "Invited, not yet accepted",
  expired: "Invitation expired",
  active: "Administrator",
  removed: "Removed",
};

export const portal = {
  me: () => api<{ provider: ProviderInfo; counts: { applications: number; open: number; information_requested: number; schools: number } }>("/v1/provider/me"),
  applications: () => api<{ items: Application[] }>("/v1/provider/applications"),
  application: (ref: string) => api<Application>(`/v1/provider/applications/${encodeURIComponent(ref)}`),
  addSchool: (form: Record<string, string>) => {
    const body: Record<string, string | null> = {};
    for (const [k, v] of Object.entries(form)) body[k] = v.trim() === "" ? null : v.trim();
    return api<{ reference: string; next_action: string }>("/v1/provider/applications", { json: body });
  },
  upload: (ref: string, kind: string, file: File) => {
    const form = new FormData();
    form.set("kind", kind);
    form.set("file", file);
    return api<{ document_id: string; scan_status: string; next_action: string | null }>(
      `/v1/provider/applications/${encodeURIComponent(ref)}/documents`,
      { form },
    );
  },
  answer: (ref: string, answer: string) => api<Application>(`/v1/provider/applications/${encodeURIComponent(ref)}/answer`, { json: { answer } }),
  schools: () => api<{ items: School[] }>("/v1/provider/schools"),
  administrators: () => api<{ items: Administrator[] }>("/v1/provider/administrators"),
  invite: (name: string, email: string) => api<Administrator>("/v1/provider/administrators", { json: { name, email } }),
  removeAdministrator: (id: string, reason: string) => api<Administrator>(`/v1/provider/administrators/${encodeURIComponent(id)}/remove`, { json: { reason } }),
  billing: () => api<{ items: BillingRow[]; total: Record<string, number> }>("/v1/provider/billing"),
  payFee: (ref: string) =>
    api<{ payment_reference: string; authorization_url: string }>(`/v1/provider/applications/${encodeURIComponent(ref)}/fee`, { method: "POST" }),
  workspace: (institutionId: string) =>
    api<{ access_token: string; refresh_token: string; expires_in: number; user_id: string; tenant_id: string }>(
      `/v1/provider/schools/${encodeURIComponent(institutionId)}/workspace`,
      { method: "POST" },
    ),
};
