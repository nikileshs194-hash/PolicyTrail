import { useEffect, useMemo, useState } from "react";
import { api, type SchemeRow } from "../api";
import { Masthead } from "../components/Editorial";
import { useApp } from "../ctx";
import { SHORT } from "../lib";

const ORDER = ["2022-23", "2023-24", "2024-25-interim", "2024-25", "2025-26", "2026-27"];

export default function Schemes() {
  const { openCitation } = useApp();
  const [rows, setRows] = useState<SchemeRow[] | null>(null);
  const [err, setErr] = useState("");
  const [q, setQ] = useState("");
  const [only, setOnly] = useState<"all" | "new" | "all6">("all");
  const [open, setOpen] = useState("");
  useEffect(() => {
    document.title = "Schemes across the speeches · PolicyTrail";
    api.schemes().then((r) => setRows(r.schemes), (e) => setErr(e.message));
  }, []);
  const shown = useMemo(() => {
    const n = q.trim().toLowerCase();
    return (rows ?? [])
      .filter((r) => !n || r.scheme.toLowerCase().includes(n))
      .filter((r) => only === "all" || (only === "all6" ? r.speeches.length === 6 : r.first_in !== ORDER[0]));
  }, [rows, q, only]);
  return (
    <main id="main" className="page">
      <Masthead no="03" kicker="Scheme map" title={<>Schemes, <em>speech by speech.</em></>}
        lede="Every named scheme or mission found in the speeches, and the speeches that name it. Select a dot to open the paragraph. A scheme counts as named when its name appears in the paragraph; this says nothing about whether it was delivered." />
      {err && <p role="alert" className="banner alert" style={{ marginTop: 28 }}>{err}</p>}
      {!rows && !err && <p className="note" style={{ marginTop: 28 }} role="status">Loading the scheme map…</p>}
      {rows && (
        <>
          <div className="atlas-tools no-print">
            <label className="field">
              <span className="sr-only">Filter schemes</span>
              <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Filter schemes" />
            </label>
            <div className="seg" role="radiogroup" aria-label="Show">
              {([["all", "All"], ["all6", "In all six"], ["new", "Not in 2022–23"]] as const).map(([k, l]) => (
                <button key={k} type="button" role="radio" aria-checked={only === k} onClick={() => setOnly(k)}>{l}</button>
              ))}
            </div>
            <span className="note" role="status">{shown.length} of {rows.length} schemes</span>
          </div>
          <div className="scheme-head" aria-hidden="true">
            <span />
            {ORDER.map((s) => <span key={s}>{SHORT[s]}</span>)}
          </div>
          <ul className="scheme-list">
            {shown.map((r) => (
              <li key={r.scheme}>
                <div className="scheme-row">
                  <button type="button" className="scheme-name" aria-expanded={open === r.scheme} onClick={() => setOpen(open === r.scheme ? "" : r.scheme)}>
                    {r.scheme}
                  </button>
                  {ORDER.map((s) => {
                    const ps = r.paragraphs[s];
                    return ps ? (
                      <button key={s} type="button" className="dot on" title={`${SHORT[s]}: ${ps.length} paragraph${ps.length === 1 ? "" : "s"}`}
                        aria-label={`${r.scheme} in ${SHORT[s]}, ${ps.length} paragraphs. Open Para ${ps[0]}`}
                        onClick={() => openCitation({ speechId: s, paraNo: ps[0] })}>{ps.length}</button>
                    ) : (
                      <span key={s} className="dot" aria-label={`${r.scheme} not named in ${SHORT[s]}`} />
                    );
                  })}
                </div>
                {open === r.scheme && (
                  <p className="note scheme-more">
                    First named in {SHORT[r.first_in]}. Paragraphs:{" "}
                    {r.speeches.map((s, i) => (
                      <span key={s}>
                        {i > 0 && " · "}{SHORT[s]}:{" "}
                        {r.paragraphs[s].slice(0, 6).map((n, k) => (
                          <button key={n} type="button" className="cite" onClick={() => openCitation({ speechId: s, paraNo: n })}>{k > 0 ? "" : ""}Para {n}</button>
                        ))}
                      </span>
                    ))}
                  </p>
                )}
              </li>
            ))}
          </ul>
          {shown.length === 0 && <p className="note">No scheme matches.</p>}
        </>
      )}
    </main>
  );
}
