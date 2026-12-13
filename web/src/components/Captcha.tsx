import { useEffect, useRef, useState } from "react";
import type { FormConfig } from "../providers";

/** The human check on public forms (ADR-015, ADR-054).
 *
 * In development the server accepts only the stand-in token "dev-ok", given by ticking a box.
 * In production the provider's own widget (Cloudflare Turnstile, hCaptcha or reCAPTCHA) is
 * loaded from the script the server names; its origin is the only one the app's CSP allows
 * besides this site. The server verifies the token; nothing here decides. */
export function Captcha({ config, onToken }: { config: FormConfig | null; onToken: (t: string | null) => void }) {
  if (!config) return null;
  if (config.captcha_provider === "dev") return <DevCheck onToken={onToken} />;
  return <Widget config={config} onToken={onToken} />;
}

function DevCheck({ onToken }: { onToken: (t: string | null) => void }) {
  return (
    <label className="row small">
      <input type="checkbox" onChange={(e) => onToken(e.target.checked ? "dev-ok" : null)} /> I am not a robot (development check)
    </label>
  );
}

interface RenderApi {
  render: (el: HTMLElement, opts: Record<string, unknown>) => unknown;
}

export function widgetGlobal(scriptUrl: string): "turnstile" | "hcaptcha" | "grecaptcha" {
  if (scriptUrl.includes("hcaptcha")) return "hcaptcha";
  if (scriptUrl.includes("recaptcha")) return "grecaptcha";
  return "turnstile";
}

function Widget({ config, onToken }: { config: FormConfig; onToken: (t: string | null) => void }) {
  const box = useRef<HTMLDivElement>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const url = config.captcha_script_url;
    if (!url || !config.captcha_site_key) {
      setFailed(true);
      return;
    }
    const name = widgetGlobal(url);
    const draw = () => {
      const w = (window as unknown as Record<string, RenderApi | undefined>)[name];
      if (!w || !box.current) return setFailed(true);
      w.render(box.current, {
        sitekey: config.captcha_site_key,
        callback: (t: string) => onToken(t),
        "expired-callback": () => onToken(null),
        "error-callback": () => onToken(null),
      });
    };
    let tag = document.querySelector<HTMLScriptElement>(`script[data-captcha="${name}"]`);
    if (tag) {
      draw();
      return;
    }
    tag = document.createElement("script");
    tag.src = url;
    tag.async = true;
    tag.dataset.captcha = name;
    tag.onload = draw;
    tag.onerror = () => setFailed(true);
    document.head.appendChild(tag);
  }, [config, onToken]);
  return (
    <div>
      <div ref={box} />
      {failed && <p className="note-error">The human check could not load. Reload the page, or try again later.</p>}
    </div>
  );
}
