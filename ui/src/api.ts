// Typed client for the PolicyTrail API. No mock data: every field comes from the backend.

export interface Amount {
  text: string;
  kind: string;
}
export interface SchemeTag {
  scheme: string;
  first_in: string | null;
  first_here: boolean;
  also_in: string[];
}
export interface Item {
  para_no: number;
  quote: string;
  statement: string;
  source: "llm" | "extractive";
  citation: string;
  part: string;
  section: string | null;
  page_start: number;
  page_end: number;
  amounts: Amount[];
  schemes: SchemeTag[];
  score?: number | null;
  names_term?: boolean | null;
}
export interface Closest {
  para_no: number;
  score: number;
  text: string;
  citation: string;
}
export interface Removed {
  para_no: number | null;
  text: string;
  reason: string;
}
export interface SpeechResult {
  speech_id: string;
  label: string;
  date: string | null;
  status: "mention" | "no_mention";
  confidence: "High" | "Medium" | "Low";
  reason: string;
  items: Item[];
  generation_mode: string;
  closest: Closest[];
  audit: string[];
  near_misses?: Closest[];
  matched_terms: string[];
  removed: Removed[];
}
export interface Receipt {
  index_version: string;
  speech_pdf_sha256: Record<string, string>;
  models: Record<string, string | null>;
  prompt_versions: Record<string, string>;
  answer_mode: string;
  thresholds: Record<string, number>;
  code_commit: string;
  generated_at: string;
}
export interface Timeline {
  theme: string;
  canonical_theme: string;
  answer_mode: string;
  expanded_terms: string[];
  expansion_source: string;
  coverage: { speeches: number; with_mentions: number; line: string };
  speeches: SpeechResult[];
  disclaimer: string;
  index_version: string;
  receipt: Receipt;
  timings: { retrieval_s: number; total_s: number };
  llm_calls: number;
  cached: boolean;
}
export interface Paragraph {
  speech_id: string;
  label: string;
  date: string | null;
  para_no: number;
  part: string;
  section: string | null;
  text: string;
  page_start: number;
  page_end: number;
  citation: string;
  prev_para_no: number | null;
  next_para_no: number | null;
  schemes: string[];
  amounts: Amount[];
}
export type AnswerStatus = "ok" | "refused" | "refused_with_timeline" | "not_found" | "paragraph";
export interface Answer {
  status: AnswerStatus;
  label?: string;
  message?: string;
  plan?: { themes: string[]; mode: "single" | "compare" | "intersection"; source: string; focus?: string[] };
  timelines: Timeline[];
  intersection?: string[];
  paragraph?: Paragraph;
}
export interface SpeechInfo {
  speech_id: string;
  label: string;
  date: string | null;
  order: number;
  paragraphs: number | null;
  sha256: string | null;
}
export interface AtlasCell {
  status: "mention" | "no_mention";
  confidence: string;
  paragraphs: number;
  top: number[];
}
export interface Atlas {
  index_version?: string;
  error?: string;
  speeches: { speech_id: string; label: string; order: number }[];
  themes: { theme: string; cells: Record<string, AtlasCell> }[];
}

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public retryAfter?: number,
  ) {
    super(message);
  }
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(url, init);
  } catch {
    throw new ApiError("The PolicyTrail server could not be reached. Check that it is running, then try again.", 0);
  }
  if (!res.ok) {
    let detail = "";
    try {
      const body = await res.json();
      detail = body.message ?? (typeof body.detail === "string" ? body.detail : "");
    } catch {
      /* not JSON */
    }
    const retry = Number(res.headers.get("Retry-After")) || undefined;
    throw new ApiError(detail || `The server answered with an error (${res.status}).`, res.status, retry);
  }
  return res.json() as Promise<T>;
}

export interface SchemeRow {
  scheme: string;
  first_in: string;
  speeches: string[];
  paragraphs: Record<string, number[]>;
  total: number;
}
export interface YearHighlight {
  para_no: number;
  title: string;
  statement: string;
  quote: string;
  citation: string;
}
export interface YearSummary {
  speech_id: string;
  label: string;
  date: string | null;
  paragraphs: number;
  overview: string | null;
  highlights: YearHighlight[];
  outline: { section: string; paragraphs: number; first_para: number }[];
  sections_total: number;
  is_first: boolean;
  new_schemes: string[];
  schemes_named: number;
  top_figures: { amount: string; para_no: number; context: string }[];
  top_themes: { theme: string; paragraphs: number }[];
  prev: string | null;
  next: string | null;
  summary_model: string | null;
}

export interface CmpPriority { theme: string; statement: string; amount: string | null; quote: string; url: string }
export interface CmpYear { document?: string; url?: string; currency?: string; unit?: string; priorities: CmpPriority[]; [k: string]: unknown }
export interface CmpPeer { country: string; fiscal_year_note?: string; years: Record<string, CmpYear> }
export interface CmpIndiaSpeech { speech_id: string; label: string; mentions: number; items: { para_no: number; quote: string; citation: string; amounts: string[] }[] }
export interface CmpSeries { [year: string]: number | null }
export interface CmpCountry { iso3: string; gdp_usd_bn: CmpSeries; revenue: CmpSeries; expenditure: CmpSeries; balance: CmpSeries; debt: CmpSeries }
export interface Compare {
  fiscal: { source: Record<string, string>; countries: Record<string, CmpCountry> };
  themes: string[];
  india: Record<string, CmpIndiaSpeech[]>;
  peers: Record<string, CmpPeer | null>;
  observations: { id: string; text: string; source: string }[];
  coverage: { theme: string; india_speeches_with_mention: number; india_paragraphs: number; peer_priority_counts: Record<string, number> }[];
  disclaimer: string;
}

export interface CmpItem { quote: string; excerpt?: string; statement?: string | null; citation?: string; para_no?: number; translation?: string | null; doc?: string; loc?: string; url?: string; matched?: string[] }
export interface CmpPeriod { period: string; speech_id?: string; status: "mention" | "no_mention"; items: CmpItem[] }
export interface CmpCountryAnswer { country: string; unit: "speech" | "year"; periods: CmpPeriod[]; with_mention: number; total: number; missing?: boolean; coverage?: string; first?: string | null; last?: string | null }
export interface CompareAnswer {
  status: "ok" | "no_match" | "need_topic" | "several_topics" | "refused" | "refused_with_timeline" | "not_found" | "paragraph";
  query: string; message?: string; label?: string; theme?: string; expanded_terms?: string[];
  countries: CmpCountryAnswer[]; suggestions?: string[]; comparison?: string[]; summary?: string; note?: string; disclaimer?: string;
}

export const api = {
  compareFiscal: () => request<Compare>("/api/compare/fiscal"),
  compare: (q: string, mode: "auto" | "extractive" = "auto") =>
    request<CompareAnswer>("/api/compare", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ theme: q, mode }),
    }),
  year: (id: string) => request<YearSummary>(`/api/year/${id}`),
  schemes: () => request<{ schemes: SchemeRow[] }>("/api/schemes"),
  ask: (theme: string, mode: "auto" | "extractive", signal?: AbortSignal) =>
    request<Answer>("/api/timeline", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ theme, mode }),
      signal,
    }),
  paragraph: (speechId: string, paraNo: number) => request<Paragraph>(`/api/paragraph/${speechId}/${paraNo}`),
  atlas: () => request<Atlas>("/api/atlas"),
  themes: () => request<{ themes: { name: string; aliases: string[] }[] }>("/api/themes"),
  speeches: () => request<{ index_version: string; speeches: SpeechInfo[] }>("/api/speeches"),
  health: () => request<{ status: string; generation: string; index_version: string; speeches: number }>("/api/health"),
};

export const pdfUrl = (speechId: string, sha: string, page: number) => `/api/source/${speechId}/${sha}.pdf#page=${page}`;


