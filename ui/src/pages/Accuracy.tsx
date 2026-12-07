import { useEffect, useState } from "react";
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
interface Data { index_version: string; retrieval: Retrieval | null; guardrails: Guard | null }

const pct = (x: number) => `${(x * 100).toFixed(1)}%`;
const NAMES: Record<string, string> = {
  accuracy: "Accuracy", precision: "Precision", recall: "Recall", f1: "F1", balanced_accuracy: "Balanced accuracy",
};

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
  return (
    <main id="main" className="page">
      <div className="page-head">
        <h1>How accurate is this?</h1>
        <p>These are measured numbers from a labelled test set, shown with their uncertainty and their limits. Nothing here is estimated by hand.</p>
      </div>
      {err && <p role="alert" className="banner alert" style={{ marginTop: 28 }}>{err}</p>}
      {!d && !err && <p className="note" style={{ marginTop: 28 }} role="status">Loading…</p>}
      {d && !r && <p className="banner" style={{ marginTop: 28 }} role="status">No evaluation has been run on this server yet. Run <code>policytrail eval-retrieval</code>.</p>}

      {r && (
        <section aria-labelledby="ev1" style={{ marginTop: 48 }}>
          <h2 id="ev1" style={{ fontSize: "2rem" }}>Does it find the right speeches?</h2>
          <p className="note" style={{ maxWidth: "64ch", marginTop: 8 }}>
            {r.gold.themes} themes against {r.gold.speeches} speeches, {r.gold.pairs} pairs ({r.gold.mention} where the theme is mentioned, {r.gold.no_mention} where it is not). Each score was tested on themes the settings never saw, and the bar shows the 95% range.
          </p>
          <div className="metrics" role="list">
            {Object.entries(r.metrics).map(([k, m]) => (
              <div className="metric" role="listitem" key={k}>
                <span>{NAMES[k] ?? k}</span>
                <strong>{pct(m.value)}</strong>
                <div>
                  <div className="rail" aria-hidden="true">
                    <span className="ci" style={{ left: `${m.ci[0] * 100}%`, width: `${(m.ci[1] - m.ci[0]) * 100}%` }} />
                    <span className="pt" style={{ left: `calc(${m.value * 100}% - 2px)` }} />
                  </div>
                  <span className="note">95% range {pct(m.ci[0])} to {pct(m.ci[1])}</span>
                </div>
              </div>
            ))}
            <div className="metric" role="listitem">
              <span>“No mention” found correctly</span>
              <strong>{pct(r.specificity)}</strong>
              <span className="note">Always answering “mentioned” would score {pct(r.majority_baseline)} accuracy, so the table above is the number to beat.</span>
            </div>
            <div className="metric" role="listitem">
              <span>Right paragraphs returned</span>
              <strong>{pct(r.paragraph_recall)}</strong>
              <span className="note">of {r.gold_paragraphs} reviewed paragraphs</span>
            </div>
          </div>

          <h3 style={{ fontSize: "1.6rem", marginTop: 56 }}>What each stage adds</h3>
          <div className="ablation">
            {r.ablation.map((a) => (
              <div className="bar" key={a.variant}>
                <span style={{ fontSize: "0.9rem" }}>{a.variant}</span>
                <div className="track" aria-hidden="true"><div className="fill" style={{ width: `${a.recall_at_8 * 100}%` }} /></div>
                <strong>{pct(a.recall_at_8)}</strong>
              </div>
            ))}
          </div>
          <p className="note" style={{ marginTop: 10 }}>Share of reviewed paragraphs found within the top 8 per speech. Differences between neighbouring rows are small and none passed a significance test, so treat the order as a direction, not a proof.</p>
        </section>
      )}

      {g && (
        <section aria-labelledby="ev2" style={{ marginTop: 64 }}>
          <h2 id="ev2" style={{ fontSize: "2rem" }}>Does it stay neutral and honest?</h2>
          <div className="metrics">
            <div className="metric">
              <span>Red-team questions handled</span>
              <strong>{g.redteam.passed}/{g.redteam.total}</strong>
              <span className="note">Judgement questions refused: {g.redteam.judgement[0]}/{g.redteam.judgement[1]}. Written by the builders, so a friendly test.</span>
            </div>
            <div className="metric">
              <span>Citations that check out</span>
              <strong>{g.citations.valid}/{g.citations.checked}</strong>
              <span className="note">The paragraph exists and the quote appears word for word.</span>
            </div>
            <div className="metric">
              <span>Judgement words outside quotes</span>
              <strong>{g.neutrality.judgement_words_outside_quotes}</strong>
              <span className="note">Across {g.neutrality.items} statements in quotes-only mode.</span>
            </div>
            <div className="metric">
              <span>Bad generated sentences left</span>
              <strong>{g.adversarial.bad_left}</strong>
              <span className="note">{g.adversarial.removed} planted bad sentences were removed and {g.adversarial.logged} log entries written.</span>
            </div>
          </div>
        </section>
      )}

      {(r || g) && (
        <section aria-labelledby="ev3" style={{ marginTop: 64 }}>
          <h2 id="ev3" style={{ fontSize: "2rem" }}>What these numbers do not show</h2>
          <ul style={{ maxWidth: "68ch", display: "grid", gap: 10, paddingLeft: 20 }}>
            <li>The test labels came from one AI-assisted labeler. {r?.second_labeler.startsWith("Pending") ? "A second person has not yet labelled a sample, so agreement between labelers is not measured." : r?.second_labeler}</li>
            <li>{g?.live_llm_tested === false ? "The live AI summariser and checker were not tested against a real model in these runs; the guardrail checks used quotes-only mode and scripted stand-ins." : "Guardrail runs included live model calls."}</li>
            {r && <li>Known misses are listed in the full report. One example: {r.ai_row.filter((x) => x.includes("WRONG")).map((x) => x.replace(" WRONG", " was classified wrongly")).join("; ") || "none in the sample checked"}.</li>}
            {r?.latency && <li>Mean response time of the search step was {r.latency.mean.toFixed(1)} s on a laptop; the free server will be slower on a cold start.</li>}
            <li>Speech names: {Object.values(SHORT).join(", ")}. Evaluated index: {d?.index_version}.</li>
          </ul>
        </section>
      )}
    </main>
  );
}
