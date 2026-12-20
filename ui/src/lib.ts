import type { Timeline } from "./api";

export const SHORT: Record<string, string> = {
  "2022-23": "2022–23",
  "2023-24": "2023–24",
  "2024-25-interim": "Interim 2024–25",
  "2024-25": "2024–25",
  "2025-26": "2025–26",
  "2026-27": "2026–27",
};

export const fmtDate = (iso: string | null) =>
  iso ? new Date(iso + "T00:00:00").toLocaleDateString("en-IN", { day: "numeric", month: "long", year: "numeric" }) : "";

export const prefersReducedMotion = () =>
  typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

export function hasWebGL(): boolean {
  try {
    const c = document.createElement("canvas");
    return !!(c.getContext("webgl2") || c.getContext("webgl"));
  } catch {
    return false;
  }
}

/** Split text around the quote so the quoted sentence can be highlighted inside its paragraph. */
export function splitAroundQuote(text: string, quote: string): [string, string, string] | null {
  const squash = (s: string) => s.replace(/\s+/g, " ");
  const flat = squash(text);
  const q = squash(quote).replace(/^[“"]|[”"]$/g, "");
  const i = flat.indexOf(q);
  if (i < 0) return null;
  return [flat.slice(0, i), flat.slice(i, i + q.length), flat.slice(i + q.length)];
}

export function timelineMarkdown(t: Timeline): string {
  const lines = [`# ${t.canonical_theme} across the Union Budget speeches`, "", t.coverage.line, ""];
  for (const s of t.speeches) {
    lines.push(`## ${s.label}${s.date ? ` (${fmtDate(s.date)})` : ""}`);
    if (s.status === "no_mention") {
      lines.push(`**No mention.** ${s.reason}.`, "");
      for (const c of s.closest) lines.push(`- Closest: ${c.citation} (score ${c.score}): ${c.text.replace(/\s+/g, " ").slice(0, 180)}`);
    } else {
      for (const it of s.items) {
        lines.push(`- ${it.statement} ${it.citation}`);
        if (it.source === "llm") lines.push(`  > ${it.quote}`);
      }
    }
    lines.push("");
  }
  const r = t.receipt;
  lines.push("---", "", `> ${t.disclaimer}`, "", "### How this answer was made", "",
    `- Index: ${r.index_version}`, `- Mode: ${r.answer_mode}`, `- Search terms: ${t.expanded_terms.join(", ")}`,
    `- Thresholds: ${JSON.stringify(r.thresholds)}`, `- Generated: ${r.generated_at}`, `- Code: ${r.code_commit}`, "");
  return lines.join("\n");
}

export function download(name: string, text: string, type = "text/markdown") {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}

export const slug = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/(^-|-$)/g, "");

const csvCell = (v: unknown) => `"${String(v ?? "").replace(/"/g, '""').replace(/\s+/g, " ")}"`;

/** One row per cited paragraph (or per "No mention"), for spreadsheets. */
export function timelineCsv(ts: Timeline[]): string {
  const rows = [["theme", "speech", "status", "paragraph", "citation", "statement", "quote", "section", "amounts", "relevance_score"]];
  for (const t of ts) {
    for (const s of t.speeches) {
      if (s.status === "no_mention" || s.items.length === 0) {
        rows.push([t.canonical_theme, s.label, "no mention", "", "", "", "", "", "", ""]);
        continue;
      }
      for (const it of s.items) {
        rows.push([t.canonical_theme, s.label, "mention", String(it.para_no), it.citation, it.statement, it.quote,
          it.section ?? "", it.amounts.map((a) => a.text).join("; "), it.score == null ? "" : String(it.score)]);
      }
    }
  }
  return "\ufeff" + rows.map((r) => r.map(csvCell).join(",")).join("\r\n");
}

/** "₹ 1.5 lakh crore" -> 1.5e5 (in ₹ crore). Returns null when the unit is not stated. */
export function crores(text: string): number | null {
  const m = text.replace(/,/g, "").match(/(\d+(?:\.\d+)?)\s*(lakh crore|crore|lakh)?/i);
  if (!m || !m[2]) return null;
  const n = parseFloat(m[1]);
  const u = m[2].toLowerCase();
  return u === "lakh crore" ? n * 100000 : u === "crore" ? n : n / 100;
}
