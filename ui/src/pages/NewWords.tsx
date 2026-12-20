import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, type NewTerm } from "../api";
import { Masthead } from "../components/Editorial";
import { useApp } from "../ctx";
import { SHORT } from "../lib";

const ORDER = ["2022-23", "2023-24", "2024-25-interim", "2024-25", "2025-26", "2026-27"];

export default function NewWords() {
  const { openCitation } = useApp();
  const [terms, setTerms] = useState<Record<string, NewTerm[]> | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => {
    document.title = "Words used in only one speech · PolicyTrail";
    api.newTerms().then((r) => setTerms(r.terms), (e) => setErr(e.message));
  }, []);
  return (
    <main id="main" className="page">
      <Masthead no="04" kicker="Topic discovery" title={<>Words that <em>appear once.</em></>}
        lede="For each speech, the words it uses at least twice that none of the other five speeches use at all. They hint at topics a speech raised for the first time, or phrasing it alone used. Select a word to search it across all six speeches." />
      {err && <p role="alert" className="banner alert" style={{ marginTop: 28 }}>{err}</p>}
      {!terms && !err && <p className="note" style={{ marginTop: 28 }} role="status">Counting words…</p>}
      {terms && (
        <div className="newwords">
          {ORDER.map((s) => (
            <section key={s} aria-labelledby={`nw-${s}`}>
              <h2 id={`nw-${s}`}>{SHORT[s]}</h2>
              {(terms[s] ?? []).length === 0 ? (
                <p className="note">No word is used twice here and nowhere else.</p>
              ) : (
                <ul>
                  {terms[s].map((t) => (
                    <li key={t.term}>
                      <Link to={`/ask?q=${encodeURIComponent(t.term)}`} className="chip">{t.term}</Link>
                      <button type="button" className="cite" title={`${t.paragraphs} paragraph${t.paragraphs === 1 ? "" : "s"} use this word`}
                        onClick={() => openCitation({ speechId: s, paraNo: t.example_para })}>Para {t.example_para}</button>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          ))}
        </div>
      )}
      <p className="note" style={{ marginTop: 28 }}>This is a plain word count, not a judgement of importance. Some words are about phrasing, not policy.</p>
    </main>
  );
}
