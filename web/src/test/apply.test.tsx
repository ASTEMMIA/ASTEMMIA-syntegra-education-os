import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApplyPage, statusText } from "../pages/Apply";

const intakes = {
  school_name: "TEST Central School",
  items: [{ id: "i1", title: "Primary intake", school_name: "TEST Central School", years: [{ code: "P1", name: "Primary 1" }], opens_on: "2026-12-01", closes_on: "2027-01-31", fee_minor: 500000, open_now: true, form: { sections: {}, documents: [], questions: [] }, welcome: "Welcome." }],
  captcha: { captcha_provider: "dev", captcha_site_key: null, captcha_script_url: null },
};

function reply(body: unknown, status = 200) {
  return Promise.resolve(new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }));
}

afterEach(() => {
  vi.restoreAllMocks();
  sessionStorage.clear();
  window.history.replaceState(null, "", "/");
});

describe("the online application page", () => {
  it("says an incomplete link is incomplete", async () => {
    window.history.replaceState(null, "", "/app/apply");
    render(<ApplyPage />);
    expect((await screen.findByRole("alert")).textContent).toContain("This link is incomplete");
  });

  it("lists open intakes and signs in with an emailed code, keeping the token out of the URL", async () => {
    window.history.replaceState(null, "", "/app/apply?school=s1&state=NG-AB");
    const calls: { url: string; init?: RequestInit }[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation((url, init) => {
      const u = String(url);
      calls.push({ url: u, init });
      if (u.endsWith("/institutions/s1/intakes")) return reply(intakes);
      if (u.endsWith("/applicants/code")) return reply({ next_action: "sent" }, 202);
      if (u.endsWith("/applicants/session")) return reply({ token: "t".repeat(40), expires_in: 28800 });
      if (u.endsWith("/applicants/applications")) return reply({ email: "a@example.com", items: [] });
      return reply({}, 404);
    });
    render(<ApplyPage />);
    expect(await screen.findByRole("heading", { name: "Apply to TEST Central School" })).toBeTruthy();
    expect(screen.getByText(/Application fee ₦5,000.00/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Email address"), { target: { value: "a@example.com" } });
    fireEvent.click(screen.getByLabelText(/I am not a robot/));
    fireEvent.click(screen.getByRole("button", { name: "Email me a code" }));
    fireEvent.change(await screen.findByLabelText("Code from the email"), { target: { value: "12x3456" } });
    expect((screen.getByLabelText("Code from the email") as HTMLInputElement).value).toBe("123456");
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("region", { name: "My applications" })).toBeTruthy();
    const mine = calls.find((c) => c.url.endsWith("/applicants/applications"))!;
    expect((mine.init?.headers as Record<string, string>)["X-Applicant-Token"]).toBe("t".repeat(40));
    expect(calls.every((c) => !c.url.includes("tttt"))).toBe(true);
    expect(screen.getByRole("button", { name: "Apply to Primary intake" })).toBeTruthy();
  });

  it("describes statuses in plain words", () => {
    expect(statusText("under_review")).toBe("Being reviewed");
    expect(statusText("offered")).toBe("A place is offered");
    expect(statusText("something_new")).toBe("something new");
  });
});
