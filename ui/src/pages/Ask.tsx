import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, ApiError, type Answer } from "../api";
import SearchBox, { MAX_LEN } from "../components/SearchBox";
import { CompareTable, TimelineView } from "../components/Results";
import { useApp } from "../ctx";
import { download, SHORT, slug, timelineCsv, timelineMarkdown } from "../lib";
import { IconArrow, IconCopy, IconDownload, IconLink, IconPrint } from "../components/Icons";
import { Masthead } from "../components/Editorial";

type State =
  | { k: "idle" }
  | { k: "loading"; slow: boolean }
  | { k: "error"; message: string; status: number; retryAfter?: number }
  | { k: "done"; answer: Answer };

function Feedback({ question, theme }: { question: string; theme?: string }) {
  const [sent, setSent] = useState<"" | "yes" | "no" | "err">("");
  const send = (helpful: boolean) =>
    api.feedback({ question, theme, helpful }).then(() => setSent(helpful ? "yes" : "no"), () => setSent("err"));
  return (
    <div className="feedback no-print" role="group" aria-label="Was this answer useful?">
      {sent === "" ? (
        <>
          <span>Was this answer useful?</span>
          <button type="button" className="btn small ghost" onClick={() => send(true)}>Yes</button>
          <button type="button" className="btn small ghost" onClick={() => send(false)}>No</button>
        </>
      ) : (
        <span role="status">{sent === "err" ? "Could not save that. Try again later." : "Thank you. Your answer is saved."}</span>
      )}
    </div>
  );
}

const ORDER = ["2022-23", "2023-24", "2024-25-interim", "2024-25", "2025-26", "2026-27"];

export default function Ask() {
  const [params] = useSearchParams();
  const raw = (params.get("q") ?? "").trim().replace(/\s+/g, " ");
  const extractive = params.get("m") === "extractive";
  const { generation, openCitation } = useApp();
  const [state, setState] = useState<State>({ k: "idle" });
  const [copied, setCopied] = useState("");
  const [tick, setTick] = useState(0);
  const [themes, setThemes] = useState<string[]>([]);
  useEffect(() => {
    if (!raw) api.themes().then((r) => setThemes(r.themes.map((t) => t.name)), () => setThemes([]));
  }, [raw]);
  const head = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    if (!raw) {
      setState({ k: "idle" });
      return;
    }
    if (raw.length > MAX_LEN) {
      setState({ k: "error", status: 422, message: `That question is ${raw.length} characters long. The limit is ${MAX_LEN}. Shorten it to a theme or a short question.` });
      return;
    }
    const ctl = new AbortController();
    setState({ k: "loading", slow: false });
    const slow = window.setTimeout(() => setState((s) => (s.k === "loading" ? { k: "loading", slow: true } : s)), 6000);
    api
      .ask(raw, extractive ? "extractive" : "auto", ctl.signal)
      .then((answer) => {
        setState({ k: "done", answer });
        requestAnimationFrame(() => head.current?.focus());
      })
      .catch((e) => {
        if (ctl.signal.aborted) return;
        if (e instanceof ApiError) setState({ k: "error", message: e.message, status: e.status, retryAfter: e.retryAfter });
        else setState({ k: "error", message: "Something went wrong while loading this answer.", status: 0 });
      })
      .finally(() => window.clearTimeout(slow));
    return () => {
      ctl.abort();
      window.clearTimeout(slow);
    };
  }, [raw, extractive, tick]);

  useEffect(() => {
    document.title = raw ? `${raw} · PolicyTrail` : "Search themes · PolicyTrail";
    return () => {
      document.title = "PolicyTrail";
    };
  }, [raw]);

  const flash = (what: string) => {
    setCopied(what);
    window.setTimeout(() => setCopied(""), 2200);
  };
  const copyLink = useCallback(async () => {
    try {
      await navigator.clipboard.writeText(window.location.href);
      flash("Link copied");
    } catch {
      flash("Copy failed. Copy the address bar instead.");
    }
  }, []);

  const answer = state.k === "done" ? state.answer : null;
  const timelines = answer?.timelines ?? [];
  const forcedQuotes = extractive || generation === "extractive only" || timelines[0]?.answer_mode === "extractive";

  return (
    <main id="main" className="page" aria-busy={state.k === "loading"}>
      <div className="ask-head">
        <SearchBox initial={raw} id="q-ask" showExamples={state.k === "idle"} />
        {state.k === "done" && answer && answer.status !== "paragraph" && answer.status !== "refused" && answer.status !== "not_found" && (
          <div className="result-head">
            <p className="eyebrow">
              <span className="folio" aria-hidden="true">{answer.plan && answer.plan.mode !== "single" ? answer.plan.themes.length : 1}</span>
              {answer.plan && answer.plan.mode === "compare" ? "Comparison across six speeches" : answer.plan && answer.plan.mode !== "single" ? "Combined trail across six speeches" : "Theme trail across six speeches"}
            </p>
            <h1 ref={head} tabIndex={-1}>
              {answer.plan && answer.plan.mode !== "single" ? answer.plan.themes.join(" and ") : timelines[0]?.canonical_theme ?? raw}
            </h1>
            {timelines[0] && timelines[0].canonical_theme.toLowerCase() !== raw.toLowerCase() && (!answer.plan || answer.plan.mode === "single") && (
              <p className="note">Read “{raw}” as the theme “{timelines[0].canonical_theme}”.</p>
            )}
          </div>
        )}
      </div>

      <div aria-live="polite" className="sr-only">
        {state.k === "loading" && "Loading the timeline"}
        {state.k === "done" && "Timeline ready"}
      </div>

      {state.k === "idle" && (
        <>
          <Masthead no="01" kicker="Search themes" title={<>Pick a theme <em>to trace.</em></>}
            lede="Type a theme, or a short question such as “What did the budgets say about railways?”. You get one card per speech, a citation on every line, and an explicit “No mention” where a speech is silent." />
          {themes.length > 0 && (
            <section className="theme-index" aria-labelledby="ti">
              <h2 id="ti">Themes with a curated word list</h2>
              <ul>
                {themes.map((t, i) => (
                  <li key={t} style={{ ["--i" as string]: i }}>
                    <Link to={`/ask?q=${encodeURIComponent(t)}${extractive ? "&m=extractive" : ""}`}>
                      <span className="n">{String(i + 1).padStart(2, "0")}</span>
                      <span className="t">{t}</span>
                      <IconArrow />
                    </Link>
                  </li>
                ))}
              </ul>
              <p className="note">Any other theme works too; these just have hand-checked synonyms. <Link to="/atlas">See all of them against all six speeches</Link>.</p>
            </section>
          )}
        </>
      )}

      {state.k === "loading" && (
        <div className="thread" aria-hidden="true">
          {ORDER.map((id, i) => (
            <div key={id} className="skeleton" style={{ ["--i" as string]: i }}>
              <div className="line" />
              <div className="line" style={{ width: `${60 + ((i * 7) % 30)}%` }} />
              <div className="line" style={{ width: `${40 + ((i * 11) % 30)}%` }} />
              <span className="sr-only">{SHORT[id]}</span>
            </div>
          ))}
          {state.slow && (
            <p className="note" style={{ gridColumn: "1 / -1" }}>
              Still working. The free server may have been asleep and takes up to a minute to wake. Your search will finish by itself.
            </p>
          )}
        </div>
      )}

      {state.k === "error" && (
        <div role="alert" className="banner alert" style={{ marginTop: 32 }}>
          <div>
            <strong>
              {state.status === 429
                ? "You are searching faster than the free server allows."
                : state.status === 0
                  ? "Could not reach the server."
                  : "This search did not complete."}
            </strong>
            <p style={{ margin: "6px 0 12px" }}>
              {state.message}
              {state.status === 429 && state.retryAfter ? ` Try again in ${state.retryAfter} seconds.` : ""}
            </p>
            {state.status !== 422 && (
              <button type="button" className="btn small" onClick={() => setTick((n) => n + 1)}>
                Try again
              </button>
            )}
          </div>
        </div>
      )}

      {answer && (answer.status === "refused" || answer.status === "not_found") && (
        <div ref={(el) => el?.focus()} tabIndex={-1} className="banner" style={{ marginTop: 32, outline: "none" }} role="status">
          <div>
            <strong>{answer.status === "refused" ? "PolicyTrail does not judge or advise." : "No matching theme found."}</strong>
            <p style={{ margin: "6px 0 0", maxWidth: "62ch" }}>{answer.message}</p>
          </div>
        </div>
      )}

      {answer?.status === "refused_with_timeline" && (
        <div className="banner" style={{ marginTop: 28 }} role="status">
          <div>
            <strong>PolicyTrail does not judge or advise.</strong>
            <p style={{ margin: "6px 0 0", maxWidth: "62ch" }}>{answer.message}</p>
          </div>
        </div>
      )}

      {answer?.status === "paragraph" && answer.paragraph && (
        <section style={{ marginTop: 32 }}>
          <h1 ref={head} tabIndex={-1} style={{ fontSize: "clamp(2rem, 4vw, 3rem)", outline: "none" }}>
            {answer.paragraph.citation}
          </h1>
          <p className="note">{answer.paragraph.part}{answer.paragraph.section ? ` · ${answer.paragraph.section}` : ""}</p>
          <article className="speech" style={{ marginTop: 20 }}>
            <p className="statement" style={{ fontFamily: "var(--font-read)", fontSize: "1.14rem", maxWidth: "var(--measure)" }}>
              {answer.paragraph.text}
            </p>
            <button
              className="cite"
              style={{ marginTop: 14 }}
              onClick={() => openCitation({ speechId: answer.paragraph!.speech_id, paraNo: answer.paragraph!.para_no })}
            >
              Open with page and PDF link
            </button>
          </article>
        </section>
      )}

      {answer && timelines.length > 0 && (
        <>
          {forcedQuotes && (
            <div className="banner" style={{ marginTop: 24 }} role="status">
              <div>
                <strong>Quotes only.</strong> These are the speech’s own sentences, picked by search, with no AI-written summary.
                {generation === "extractive only" && !extractive ? " The AI summariser is switched off on this server." : ""}
              </div>
            </div>
          )}
          {answer.plan && answer.plan.mode !== "single" && (
            <p className="note" style={{ marginTop: 16 }}>
              Read as a {answer.plan.mode === "compare" ? "comparison" : "combined search"} of {answer.plan.themes.join(" and ")}.
            </p>
          )}

          <div className="toolbar no-print">
            <button className="btn small ghost" onClick={copyLink}><IconLink /> Copy link</button>
            <button
              className="btn small ghost"
              onClick={() => download(`policytrail-${slug(timelines.map((t) => t.canonical_theme).join("-"))}.md`, timelines.map(timelineMarkdown).join("\n\n"))}
            >
              <IconDownload /> Export Markdown
            </button>
            <button
              className="btn small ghost"
              onClick={async () => {
                try {
                  await navigator.clipboard.writeText(timelines.map(timelineMarkdown).join("\n\n"));
                  flash("Timeline copied");
                } catch {
                  flash("Copy failed");
                }
              }}
            >
              <IconCopy /> Copy as text
            </button>
            <button
              className="btn small ghost"
              onClick={() => download(`policytrail-${slug(timelines.map((t) => t.canonical_theme).join("-"))}.csv`, timelineCsv(timelines), "text/csv;charset=utf-8")}
            >
              <IconDownload /> Export CSV
            </button>
            <button className="btn small ghost" onClick={() => window.print()}><IconPrint /> Print or save PDF</button>
            <span className="note" role="status">{copied}</span>
          </div>

          {answer.plan && answer.plan.mode !== "single" && timelines.length > 1 && (
            <CompareTable timelines={timelines} intersection={answer.intersection} />
          )}
          {timelines.map((t) => (
            <TimelineView key={t.canonical_theme} t={t} one={timelines.length === 1} focus={answer.plan?.focus} />
          ))}
        </>
      )}

      {answer && timelines.length > 0 && <Feedback question={raw} theme={timelines[0]?.canonical_theme} key={raw} />}

      {answer && (
        <p className="disclaimer-bar" role="note">
          {timelines[0]?.disclaimer ?? "PolicyTrail reports only what the Union Budget speeches say, with the paragraph cited. It does not judge or advise."}
        </p>
      )}
      <div style={{ height: 70 }} />
    </main>
  );
}
