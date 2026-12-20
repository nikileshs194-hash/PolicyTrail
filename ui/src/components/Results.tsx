import { useMemo, useState } from "react";
import type { Item, SpeechResult, Timeline } from "../api";
import { useApp } from "../ctx";
import { fmtDate, SHORT } from "../lib";
import { IconDash } from "./Icons";
import { SpeechStrip } from "./Editorial";

const conf = (c: string) => (c === "High" ? "High confidence" : c === "Medium" ? "Medium confidence" : "Low confidence, check the paragraph");

function Cite({ item, speechId }: { item: Item; speechId: string }) {
  const { openCitation } = useApp();
  return (
    <button
      type="button"
      className="cite"
      onClick={() => openCitation({ speechId, paraNo: item.para_no, quote: item.quote })}
      aria-label={`Open ${item.citation} in full`}
    >
      {item.citation}
    </button>
  );
}

function ItemView({ item, speechId }: { item: Item; speechId: string }) {
  return (
    <li className={`item ${item.source === "llm" ? "ai" : "quote"}`}>
      <span className="src">{item.source === "llm" ? "Summary, AI-written and checked against the quote" : "The speech’s own words"}</span>
      <p className="statement">{item.statement}</p>
      {item.source === "llm" && item.quote && <blockquote>{item.quote}</blockquote>}
      <div className="row">
        <Cite item={item} speechId={speechId} />
        {item.part && <span className="tag">{item.part}</span>}
        {item.section && <span className="tag">{item.section}</span>}
        {item.amounts.slice(0, 4).map((a, i) => (
          <span key={i} className="tag" title={`An amount stated in this paragraph (${a.kind})`}>
            {a.text}
          </span>
        ))}
        {item.schemes.map((s) => (
          <span key={s.scheme} className="tag" title={s.also_in.length ? `Also mentioned in ${s.also_in.map((x) => SHORT[x] ?? x).join(", ")}` : undefined}>
            {s.scheme}
            {s.first_here ? " · first mentioned here" : s.first_in ? ` · first in ${SHORT[s.first_in] ?? s.first_in}` : ""}
          </span>
        ))}
      </div>
    </li>
  );
}

export function SpeechCard({ s, index }: { s: SpeechResult; index: number }) {
  const { openCitation } = useApp();
  const none = s.status === "no_mention";
  return (
    <article id={`card-${s.speech_id}`} className={`speech ${none ? "none" : ""} ${s.confidence === "Low" ? "low" : ""}`} style={{ ["--i" as string]: index }} aria-labelledby={`sp-${s.speech_id}`}>
      <span className="bead" aria-hidden="true" />
      <header>
        <div>
          <h3 id={`sp-${s.speech_id}`} tabIndex={-1}>{SHORT[s.speech_id] ?? s.label}</h3>
          <span className="date">{s.date ? `Presented ${fmtDate(s.date)}` : s.label}</span>
        </div>
        {(none || s.confidence === "Low") && (
          <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
            {none && (
              <span className="status none">
                <IconDash />
                No mention
              </span>
            )}
            {s.confidence === "Low" && <span className="conf">{conf(s.confidence)}</span>}
          </div>
        )}
      </header>

      {none ? (
        <p className="note" style={{ marginTop: 14, maxWidth: "62ch" }}>
          This speech does not cover this theme. {s.reason ? s.reason.replace(/\.$/, "") + "." : ""}
        </p>
      ) : (
        <ul className="items">
          {s.items.map((it) => (
            <ItemView key={`${it.para_no}-${it.citation}`} item={it} speechId={s.speech_id} />
          ))}
        </ul>
      )}

      {none && (
        <details className="why">
          <summary>Why no mention? See the closest paragraphs</summary>
          <div className="close">
            {none && s.closest.length === 0 && <p className="note">Nothing in this speech came close to the theme.</p>}
            {s.closest.map((c) => (
              <div key={c.para_no}>
                <blockquote>{c.text.replace(/\s+/g, " ").slice(0, 320)}{c.text.length > 320 ? "…" : ""}</blockquote>
                <div className="row" style={{ marginTop: 8, display: "flex", gap: 10, alignItems: "center" }}>
                  <button type="button" className="cite" onClick={() => openCitation({ speechId: s.speech_id, paraNo: c.para_no })}>
                    {c.citation}
                  </button>
                  <span className="score">relevance score {c.score}</span>
                </div>
              </div>
            ))}
            {s.matched_terms.length > 0 && <p className="note">Search words found: {s.matched_terms.join(", ")}.</p>}
            {s.audit.map((a, i) => (
              <p key={i} className="audit-note">{a}</p>
            ))}
            {s.removed.map((r, i) => (
              <p key={i} className="removed">
                A generated sentence was removed ({r.reason}){r.para_no ? ` for Para ${r.para_no}` : ""}.
              </p>
            ))}
          </div>
        </details>
      )}
    </article>
  );
}

export function TimelineView({ t, one, focus }: { t: Timeline; one?: boolean; focus?: string[] }) {
  const [speech, setSpeech] = useState("all");
  const [showAll, setShowAll] = useState(false);
  const focused = !showAll && !!focus && focus.length > 0;
  const [part, setPart] = useState("all");
  const parts = useMemo(() => {
    const set = new Set<string>();
    t.speeches.forEach((s) => s.items.forEach((i) => i.part && set.add(i.part)));
    return [...set].sort();
  }, [t]);

  const shown = t.speeches
    .filter((s) => !focused || focus!.includes(s.speech_id))
    .filter((s) => speech === "all" || s.speech_id === speech)
    .map((s) => (part === "all" ? s : { ...s, items: s.items.filter((i) => i.part === part) }))
    .filter((s) => part === "all" || s.items.length > 0);

  return (
    <section aria-label={`Timeline for ${t.canonical_theme}`}>
      {!one && <h2 style={{ fontSize: "2rem", marginTop: 40 }}>{t.canonical_theme}</h2>}
      <p className="coverage">{t.coverage.line}</p>
      <SpeechStrip speeches={t.speeches} />
      {focus && focus.length > 0 && (
        <p className="focus-note no-print" role="status">
          {focused
            ? <>Showing {focus.map((x) => SHORT[x] ?? x).join(" and ")} only, as you asked. <button type="button" className="linklike" onClick={() => setShowAll(true)}>Show all six speeches</button></>
            : <>Showing all six speeches. <button type="button" className="linklike" onClick={() => setShowAll(false)}>Back to {focus.map((x) => SHORT[x] ?? x).join(" and ")}</button></>}
        </p>
      )}
      {t.expanded_terms.length > 0 && (
        <p className="terms" style={{ marginTop: 10 }}>
          <span>Also searched for:</span>
          {t.expanded_terms.slice(0, 14).map((x) => (
            <span key={x} className="t">{x}</span>
          ))}
        </p>
      )}
      <div className="toolbar no-print">
        <div className="filter">
          <label htmlFor={`fs-${t.canonical_theme}`}>Speech</label>
          <select id={`fs-${t.canonical_theme}`} value={speech} onChange={(e) => setSpeech(e.target.value)}>
            <option value="all">All six</option>
            {t.speeches.map((s) => (
              <option key={s.speech_id} value={s.speech_id}>{SHORT[s.speech_id] ?? s.label}</option>
            ))}
          </select>
          {parts.length > 1 && (
            <>
              <label htmlFor={`fp-${t.canonical_theme}`}>Part</label>
              <select id={`fp-${t.canonical_theme}`} value={part} onChange={(e) => setPart(e.target.value)}>
                <option value="all">Any part</option>
                {parts.map((p) => (
                  <option key={p} value={p}>{p}</option>
                ))}
              </select>
            </>
          )}
        </div>
      </div>
      <div className="thread">
        {shown.map((s, i) => (
          <SpeechCard key={s.speech_id} s={s} index={i} />
        ))}
        {shown.length === 0 && <p className="note">Nothing matches these filters.</p>}
      </div>
    </section>
  );
}

export function CompareTable({ timelines, intersection }: { timelines: Timeline[]; intersection?: string[] }) {
  const { openCitation } = useApp();
  const speeches = timelines[0]?.speeches ?? [];
  return (
    <>
      {intersection && (
        <div className="banner" style={{ marginTop: 28 }}>
          <div>
            <strong>Where the speeches mention all of these themes together: </strong>
            {intersection.length ? intersection.map((x) => SHORT[x] ?? x).join(", ") : "no speech covers every theme."}
          </div>
        </div>
      )}
      <div className="compare">
        <table>
          <caption className="sr-only">Side-by-side comparison of themes by speech</caption>
          <thead>
            <tr>
              <th scope="col"><span className="sr-only">Speech</span></th>
              {timelines.map((t) => (
                <th key={t.canonical_theme} scope="col">{t.canonical_theme}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {speeches.map((sp, i) => (
              <tr key={sp.speech_id}>
                <th scope="row">{SHORT[sp.speech_id]}</th>
                {timelines.map((t) => {
                  const s = t.speeches[i];
                  return (
                    <td key={t.canonical_theme}>
                      {s.status === "no_mention" ? (
                        <span className="status none"><IconDash />No mention</span>
                      ) : (
                        <div className="cell-items">
                          {s.items.slice(0, 3).map((it) => (
                            <div key={it.para_no}>
                              <p style={{ margin: 0, fontSize: "0.95rem" }}>{it.statement}</p>
                              <button type="button" className="cite" onClick={() => openCitation({ speechId: s.speech_id, paraNo: it.para_no, quote: it.quote })}>
                                {it.citation}
                              </button>
                            </div>
                          ))}
                          {s.items.length > 3 && <span className="note">and {s.items.length - 3} more in the full timeline</span>}
                        </div>
                      )}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
