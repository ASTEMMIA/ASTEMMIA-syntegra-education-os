/** Small pure helpers for the records screens (ADR-053). */
import type { ScanPart, Segment } from "./types";

/** Kobo as naira, e.g. 42500 -> "₦425.00". */
export function naira(kobo: number): string {
  const sign = kobo < 0 ? "-" : "";
  const abs = Math.abs(kobo);
  const whole = Math.floor(abs / 100).toLocaleString("en-NG");
  return `${sign}₦${whole}.${String(abs % 100).padStart(2, "0")}`;
}

/** Naira typed by a person ("25", "25.5", "1,000") as kobo, or null if it is not an amount. */
export function toKobo(text: string): number | null {
  const t = text.replace(/[,\s₦]/g, "");
  if (!/^\d+(\.\d{1,2})?$/.test(t)) return null;
  const [whole, frac = ""] = t.split(".");
  return Number(whole) * 100 + Number(frac.padEnd(2, "0"));
}

/** Whether a passage has a match worth showing. */
export function hasHit(snippet: Segment[]): boolean {
  return snippet.some((s) => s.hit);
}

/** "page 3" or "pages 3-5". */
export function pageSpan(p: Pick<ScanPart, "first" | "last">): string {
  return p.first === p.last ? `page ${p.first}` : `pages ${p.first}-${p.last}`;
}

/** Problems with an operator's split, as the API would find them (shown before sending). */
export function splitProblems(pages: number, parts: Pick<ScanPart, "first" | "last" | "title">[]): string[] {
  const out: string[] = [];
  const used = new Set<number>();
  parts.forEach((p, i) => {
    const n = i + 1;
    if (!(p.first >= 1 && p.first <= p.last && p.last <= pages)) {
      out.push(`Document ${n}: pages must run from 1 to ${pages}, first to last.`);
      return;
    }
    for (let x = p.first; x <= p.last; x++) {
      if (used.has(x)) {
        out.push(`Document ${n}: page ${x} is already in another document.`);
        break;
      }
      used.add(x);
    }
    if (p.title.trim().length < 2) out.push(`Document ${n}: give it a title.`);
  });
  if (parts.length === 0) out.push("A scan must hold at least one document.");
  return out;
}

/** Page numbers ("1-20 of 57") for a page of results. */
export function rangeLabel(offset: number, shown: number, total: number): string {
  if (total === 0 || shown === 0) return `0 of ${total}`;
  return `${offset + 1}-${offset + shown} of ${total}`;
}
