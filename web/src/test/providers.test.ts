import { afterEach, describe, expect, it, vi } from "vitest";
import { widgetGlobal } from "../components/Captcha";
import { ownershipNote } from "../pages/Monitoring";
import { askCode, checkFile, checkSignUp, dueText, historyLabel, isOpen, portal, publicStatus, signUp, size, statusLabel } from "../providers";
import { inPortal } from "../session";
import { clearSession, setSession } from "../api";

const ok = { kind: "organisation", name: "Bright Future Ltd", cac_number: "RC 1234567", contact_name: "Ada Okeke", email: "ada@example.ng", phone: "0803 555 0101" };

describe("providers portal", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    clearSession();
  });

  it("checks the sign-up form as the server does", () => {
    expect(checkSignUp(ok)).toEqual([]);
    expect(checkSignUp({ ...ok, cac_number: "" })).toEqual(["An organisation needs its CAC number."]);
    expect(checkSignUp({ ...ok, kind: "individual", cac_number: "" })).toEqual([]);
    const all = checkSignUp({ kind: "", name: "", cac_number: "nope", contact_name: "", email: "x", phone: "1" });
    expect(all).toHaveLength(6);
  });

  it("checks a file's type and size before uploading", () => {
    expect(checkFile({ name: "a.pdf", size: 10, type: "application/pdf" })).toBeNull();
    expect(checkFile({ name: "a.svg", size: 10, type: "image/svg+xml" })).toMatch(/PDF, JPEG or PNG/);
    expect(checkFile({ name: "a.pdf", size: 0, type: "application/pdf" })).toMatch(/empty/);
    expect(checkFile({ name: "a.pdf", size: 11 * 1024 * 1024, type: "application/pdf" })).toMatch(/10 MB/);
    expect([size(500), size(2048), size(3 * 1024 * 1024)]).toEqual(["500 B", "2 KB", "3.0 MB"]);
  });

  it("says where an application stands, and that the clock stops for a request", () => {
    expect(statusLabel({ status: "under_review", information_request: null })).toBe("Under review");
    expect(statusLabel({ status: "under_review", information_request: { message: "x", asked_at: "" } })).toMatch(/more information/);
    expect(statusLabel({ status: "odd", information_request: null })).toBe("odd");
    expect(dueText({ stage_due_at: null, information_request: { message: "x", asked_at: "" } })).toMatch(/paused/);
    expect(dueText({ stage_due_at: null, information_request: null })).toBeNull();
    const now = new Date("2026-12-10T12:00:00Z");
    expect(dueText({ stage_due_at: "2026-12-20T12:00:00", information_request: null }, now)).toMatch(/^Due by/);
    expect(dueText({ stage_due_at: "2026-12-01T12:00:00Z", information_request: null }, now)).toMatch(/^Overdue/);
    expect(historyLabel({ status: "approved", at: "" })).toBe("Approved");
    expect(historyLabel({ event: "information_requested", at: "" })).toMatch(/asked/);
    expect(historyLabel({ event: "unknown", at: "" })).toBe("unknown");
    expect(historyLabel({ at: "" })).toBe("");
    expect([isOpen("submitted"), isOpen("approved")]).toEqual([true, false]);
  });

  it("keeps the portal's session apart from the staff app", () => {
    expect(inPortal("/app/providers")).toBe(true);
    expect(inPortal("/app/providers/portal/applications/PSR-2026-000001")).toBe(true);
    expect(inPortal("/app/providersx")).toBe(false);
    expect(inPortal("/app/monitoring")).toBe(false);
  });

  it("picks the CAPTCHA provider's widget from its script", () => {
    expect(widgetGlobal("https://challenges.cloudflare.com/turnstile/v0/api.js")).toBe("turnstile");
    expect(widgetGlobal("https://js.hcaptcha.com/1/api.js")).toBe("hcaptcha");
    expect(widgetGlobal("https://www.google.com/recaptcha/api.js")).toBe("grecaptcha");
  });

  it("notes government and private schools on the dashboard", () => {
    expect(ownershipNote({ government: 5, private: 3 })).toBe("5 government · 3 private");
    expect(ownershipNote({ private: 1 })).toBe("1 private");
    expect(ownershipNote({})).toBeUndefined();
    expect(ownershipNote(undefined)).toBeUndefined();
  });

  it("sends public forms without a token, and turns problems into readable errors", async () => {
    const calls: { url: string; init?: RequestInit }[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        calls.push({ url, init });
        if (url.includes("/providers") && init?.method === "POST") return new Response(JSON.stringify({ detail: "check" }), { status: 202 });
        if (url.includes("email-code")) return new Response(JSON.stringify({ title: "Too many", detail: "too many attempts", next_action: "Wait" }), { status: 429 });
        return new Response(JSON.stringify({ title: "Not found", detail: "no application matches" }), { status: 404 });
      }),
    );
    setSession({ access_token: "secret", refresh_token: "r", expires_in: 1, user_id: "u", tenant_id: "t" });
    await signUp("ng-ab", { ...ok, cac_number: " " }, "dev-ok");
    const body = JSON.parse(String(calls[0]!.init!.body));
    expect(calls[0]!.url).toBe("/v1/public/NG-AB/providers");
    expect(body.cac_number).toBeNull();
    expect(body.captcha_token).toBe("dev-ok");
    expect((calls[0]!.init!.headers as Record<string, string>).Authorization).toBeUndefined();
    await expect(askCode("NG-AB", "a@b.ng")).rejects.toMatchObject({ status: 429, nextAction: "Wait" });
    await expect(publicStatus("NG-AB", "psr-2026-000001", "a@b.ng")).rejects.toMatchObject({ status: 404 });
    expect(calls[2]!.url).toBe("/v1/public/NG-AB/private-school-applications/PSR-2026-000001/status");
    expect(calls[2]!.url).not.toContain("a%40b.ng");
    expect(JSON.parse(String(calls[2]!.init!.body))).toEqual({ email: "a@b.ng" });
  });

  it("uploads documents as a form, with the provider's token and an idempotency key", async () => {
    let seen: RequestInit | undefined;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (_url: string, init?: RequestInit) => {
        seen = init;
        return new Response(JSON.stringify({ document_id: "d", scan_status: "clean", next_action: null }), { status: 201 });
      }),
    );
    setSession({ access_token: "tok", refresh_token: "r", expires_in: 1, user_id: "u", tenant_id: "t" });
    await portal.upload("PSR-2026-000001", "premises", new File(["%PDF-"], "a.pdf", { type: "application/pdf" }));
    const h = seen!.headers as Record<string, string>;
    expect(h.Authorization).toBe("Bearer tok");
    expect(h["Idempotency-Key"]).toBeTruthy();
    expect((seen!.body as FormData).get("kind")).toBe("premises");
  });
});
