import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, ApiError, type YearSummary } from "../api";
import { Masthead } from "../components/Editorial";
import { useApp } from "../ctx";
import { fmtDate, SHORT } from "../lib";

export default function Year() {
  const { id = "" } = useParams();
  const { openCitation } = useApp();
  const [d, setD] = useState<YearSummary | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => {
    setD(null);
    setErr("");
    api.year(id).then(setD, (e) => setErr(e instanceof ApiError ? e.message : "Could not load this summary."));
  }, [id]);
  useEffect(() => {
    document.title = `${SHORT[id] ?? id} summary · PolicyTrail`;
  }, [id]);

  if (err) {
    return (
      <main id="main" className="page">
        <p role="alert" className="banner alert" style={{ marginTop: 40 }}>{err}</p>
        <p style={{ marginTop: 20 }}><Link className="btn ghost" to="/">Back to the start</Link></p>
      </main>
    );
  }
  if (!d) {
    return (
      <main id="main" className="page" aria-busy="true">
        <p className="note" style={{ marginTop: 40 }} role="status">Loading the {SHORT[id] ?? id} summary…</p>
      </main>
    );
  }
  const maxSec = Math.max(1, ...d.outline.map((o) => o.paragraphs));
  return (
    <main id="main" className="page year">
      <Masthead
        no={SHORT[d.speech_id]?.slice(-2) ?? "··"}
        kicker={d.speech_id === "2024-25-interim" ? "Interim Budget summary" : "Union Budget summary"}
        title={<>{SHORT[d.speech_id] ?? d.label}, <em>at a glance.</em></>}
        lede={`${d.date ? `Presented ${fmtDate(d.date)}. ` : ""}${d.paragraphs} numbered paragraphs. Every highlight below is tied to a paragraph and a quote from the speech.`}
      />

      {d.overview && (
        <section className="year-block" aria-labelledby="y-over">
          <h2 id="y-over">In short</h2>
          <p className="year-overview">{d.overview}</p>
        </section>
      )}

      {d.highlights.length > 0 && (
        <section className="year-block" aria-labelledby="y-high">
          <h2 id="y-high">Major highlights</h2>
          <ol className="highlights">
            {d.highlights.map((h, i) => (
              <li key={h.para_no}>
                <span className="hn" aria-hidden="true">{String(i + 1).padStart(2, "0")}</span>
                <div>
                  <h3>{h.title}</h3>
                  <p className="statement">{h.statement}</p>
                  <blockquote>{h.quote}</blockquote>
                  <button type="button" className="cite" onClick={() => openCitation({ speechId: d.speech_id, paraNo: h.para_no, quote: h.quote })}>
                    {h.citation}
                  </button>
                </div>
              </li>
            ))}
          </ol>
          <p className="note">
            Highlights are picked from the paragraphs most likely to hold announcements, written by an AI model, and kept only if the
            quote is word for word in the speech and every number appears in that paragraph. It is a selection, not the whole speech
            and not an official summary.
          </p>
        </section>
      )}

      <div className="year-grid">
        {d.top_themes.length > 0 && (
          <section className="year-block" aria-labelledby="y-themes">
            <h2 id="y-themes">Curated themes it covers</h2>
            <p className="chips theme-links">
              {d.top_themes.map((t) => (
                <Link key={t.theme} className="chip-s" to={`/ask?q=${encodeURIComponent(t.theme)}`}>{t.theme}</Link>
              ))}
            </p>
            <p className="note">Themes from the curated list that this speech mentions. Select one to follow it across all six speeches.</p>
          </section>
        )}

        {d.outline.length > 0 && (
          <section className="year-block" aria-labelledby="y-outline">
            <h2 id="y-outline">Where the speech spends its words</h2>
            <ul className="mini-bars">
              {d.outline.map((o) => (
                <li key={o.section}>
                  <button type="button" className="linklike" onClick={() => openCitation({ speechId: d.speech_id, paraNo: o.first_para })}>{o.section}</button>
                  <span className="track" aria-hidden="true"><span style={{ width: `${(o.paragraphs / maxSec) * 100}%` }} /></span>
                  <span className="n">{o.paragraphs}</span>
                </li>
              ))}
            </ul>
            <p className="note">The 10 longest of {d.sections_total} sections, by number of paragraphs.</p>
          </section>
        )}
      </div>

      {d.top_figures.length > 0 && (
        <section className="year-block" aria-labelledby="y-fig">
          <h2 id="y-fig">Biggest rupee figures quoted</h2>
          <ul className="figs">
            {d.top_figures.map((f) => (
              <li key={f.para_no}>
                <strong>{f.amount}</strong>
                <span>{f.context}</span>
                <button type="button" className="cite" onClick={() => openCitation({ speechId: d.speech_id, paraNo: f.para_no })}>Para {f.para_no}</button>
              </li>
            ))}
          </ul>
          <p className="note">Copied as written. A large figure can be a past total or a forecast, not a new allocation; read the sentence around it.</p>
        </section>
      )}

      <section className="year-block" aria-labelledby="y-sch">
        <h2 id="y-sch">Schemes</h2>
        <p>{d.schemes_named} named schemes or missions appear in this speech.</p>
        {!d.is_first && d.new_schemes.length > 0 && (
          <>
            <p className="note" style={{ marginTop: 10 }}>First named here, among these six speeches:</p>
            <p className="chips">{d.new_schemes.map((s) => <span key={s} className="chip-s new">{s}</span>)}</p>
          </>
        )}
        <p style={{ marginTop: 12 }}><Link to="/schemes">Open the scheme map</Link></p>
      </section>

      <nav className="year-nav no-print" aria-label="Other speeches">
        {d.prev ? <Link className="btn ghost" to={`/year/${d.prev}`}>← {SHORT[d.prev]}</Link> : <span />}
        <Link className="btn" to="/ask">Search a theme across all years</Link>
        {d.next ? <Link className="btn ghost" to={`/year/${d.next}`}>{SHORT[d.next]} →</Link> : <span />}
      </nav>
      <p className="disclaimer-bar" role="note">PolicyTrail reports only what the Union Budget speeches say, with the paragraph cited. It does not judge or advise.</p>
    </main>
  );
}
