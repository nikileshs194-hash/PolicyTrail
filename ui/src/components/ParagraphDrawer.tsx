import { useEffect, useRef, useState } from "react";
import { api, ApiError, pdfUrl, type Paragraph } from "../api";
import { useApp, type CitationTarget } from "../ctx";
import { fmtDate, splitAroundQuote } from "../lib";
import { IconArrow, IconClose, IconCopy, IconPdf } from "./Icons";

type State = { kind: "loading" } | { kind: "ok"; p: Paragraph } | { kind: "error"; message: string };

export default function ParagraphDrawer({
  target,
  onNavigate,
  onClose,
}: {
  target: CitationTarget;
  onNavigate: (t: CitationTarget) => void;
  onClose: () => void;
}) {
  const { speeches } = useApp();
  const [state, setState] = useState<State>({ kind: "loading" });
  const [copied, setCopied] = useState("");
  const panel = useRef<HTMLDivElement>(null);
  const opener = useRef<Element | null>(document.activeElement);

  useEffect(() => {
    let live = true;
    setState({ kind: "loading" });
    api.paragraph(target.speechId, target.paraNo).then(
      (p) => live && setState({ kind: "ok", p }),
      (e: ApiError) => live && setState({ kind: "error", message: e.message }),
    );
    return () => {
      live = false;
    };
  }, [target.speechId, target.paraNo]);

  // Esc closes, Tab stays inside the panel, focus returns to what opened it
  useEffect(() => {
    const el = panel.current;
    el?.querySelector<HTMLElement>("button")?.focus();
    const prev = opener.current as HTMLElement | null;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
      if (e.key === "Tab" && el) {
        const f = [...el.querySelectorAll<HTMLElement>("button, a[href]")].filter((n) => !n.hasAttribute("disabled"));
        if (!f.length) return;
        const first = f[0];
        const last = f[f.length - 1];
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first.focus();
        }
      }
    };
    document.addEventListener("keydown", onKey);
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = "";
      prev?.focus?.();
    };
  }, [onClose]);

  const copy = async (what: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(what);
      setTimeout(() => setCopied(""), 1600);
    } catch {
      setCopied("failed");
    }
  };

  const sha = speeches.find((s) => s.speech_id === target.speechId)?.sha256;
  return (
    <>
      <div className="scrim" onClick={onClose} />
      <div ref={panel} className="drawer" role="dialog" aria-modal="true" aria-labelledby="drawer-title">
        <header>
          <div>
            <h2 id="drawer-title">
              {state.kind === "ok" ? state.p.citation : `Paragraph ${target.paraNo}`}
            </h2>
            {state.kind === "ok" && (
              <p className="where">
                {fmtDate(state.p.date)} · Part {state.p.part}
                {state.p.section ? ` · ${state.p.section}` : ""} · page{" "}
                {state.p.page_start === state.p.page_end ? state.p.page_start : `${state.p.page_start}–${state.p.page_end}`}
              </p>
            )}
          </div>
          <button className="iconbtn" onClick={onClose} aria-label="Close paragraph">
            <IconClose />
          </button>
        </header>
        <div className="body" aria-live="polite">
          {state.kind === "loading" && <p className="note">Loading the paragraph…</p>}
          {state.kind === "error" && (
            <div className="banner alert" role="alert">
              <div>
                <strong>Paragraph not found.</strong> {state.message}
              </div>
            </div>
          )}
          {state.kind === "ok" && <ParagraphBody p={state.p} quote={target.quote} />}
        </div>
        {state.kind === "ok" && (
          <footer>
            <button className="btn small ghost" onClick={() => onNavigate({ speechId: target.speechId, paraNo: state.p.prev_para_no ?? target.paraNo })} disabled={state.p.prev_para_no == null}>
              ← Para {state.p.prev_para_no ?? "–"}
            </button>
            <button className="btn small ghost" onClick={() => onNavigate({ speechId: target.speechId, paraNo: state.p.next_para_no ?? target.paraNo })} disabled={state.p.next_para_no == null}>
              Para {state.p.next_para_no ?? "–"} <IconArrow />
            </button>
            <button className="btn small ghost" onClick={() => copy("cite", state.p.citation)}>
              <IconCopy /> {copied === "cite" ? "Copied" : "Copy citation"}
            </button>
            <button className="btn small ghost" onClick={() => copy("text", `“${target.quote ?? state.p.text}” ${state.p.citation}`)}>
              <IconCopy /> {copied === "text" ? "Copied" : "Copy quote with citation"}
            </button>
            {sha ? (
              <a className="btn small" href={pdfUrl(target.speechId, sha, state.p.page_start)} target="_blank" rel="noreferrer">
                <IconPdf /> Open original PDF at page {state.p.page_start}
              </a>
            ) : (
              <span className="note">Original PDF link unavailable.</span>
            )}
            {copied === "failed" && <span className="note" role="alert">Copy was blocked by the browser; select the text instead.</span>}
          </footer>
        )}
      </div>
    </>
  );
}

function ParagraphBody({ p, quote }: { p: Paragraph; quote?: string }) {
  const parts = quote ? splitAroundQuote(p.text, quote) : null;
  return (
    <>
      <p className="text">
        {parts ? (
          <>
            {parts[0]}
            <mark>{parts[1]}</mark>
            {parts[2]}
          </>
        ) : (
          p.text
        )}
      </p>
      <div className="meta-list">
        {p.amounts.length > 0 && (
          <p>
            <strong>Amounts in this paragraph:</strong> {p.amounts.map((a) => a.text).join(" · ")}
          </p>
        )}
        {p.schemes.length > 0 && (
          <p>
            <strong>Schemes named:</strong> {p.schemes.join(", ")}
          </p>
        )}
        {quote && !parts && <p className="note">The highlighted quote could not be located inside this paragraph's text.</p>}
      </div>
    </>
  );
}
