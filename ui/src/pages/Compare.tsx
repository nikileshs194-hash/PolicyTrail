import { FormEvent, useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api, type Compare as CompareData, type CompareAnswer, type CmpCountryAnswer, type CmpItem, type CmpPeriod } from "../api";
import { Masthead } from "../components/Editorial";
import { useApp } from "../ctx";

const COUNTRIES = ["India", "United States", "China", "Germany", "Japan"];
const YEARS = ["2020", "2021", "2022", "2023", "2024", "2025"];
const COLOR: Record<string, string> = {
  India: "var(--oxblood)", "United States": "var(--sage)", China: "var(--gold-text)", Germany: "var(--ink)", Japan: "#4a5fa8",
};
const DASH: Record<string, string> = { India: "", "United States": "7 4", China: "2 4", Germany: "11 4 2 4", Japan: "5 3 1 3" };
const INDICATORS = [
  { key: "revenue", label: "Revenue", hint: "General-government revenue, % of GDP" },
  { key: "expenditure", label: "Spending", hint: "General-government spending, % of GDP" },
  { key: "balance", label: "Balance", hint: "Overall balance, % of GDP (below zero is a deficit)" },
  { key: "debt", label: "Debt", hint: "Gross public debt, % of GDP" },
] as const;
type Ind = (typeof INDICATORS)[number]["key"];

function Chart({ data, ind }: { data: CompareData; ind: Ind }) {
  const W = 760, H = 330, L = 52, R = 112, T = 18, B = 34;
  const series = COUNTRIES.map((c) => ({ c, v: YEARS.map((y) => data.fiscal.countries[c]?.[ind]?.[y] ?? null) }));
  const all = series.flatMap((s) => s.v).filter((x): x is number => x !== null);
  let lo = Math.min(...all), hi = Math.max(...all);
  const pad = (hi - lo) * 0.08 || 1;
  lo -= pad; hi += pad;
  const x = (i: number) => L + (i * (W - L - R)) / (YEARS.length - 1);
  const y = (v: number) => T + ((hi - v) * (H - T - B)) / (hi - lo);
  const ticks = Array.from({ length: 5 }, (_, i) => lo + ((hi - lo) * i) / 4);
  // end labels: keep at least 16px apart so close lines do not print over each other
  const ends = series.map((s) => ({ c: s.c, y: (() => { const v = s.v[s.v.length - 1]; return v === null ? 0 : y(v); })() })).sort((a, b) => a.y - b.y);
  const labelY: Record<string, number> = {};
  ends.forEach((e, i) => { labelY[e.c] = i === 0 ? e.y : Math.max(e.y, labelY[ends[i - 1].c] + 16); });
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="cmp-chart" role="img"
      aria-label={`${INDICATORS.find((i) => i.key === ind)?.hint}, ${YEARS[0]} to ${YEARS[YEARS.length - 1]}, for ${COUNTRIES.join(", ")}. The data table below gives every value.`}>
      {ticks.map((t) => (
        <g key={t}>
          <line x1={L} x2={W - R} y1={y(t)} y2={y(t)} stroke="var(--line-soft)" />
          <text x={L - 8} y={y(t) + 4} textAnchor="end" className="cmp-tick">{t.toFixed(0)}</text>
        </g>
      ))}
      {YEARS.map((yr, i) => <text key={yr} x={x(i)} y={H - 10} textAnchor="middle" className="cmp-tick">{yr}{yr === "2025" ? "p" : ""}</text>)}
      {series.map(({ c, v }) => {
        const pts = v.map((val, i) => (val === null ? null : [x(i), y(val)] as const));
        const solid = pts.slice(0, 5).filter(Boolean).map((p) => p!.join(",")).join(" ");
        const proj = pts.slice(4).filter(Boolean).map((p) => p!.join(",")).join(" ");
        const last = pts[pts.length - 1];
        return (
          <g key={c} className={c === "India" ? "cmp-india" : ""}>
            <polyline points={solid} fill="none" stroke={COLOR[c]} strokeWidth={c === "India" ? 3.2 : 2} strokeDasharray={DASH[c]} />
            <polyline points={proj} fill="none" stroke={COLOR[c]} strokeWidth={c === "India" ? 3.2 : 2} strokeDasharray="1 5" strokeLinecap="round" />
            {pts.map((p, i) => p && <circle key={i} cx={p[0]} cy={p[1]} r={c === "India" ? 4 : 3} fill={COLOR[c]} />)}
            {last && <text x={last[0] + 8} y={labelY[c] + 4} className="cmp-end" fill={COLOR[c]}>{c === "United States" ? "US" : c}</text>}
          </g>
        );
      })}
    </svg>
  );
}

const TOPICS = ["Cyber security", "Nuclear energy", "Semiconductors", "Artificial Intelligence", "Defence", "Healthcare", "Agriculture", "Electric vehicles"];

const slug = (t: string) => t.toLowerCase().replace(/[^a-z0-9]+/g, "-");

/** Wrap each searched term in <mark>; the match is for reading only and changes no wording. */
function Mark({ text, terms }: { text: string; terms: string[] }) {
  const ts = [...new Set(terms.map((t) => t.trim()).filter((t) => t.length > 2))].sort((x, y) => y.length - x.length);
  if (!ts.length) return <>{text}</>;
  const re = new RegExp("(" + ts.map((t) => t.split(/\s+/).map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("[\\s-]?")).join("|") + ")", "gi");
  return <>{text.split(re).map((part, i) => (i % 2 ? <mark key={i}>{part}</mark> : <span key={i}>{part}</span>))}</>;
}

function Beads({ c }: { c: CmpCountryAnswer }) {
  return (
    <ol className="cmp-beads" aria-label={`${c.country}: ${c.with_mention} of ${c.total} ${c.unit === "speech" ? "speeches" : "budget years"} mention it`}>
      {c.periods.map((p) => (
        <li key={p.period} className={p.status === "mention" ? "on" : "off"}>
          <span className="dot" aria-hidden="true">{p.status === "mention" ? p.items.length : ""}</span>
          <span className="yr">{p.period.replace("Budget ", "")}</span>
          <span className="sr-only">{p.status === "mention" ? "mentioned" : "no mention"}</span>
        </li>
      ))}
    </ol>
  );
}

function Point({ i, c, p, terms, openCitation }: { i: CmpItem; c: CmpCountryAnswer; p: CmpPeriod; terms: string[]; openCitation: (r: { speechId: string; paraNo: number }) => void }) {
  return (
    <div className="cmp-point">
      <p className="cmp-quote">“<Mark text={i.excerpt ?? i.quote} terms={terms} />”</p>
      {i.translation && <p className="note">{i.translation}</p>}
      <p className="cmp-src">
        {c.country === "India" ? (
          <button type="button" className="cite" onClick={() => openCitation({ speechId: p.speech_id!, paraNo: i.para_no! })}>{i.citation}</button>
        ) : (
          <a href={i.url} target="_blank" rel="noopener noreferrer">{i.doc || "Source"}{i.loc ? ` · ${i.loc}` : ""}<span className="sr-only"> (opens in a new tab)</span></a>
        )}
      </p>
      {i.excerpt && i.quote !== i.excerpt && (
        <details className="cmp-full"><summary>Show the full paragraph</summary><p>{i.quote}</p></details>
      )}
    </div>
  );
}

export default function Compare() {
  const { openCitation } = useApp();
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "";
  const [text, setText] = useState(q);
  const [ans, setAns] = useState<CompareAnswer | null>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [fiscal, setFiscal] = useState<CompareData | null>(null);
  const [ind, setInd] = useState<Ind>("expenditure");
  const head = useRef<HTMLHeadingElement>(null);
  const ctl = useRef<AbortController | null>(null);

  useEffect(() => { document.title = q ? `${q}: India beside four other budgets · PolicyTrail` : "Compare India with other budgets · PolicyTrail"; }, [q]);
  useEffect(() => {
    setText(q);
    setAns(null); setErr("");
    if (!q) return;
    setBusy(true);
    api.compare(q).then((a) => { setAns(a); setBusy(false); setTimeout(() => head.current?.focus(), 50); },
      (e) => { setErr(e.message); setBusy(false); });
  }, [q]);
  const submit = (e: FormEvent) => { e.preventDefault(); const t = text.trim(); if (t) setParams({ q: t }); };
  const loadFiscal = (open: boolean) => { if (open && !fiscal) api.compareFiscal().then(setFiscal, () => undefined); };
  const indMeta = INDICATORS.find((i) => i.key === ind)!;
  void ctl;

  return (
    <main id="main" className="page">
      <Masthead no="04" kicker="Compare" title={<>Ask about a topic. <em>See India beside four other budgets.</em></>}
        lede="Type any topic or question. PolicyTrail shows what India's six Budget speeches say about it and what the US, China, Germany and Japan budget documents say, paragraph by paragraph. Where a budget does not mention it, it says so." />
      <form className="cmp-ask" onSubmit={submit} role="search">
        <label htmlFor="cmp-q" className="sr-only">Topic or question</label>
        <input id="cmp-q" type="search" value={text} maxLength={200} onChange={(e) => setText(e.target.value)}
          placeholder="For example: cyber security, nuclear energy, semiconductors" autoComplete="off" />
        <button className="btn" type="submit" disabled={busy || !text.trim()}>{busy ? "Comparing…" : "Compare"}</button>
      </form>
      <p className="cmp-topics">Try: {TOPICS.map((t) => <button key={t} type="button" className="chip" onClick={() => setParams({ q: t })}>{t}</button>)}</p>

      <div aria-live="polite">
        {busy && <p className="note" style={{ marginTop: 28 }} role="status">Reading India's six speeches and the other countries' documents…</p>}
        {err && <p role="alert" className="banner alert" style={{ marginTop: 28 }}>{err}</p>}
        {ans && (ans.status === "refused" || ans.status === "not_found" || ans.status === "paragraph" || ans.status === "need_topic") && (
          <p className="banner" style={{ marginTop: 28 }}>{ans.message || "That question cannot be answered here."}</p>
        )}
        {ans && ans.status === "several_topics" && (
          <div className="banner" style={{ marginTop: 28 }}>
            <p>{ans.message}</p>
            <p className="cmp-topics">Try: {ans.suggestions?.map((t) => <button key={t} type="button" className="chip" onClick={() => setParams({ q: t })}>{t}</button>)}</p>
          </div>
        )}
        {ans && ans.status === "no_match" && (
          <section className="cmp-sec"><h2 ref={head} tabIndex={-1}>No such topic found</h2><p className="lede">{ans.message}</p></section>
        )}
      </div>

      {ans && (ans.status === "ok" || ans.status === "refused_with_timeline") && (
        <section className="cmp-sec cmp-answer" aria-labelledby="cmp-h-ans">
          <p className="eyebrow">Comparison</p>
          <h2 id="cmp-h-ans" ref={head} tabIndex={-1}>{ans.theme}</h2>
          {ans.status === "refused_with_timeline" && <p className="banner">{ans.message}</p>}
          {ans.note && <p className="banner">{ans.note}</p>}
          {ans.summary && <p className="cmp-lead">{ans.summary}</p>}

          <div className="cmp-glance-wrap">
            <table className="cmp-glance">
              <caption className="sr-only">Which budgets mention {ans.theme}</caption>
              <thead>
                <tr><th scope="col">Budget</th><th scope="col">Mentions</th><th scope="col">By year</th><th scope="col">First to latest</th></tr>
              </thead>
              <tbody>
                {ans.countries.map((c) => (
                  <tr key={c.country} className={c.with_mention ? "has" : "none"}>
                    <th scope="row"><a href={`#cmp-${slug(c.country)}`}>{c.country}</a></th>
                    <td>{c.missing ? "n/a" : <><strong>{c.with_mention}</strong> of {c.total} {c.unit === "speech" ? "speeches" : "years"}</>}</td>
                    <td>{!c.missing && <Beads c={c} />}</td>
                    <td className="when">{c.first ? (c.first === c.last ? c.first : `${c.first} to ${c.last}`) : "No mention"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {ans.expanded_terms && (
            <p className="note cmp-terms">Other countries were searched for: {ans.expanded_terms.slice(0, 6).map((t) => <span key={t} className="term">{t}</span>)}</p>
          )}

          <div className="cmp-grid">
            {ans.countries.map((c) => (
              <article key={c.country} id={`cmp-${slug(c.country)}`} className={`cmp-card ${c.with_mention ? "" : "empty"}`} aria-labelledby={`h-${slug(c.country)}`}>
                <header>
                  <h3 id={`h-${slug(c.country)}`}>{c.country}</h3>
                  {!c.missing && <span className={`badge ${c.with_mention ? "on" : "off"}`}>{c.with_mention ? `${c.with_mention} of ${c.total}` : "No mention"}</span>}
                </header>
                {c.missing && <p className="note">No documents loaded for {c.country} yet.</p>}
                {!c.missing && c.with_mention === 0 && (
                  <p className="cmp-none">Nothing on this topic was found in the {c.total} {c.unit === "speech" ? "speeches" : "budget years"} we hold for {c.country}.</p>
                )}
                <ol className="cmp-periods">
                  {c.periods.filter((p) => p.status === "mention").map((p) => (
                    <li key={p.period}>
                      <span className="when-chip">{p.period}</span>
                      <div className="cmp-body">
                        {[p.items[0]].map((i, k) => <Point key={k} i={i} c={c} p={p} terms={ans.expanded_terms ?? []} openCitation={openCitation} />)}
                        {p.items.length > 1 && (
                          <details className="cmp-more">
                            <summary>{p.items.length - 1} more {p.items.length - 1 === 1 ? "paragraph" : "paragraphs"} from this {c.unit === "speech" ? "speech" : "year"}</summary>
                            {p.items.slice(1).map((i, k) => <Point key={k} i={i} c={c} p={p} terms={ans.expanded_terms ?? []} openCitation={openCitation} />)}
                          </details>
                        )}
                      </div>
                    </li>
                  ))}
                </ol>
                {c.with_mention > 0 && c.periods.some((p) => p.status === "no_mention") && (
                  <p className="cmp-nomention"><strong>No mention:</strong> {c.periods.filter((p) => p.status === "no_mention").map((p) => p.period).join(", ")}</p>
                )}
                {c.coverage && (
                  <details className="cmp-cov"><summary>Documents searched</summary><p>{c.coverage}</p></details>
                )}
              </article>
            ))}
          </div>
          <p className="note" role="note">{ans.disclaimer}</p>
          <p className="no-print"><button type="button" className="btn ghost small" onClick={() => window.print()}>Print or save as PDF</button></p>
        </section>
      )}

      <section className="cmp-sec">
        <details className="cmp-table" onToggle={(e) => loadFiscal((e.target as HTMLDetailsElement).open)}>
          <summary>Fiscal numbers for context (2020 to 2025)</summary>
          {!fiscal && <p className="note">Loading…</p>}
          {fiscal && (
            <>
              <div className="atlas-tools">
                <div className="seg" role="radiogroup" aria-label="Indicator">
                  {INDICATORS.map((i) => <button key={i.key} type="button" role="radio" aria-checked={ind === i.key} onClick={() => setInd(i.key)}>{i.label}</button>)}
                </div>
                <span className="note">{indMeta.hint}</span>
              </div>
              <Chart data={fiscal} ind={ind} />
              <p className="note">Source: {fiscal.fiscal.source.fiscal} "p" marks a projection.</p>
            </>
          )}
        </details>
      </section>
    </main>
  );
}
