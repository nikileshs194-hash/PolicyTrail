import { useEffect, useMemo, useState } from "react";
import { Masthead } from "../components/Editorial";
import { Link, useNavigate } from "react-router-dom";
import { api, type Atlas } from "../api";
import { SHORT } from "../lib";

export default function AtlasPage() {
  const nav = useNavigate();
  const [atlas, setAtlas] = useState<Atlas | null>(null);
  const [err, setErr] = useState("");
  const [q, setQ] = useState("");
  const [sort, setSort] = useState<"az" | "cover" | "volume">("cover");
  useEffect(() => {
    document.title = "Theme atlas · PolicyTrail";
    api.atlas().then(setAtlas, (e) => setErr(e.message));
  }, []);

  const max = Math.max(1, ...(atlas?.themes ?? []).flatMap((t) => Object.values(t.cells).map((c) => c.paragraphs)));
  const rows = useMemo(() => {
    if (!atlas || atlas.error) return [];
    const score = (t: (typeof atlas.themes)[number]) => {
      const cells = Object.values(t.cells);
      return {
        cover: cells.filter((c) => c.status === "mention").length,
        volume: cells.reduce((a, c) => a + (c.status === "mention" ? c.paragraphs : 0), 0),
      };
    };
    const n = q.trim().toLowerCase();
    return atlas.themes
      .filter((t) => !n || t.theme.toLowerCase().includes(n))
      .map((t) => ({ t, ...score(t) }))
      .sort((a, b) =>
        sort === "az" ? a.t.theme.localeCompare(b.t.theme)
          : sort === "cover" ? b.cover - a.cover || b.volume - a.volume || a.t.theme.localeCompare(b.t.theme)
            : b.volume - a.volume || a.t.theme.localeCompare(b.t.theme));
  }, [atlas, q, sort]);
  return (
    <main id="main" className="page">
      <Masthead no="02" kicker="Theme atlas" title={<>Every theme, <em>every speech.</em></>}
        lede="The number is how many paragraphs matched; a dash means the speech does not cover the theme. Select a cell or a theme to open its full timeline." />
      {err && <p role="alert" className="banner alert" style={{ marginTop: 28 }}>{err}</p>}
      {atlas?.error && (
        <p role="status" className="banner" style={{ marginTop: 28 }}>
          The atlas has not been built on this server yet. Run <code>policytrail atlas</code>, or search a theme directly.
        </p>
      )}
      {!atlas && !err && <p className="note" style={{ marginTop: 28 }} role="status">Loading the atlas…</p>}
      {atlas && !atlas.error && (
        <>
          <div className="atlas-tools no-print">
            <label className="field">
              <span className="sr-only">Filter themes</span>
              <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Filter themes, e.g. rail" />
            </label>
            <div className="seg" role="radiogroup" aria-label="Sort themes">
              {([["cover", "Most speeches"], ["volume", "Most paragraphs"], ["az", "A to Z"]] as const).map(([k, label]) => (
                <button key={k} type="button" role="radio" aria-checked={sort === k} onClick={() => setSort(k)}>{label}</button>
              ))}
            </div>
            <span className="note" role="status">{rows.length} of {atlas.themes.length} themes</span>
          </div>
          <div className="heat">
            <table>
              <caption className="sr-only">Paragraphs matched per theme and speech</caption>
              <thead>
                <tr>
                  <th scope="col"><span className="sr-only">Theme</span></th>
                  {atlas.speeches.map((s) => (
                    <th key={s.speech_id} scope="col">{SHORT[s.speech_id] ?? s.label}</th>
                  ))}
                  <th scope="col" className="cov-h">Speeches</th>
                </tr>
              </thead>
              <tbody>
                {rows.map(({ t, cover }) => (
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
                    <td className="cov">
                      <span className="pips" aria-label={`${cover} of ${atlas.speeches.length} speeches`}>
                        {atlas.speeches.map((s, i) => <i key={s.speech_id} className={i < cover ? "on" : ""} />)}
                      </span>
                      {cover}/{atlas.speeches.length}
                    </td>
                  </tr>
                ))}
                {rows.length === 0 && (
                  <tr><td colSpan={atlas.speeches.length + 2} className="note" style={{ padding: 18 }}>No theme matches “{q}”. <Link to={`/ask?q=${encodeURIComponent(q)}`}>Search the speeches for it anyway</Link>.</td></tr>
                )}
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
