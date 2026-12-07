import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, type Atlas } from "../api";
import { SHORT } from "../lib";

export default function AtlasPage() {
  const nav = useNavigate();
  const [atlas, setAtlas] = useState<Atlas | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => {
    document.title = "Theme atlas · PolicyTrail";
    api.atlas().then(setAtlas, (e) => setErr(e.message));
  }, []);

  const max = Math.max(1, ...(atlas?.themes ?? []).flatMap((t) => Object.values(t.cells).map((c) => c.paragraphs)));
  return (
    <main id="main" className="page">
      <div className="page-head">
        <h1>Theme atlas</h1>
        <p>Every theme against every speech. The number is how many paragraphs matched; a dash means the speech does not cover the theme. Select a cell to open that theme’s full timeline.</p>
      </div>
      {err && <p role="alert" className="banner alert" style={{ marginTop: 28 }}>{err}</p>}
      {atlas?.error && (
        <p role="status" className="banner" style={{ marginTop: 28 }}>
          The atlas has not been built on this server yet. Run <code>policytrail atlas</code>, or search a theme directly.
        </p>
      )}
      {!atlas && !err && <p className="note" style={{ marginTop: 28 }} role="status">Loading the atlas…</p>}
      {atlas && !atlas.error && (
        <>
          <div className="heat">
            <table>
              <caption className="sr-only">Paragraphs matched per theme and speech</caption>
              <thead>
                <tr>
                  <th scope="col"><span className="sr-only">Theme</span></th>
                  {atlas.speeches.map((s) => (
                    <th key={s.speech_id} scope="col">{SHORT[s.speech_id] ?? s.label}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {atlas.themes.map((t) => (
                  <tr key={t.theme}>
                    <th scope="row" className="row">
                      <Link to={`/ask?q=${encodeURIComponent(t.theme)}`}>{t.theme}</Link>
                    </th>
                    {atlas.speeches.map((s) => {
                      const c = t.cells[s.speech_id];
                      const has = c?.status === "mention";
                      return (
                        <td key={s.speech_id}>
                          <button
                            type="button"
                            className={`cell ${has ? "has" : ""}`}
                            style={{ ["--k" as string]: has ? Math.min(1, c.paragraphs / max) : 0 }}
                            onClick={() => nav(`/ask?q=${encodeURIComponent(t.theme)}`)}
                            aria-label={`${t.theme}, ${SHORT[s.speech_id]}: ${has ? `${c.paragraphs} ${c.paragraphs === 1 ? "paragraph" : "paragraphs"}` : "no mention"}. Open timeline.`}
                          >
                            {has ? c.paragraphs : "–"}
                          </button>
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="legend">
            <span><i style={{ background: "color-mix(in srgb, var(--sage) 90%, var(--card))" }} />Many paragraphs</span>
            <span><i style={{ background: "color-mix(in srgb, var(--sage) 25%, var(--card))" }} />Few paragraphs</span>
            <span><i style={{ background: "var(--stone-wash)" }} />– No mention</span>
          </div>
          <p className="note" style={{ marginTop: 14 }}>Index version {atlas.index_version}. Counts show how much of a speech is about a theme, not how important it was.</p>
        </>
      )}
    </main>
  );
}
