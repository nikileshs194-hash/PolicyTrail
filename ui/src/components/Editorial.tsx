import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import type { SpeechResult } from "../api";
import { useApp } from "../ctx";
import { SHORT } from "../lib";

/** Page masthead shared by every inner page: a vermilion folio number, a kicker, a display title. */
export function Masthead({ no, kicker, title, lede, children }: { no: string; kicker: string; title: ReactNode; lede?: ReactNode; children?: ReactNode }) {
  return (
    <header className="masthead">
      <p className="eyebrow">
        <span className="folio" aria-hidden="true">{no}</span>
        {kicker}
      </p>
      <h1>{title}</h1>
      {lede && <p className="lede">{lede}</p>}
      {children}
      <span className="rule" aria-hidden="true" />
    </header>
  );
}

/**
 * The six speeches at a glance, on the same marigold thread as the timeline below. A filled bead with
 * a count is a mention; a hollow dashed bead is "No mention". Each node jumps to its card.
 */
export function SpeechStrip({ speeches }: { speeches: SpeechResult[] }) {
  const jump = (id: string) => {
    const el = document.getElementById(`card-${id}`);
    if (!el) return;
    el.scrollIntoView({ behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
    (el.querySelector("h3") as HTMLElement | null)?.focus({ preventScroll: true });
  };
  return (
    <nav className="strip" aria-label="The six speeches at a glance">
      <ol>
        {speeches.map((s, i) => {
          const none = s.status === "no_mention";
          const n = s.items.length;
          return (
            <li key={s.speech_id} style={{ ["--i" as string]: i }}>
              <button
                type="button"
                className={`node ${none ? "none" : "mention"} ${s.confidence === "Low" ? "low" : ""}`}
                onClick={() => jump(s.speech_id)}
                aria-label={`${SHORT[s.speech_id] ?? s.label}: ${none ? "no mention" : `mentioned in ${n} place${n === 1 ? "" : "s"}`}${s.confidence === "Low" ? ", low confidence" : ""}. Jump to it.`}
              >
                <span className="dot" aria-hidden="true">{none ? "" : n}</span>
                <span className="yr">{SHORT[s.speech_id] ?? s.label}</span>
                <span className="st">{none ? "No mention" : `${n} paragraph${n === 1 ? "" : "s"}`}{s.confidence === "Low" ? " · check" : ""}</span>
              </button>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

/** Footer on every page: what the product is not, where to go next, which index answered. */
export function Footer() {
  const { indexVersion, generation } = useApp();
  return (
    <footer className="site-foot">
      <div className="inner">
        <div className="mark">
          <span className="brand-lg">Policy<i>Trail</i></span>
          <p>
            Reports only what the Union Budget speeches say, with the paragraph cited. It does not judge whether an
            announcement was carried out or whether it worked, and it gives no advice.
          </p>
        </div>
        <nav aria-label="Footer">
          <Link to="/">Home</Link>
          <Link to="/ask">Search themes</Link>
          <Link to="/atlas">Theme atlas</Link>
          <Link to="/accuracy">How accurate is this?</Link>
        </nav>
        <dl className="facts">
          <div><dt>Speeches</dt><dd>2022–23 to 2026–27</dd></div>
          <div><dt>Index</dt><dd>{indexVersion || "not loaded"}</dd></div>
          <div><dt>Summaries</dt><dd>{generation === "extractive only" ? "Quotes only" : generation ? "AI-written, cited, checked" : "…"}</dd></div>
        </dl>
      </div>
    </footer>
  );
}
