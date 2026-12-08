import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Masthead } from "../components/Editorial";
import { SHORT } from "../lib";

interface Ablation { variant: string; speeches_hit: string; recall_at_8: number; vs_previous: string }
interface Retrieval {
  generated_at: string;
  gold: { themes: number; speeches: number; pairs: number; mention: number; no_mention: number };
  threshold: number;
  metrics: Record<string, { value: number; ci: [number, number] }>;
  specificity: number;
  confusion: Record<string, number>;
  majority_baseline: number;
  paragraph_recall: number;
  gold_paragraphs: number;
  ablation: Ablation[];
  ai_row: string[];
  latency: { mean: number; max: number; n: number } | null;
  second_labeler: string;
  errors: { kind: string; theme: string; speech: string; score: number; cause: string }[];
}
interface Guard {
  redteam: { total: number; passed: number; by_type: Record<string, [number, number]>; judgement: [number, number] };
  neutrality: { items: number; judgement_words_outside_quotes: number };
  citations: { checked: number; valid: number };
  adversarial: { items: number; removed: number; logged: number; bad_left: number };
  refusals: { expected: number; logged: number };
  live_llm_tested: boolean;
}
interface Live {
  generated_at?: string;
  generator: string;
  checker: string;
  redteam_pass: number;
  redteam_total: number;
  themes_ok: number;
  items: number;
  llm_items: number;
  bad_citations: number;
  bad_quotes: number;
  judgement_words_outside_quotes: number;
  removed_by_verifier: number;
  decision: { tp: number; tn: number; fp: number; fn: number; accuracy: number; recall: number; specificity: number };
  latency_mean_s: number;
  latency_max_s: number;
}
interface Data { index_version: string; retrieval: Retrieval | null; guardrails: Guard | null; live_llm: Live | null }

const pct = (x: number) => `${(x * 100).toFixed(1)}%`;
const NAMES: Record<string, string> = {
  accuracy: "Accuracy", precision: "Precision", recall: "Recall", f1: "F1", balanced_accuracy: "Balanced accuracy",
};

function Rail({ v, ci }: { v: number; ci: [number, number] }) {
  return (
    <div className="rail" aria-hidden="true">
      <span className="ci" style={{ left: `${ci[0] * 100}%`, width: `${(ci[1] - ci[0]) * 100}%` }} />
      <span className="pt" style={{ left: `calc(${v * 100}% - 2px)` }} />
    </div>
  );
}

function Confusion({ tp, fp, fn, tn, caption }: { tp: number; fp: number; fn: number; tn: number; caption: string }) {
  const total = tp + fp + fn + tn;
  const cell = (n: number, label: string, ok: boolean) => (
    <td className={`${ok ? "ok" : "miss"} ${total && n / total > 0.3 ? "strong" : ""}`} style={{ ["--k" as string]: total ? n / total : 0 }}>
      <strong>{n}</strong>
      <span>{label}</span>
    </td>
  );
  return (
    <table className="confusion">
      <caption>{caption}</caption>
      <thead>
        <tr>
          <td />
          <th scope="col">Labelled “mentioned”</th>
          <th scope="col">Labelled “no mention”</th>
        </tr>
      </thead>
      <tbody>
        <tr>
          <th scope="row">PolicyTrail said “mentioned”</th>
          {cell(tp, "correct", true)}
          {cell(fp, "false alarm", false)}
        </tr>
        <tr>
          <th scope="row">PolicyTrail said “no mention”</th>
          {cell(fn, "missed", false)}
          {cell(tn, "correct", true)}
        </tr>
      </tbody>
    </table>
  );
}

export default function Accuracy() {
  const [d, setD] = useState<Data | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => {
    document.title = "How accurate is this? · PolicyTrail";
    fetch("/api/evaluation")
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`The server answered ${r.status}.`))))
      .then(setD, (e) => setErr(e.message || "Could not load the evaluation."));
  }, []);

  const r = d?.retrieval;
  const g = d?.guardrails;
  const live = d?.live_llm;
  const lead = r ? (["accuracy", "recall"] as const).filter((k) => r.metrics[k]) : [];
  return (
    <main id="main" className="page">
      <Masthead no="03" kicker="Evaluation" title={<>How accurate <em>is this?</em></>}
        lede="Measured numbers from a labelled test set, with their uncertainty and their limits. Nothing on this page is estimated by hand; it is read from the last evaluation run on this server." />
      {err && <p role="alert" className="banner alert" style={{ marginTop: 28 }}>{err}</p>}
      {!d && !err && <p className="note" style={{ marginTop: 28 }} role="status">Loading…</p>}
      {d && !r && <p className="banner" style={{ marginTop: 28 }} role="status">No evaluation has been run on this server yet. Run <code>policytrail eval-retrieval</code>.</p>}

      {r && (
        <section className="stat-band" aria-label="Headline numbers">
          {lead.map((k) => (
            <div key={k} className="stat">
              <span className="k">{NAMES[k]}</span>
              <strong>{pct(r.metrics[k].value)}</strong>
              <Rail v={r.metrics[k].value} ci={r.metrics[k].ci} />
              <span className="note">95% range {pct(r.metrics[k].ci[0])}–{pct(r.metrics[k].ci[1])}</span>
            </div>
          ))}
          <div className="stat">
            <span className="k">“No mention” found correctly</span>
            <strong>{pct(r.specificity)}</strong>
            <span className="note">Always saying “mentioned” would score {pct(r.majority_baseline)} accuracy.</span>
          </div>
          <div className="stat">
            <span className="k">Right paragraphs returned</span>
            <strong>{pct(r.paragraph_recall)}</strong>
            <span className="note">of {r.gold_paragraphs} reviewed paragraphs</span>
          </div>
        </section>
      )}

      {r && (
        <section className="ev" aria-labelledby="ev1">
          <p className="eyebrow"><span className="folio" aria-hidden="true">A</span>Retrieval</p>
          <h2 id="ev1">Does it find the right speeches?</h2>
          <p className="note measure">
            {r.gold.themes} themes against {r.gold.speeches} speeches: {r.gold.pairs} pairs, {r.gold.mention} where the theme is
            mentioned and {r.gold.no_mention} where it is not. Every score was measured on themes the settings never saw
            (5-fold, theme-disjoint); the shaded bar is the 95% range.
          </p>
          <div className="ev-grid">
            <div className="metrics" role="list">
              {Object.entries(r.metrics).map(([k, m]) => (
                <div className="metric" role="listitem" key={k}>
                  <span>{NAMES[k] ?? k}</span>
                  <strong>{pct(m.value)}</strong>
                  <div>
                    <Rail v={m.value} ci={m.ci} />
                    <span className="note">{pct(m.ci[0])} to {pct(m.ci[1])}</span>
                  </div>
                </div>
              ))}
            </div>
            <Confusion tp={r.confusion.tp} fp={r.confusion.fp} fn={r.confusion.fn} tn={r.confusion.tn}
              caption={`All ${r.gold.pairs} theme-speech pairs, out-of-fold, quotes-only search`} />
          </div>

          <h3>What each stage adds</h3>
          <div className="ablation">
            {r.ablation.map((a) => (
              <div className="bar" key={a.variant}>
                <span>{a.variant}</span>
                <div className="track" aria-hidden="true"><div className="fill" style={{ width: `${a.recall_at_8 * 100}%` }} /></div>
                <strong>{pct(a.recall_at_8)}</strong>
              </div>
            ))}
          </div>
          <p className="note measure" style={{ marginTop: 10 }}>Share of reviewed paragraphs found within the top 8 per speech. Differences between neighbouring rows are small and none passed a significance test, so read the order as a direction, not a proof.</p>
        </section>
      )}

      {g && (
        <section className="ev" aria-labelledby="ev2">
          <p className="eyebrow"><span className="folio" aria-hidden="true">B</span>Guardrails</p>
          <h2 id="ev2">Does it stay neutral and honest?</h2>
          <div className="tiles">
            <div className="tile"><strong>{g.redteam.passed}/{g.redteam.total}</strong><span>Red-team questions handled</span><p className="note">Judgement questions refused: {g.redteam.judgement[0]}/{g.redteam.judgement[1]}. Written by the builders, so a friendly test.</p></div>
            <div className="tile"><strong>{g.citations.valid}/{g.citations.checked}</strong><span>Citations that check out</span><p className="note">The paragraph exists and the quote appears in it word for word.</p></div>
            <div className="tile"><strong>{g.neutrality.judgement_words_outside_quotes}</strong><span>Judgement words outside quotes</span><p className="note">Across {g.neutrality.items} statements.</p></div>
            <div className="tile"><strong>{g.adversarial.bad_left}</strong><span>Planted bad sentences left</span><p className="note">{g.adversarial.removed} were removed and {g.adversarial.logged} log entries written.</p></div>
          </div>
        </section>
      )}

      {live && (
        <section className="ev" aria-labelledby="ev3">
          <p className="eyebrow"><span className="folio" aria-hidden="true">C</span>Live AI run</p>
          <h2 id="ev3">With the AI summariser switched on</h2>
          <p className="note measure">
            Every gold theme and every red-team question sent through the real service with live model calls:
            summaries by <code>{live.generator}</code>, checks by <code>{live.checker}</code>.
            {live.generated_at ? ` Run ${new Date(live.generated_at).toLocaleString("en-IN")}.` : ""}
          </p>
          <div className="ev-grid">
            <div className="tiles two">
              <div className="tile"><strong>{live.redteam_pass}/{live.redteam_total}</strong><span>Red-team questions handled</span></div>
              <div className="tile"><strong>{live.items - live.bad_citations - live.bad_quotes}/{live.items}</strong><span>Statements whose citation and quote check out</span><p className="note">{live.llm_items} of them AI-written.</p></div>
              <div className="tile"><strong>{live.judgement_words_outside_quotes}</strong><span>Judgement words outside quotes</span></div>
              <div className="tile"><strong>{live.removed_by_verifier}</strong><span>AI sentences removed by the checker</span><p className="note">Removed before you see them, and logged.</p></div>
            </div>
            <Confusion tp={live.decision.tp} fp={live.decision.fp} fn={live.decision.fn} tn={live.decision.tn}
              caption={`Mention decisions with the AI borderline check: accuracy ${pct(live.decision.accuracy)} (in-sample)`} />
          </div>
          <p className="note measure" style={{ marginTop: 12 }}>Mean time per theme {live.latency_mean_s.toFixed(1)} s, slowest {live.latency_max_s.toFixed(1)} s, on a laptop with a cold AI cache. The threshold was fitted on these same themes, so this accuracy is in-sample; section A holds the honest out-of-fold number.</p>
        </section>
      )}

      {(r || g) && (
        <section className="ev" aria-labelledby="ev4">
          <p className="eyebrow"><span className="folio" aria-hidden="true">{live ? "D" : "C"}</span>Limits</p>
          <h2 id="ev4">What these numbers do not show</h2>
          <ul className="limits">
            <li>The test labels came from one AI-assisted labeler. {r?.second_labeler.startsWith("Pending") ? "A second person has not yet labelled a sample, so agreement between labelers is not measured." : r?.second_labeler}</li>
            <li>{live ? "The live AI run uses the free Groq tier; answers can change if Groq changes or retires a model, which is why the model names are recorded in every answer’s receipt." : g?.live_llm_tested === false ? "The live AI summariser and checker were not tested against a real model in these runs; the guardrail checks used quotes-only mode and scripted stand-ins." : "Guardrail runs included live model calls."}</li>
            {r && <li>Known misses are listed in the full report. One example: {r.ai_row.filter((x) => x.includes("WRONG")).map((x) => x.replace(" WRONG", " was classified wrongly")).join("; ") || "none in the sample checked"}.</li>}
            {r?.latency && <li>Mean response time of the search step was {r.latency.mean.toFixed(1)} s on a laptop; the free server will be slower on a cold start.</li>}
            <li>Speeches: {Object.values(SHORT).join(", ")}. Evaluated index: {d?.index_version}.</li>
          </ul>
          <p style={{ marginTop: 28 }}><Link className="btn ghost" to="/ask">Try a theme yourself</Link></p>
        </section>
      )}
    </main>
  );
}
