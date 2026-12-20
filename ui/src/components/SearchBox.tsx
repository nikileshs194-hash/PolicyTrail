import { useEffect, useId, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import { IconArrow } from "./Icons";

export const MAX_LEN = 200;
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const w = window as any;
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const SpeechRec: (new () => any) | undefined = w.SpeechRecognition ?? w.webkitSpeechRecognition;
export const EXAMPLES = ["Artificial Intelligence", "Agriculture", "Skilling and employment", "Railways"];

const getQuotesOnly = () =>
  new URLSearchParams(window.location.search).get("m") === "extractive" || localStorage.getItem("pt.quotesOnly") === "1";

/** Search with suggestions, a visible length limit and the quotes-only switch. */
export default function SearchBox({
  initial = "",
  autoFocus = false,
  showExamples = true,
  id = "q",
}: {
  initial?: string;
  autoFocus?: boolean;
  showExamples?: boolean;
  id?: string;
}) {
  const nav = useNavigate();
  const [value, setValue] = useState(initial);
  const [themes, setThemes] = useState<string[]>([]);
  const [open, setOpen] = useState(false);
  const [sel, setSel] = useState(-1);
  const [quotesOnly, setQuotesOnly] = useState(getQuotesOnly);
  const [hint, setHint] = useState("");
  const list = useId();
  const input = useRef<HTMLInputElement>(null);
  const [listening, setListening] = useState(false);
  const speak = () => {
    if (!SpeechRec || listening) return;
    const r = new SpeechRec();
    r.lang = "en-IN";
    r.interimResults = false;
    r.onresult = (e: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => {
      const t = e.results[0][0].transcript.trim();
      setValue(t.slice(0, MAX_LEN));
      input.current?.focus();
    };
    r.onend = () => setListening(false);
    r.onerror = () => {
      setListening(false);
      setHint("Could not hear that. Check the microphone permission and try again.");
    };
    setListening(true);
    r.start();
  };

  useEffect(() => setValue(initial), [initial]);
  useEffect(() => {
    api.themes().then((r) => setThemes(r.themes.map((t) => t.name)), () => setThemes([]));
  }, []);
  useEffect(() => {
    if (autoFocus) input.current?.focus();
  }, [autoFocus]);

  // "/" jumps to the search box from anywhere that is not a text field
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      if (e.key === "/" && !t.closest("input, textarea, select, [contenteditable]") && !e.metaKey && !e.ctrlKey) {
        e.preventDefault();
        input.current?.focus();
        input.current?.select();
      }
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, []);

  const matches = useMemo(() => {
    const n = value.trim().toLowerCase();
    if (!n) return themes.slice(0, 8);
    return themes.filter((t) => t.toLowerCase().includes(n)).slice(0, 8);
  }, [value, themes]);

  const go = (text: string) => {
    const q = text.trim().replace(/\s+/g, " ");
    if (!q) {
      setHint("Type a theme first, for example “Agriculture”.");
      input.current?.focus();
      return;
    }
    if (q.length > MAX_LEN) {
      setHint(`That is ${q.length} characters; the limit is ${MAX_LEN}. Shorten it to a theme or a short question.`);
      return;
    }
    setHint("");
    setOpen(false);
    nav(`/ask?q=${encodeURIComponent(q)}${quotesOnly ? "&m=extractive" : ""}`);
  };

  const key = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setOpen(true);
      setSel((s) => Math.min(matches.length - 1, s + 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setSel((s) => Math.max(-1, s - 1));
    } else if (e.key === "Escape") setOpen(false);
    else if (e.key === "Enter" && open && sel >= 0) {
      e.preventDefault();
      setValue(matches[sel]);
      go(matches[sel]);
    }
  };

  const left = MAX_LEN - value.length;
  return (
    <div className="search">
      <form
        role="search"
        onSubmit={(e) => {
          e.preventDefault();
          go(value);
        }}
      >
        <label htmlFor={id} className="sr-only">
          Theme to look up across the Budget speeches
        </label>
        <input
          id={id}
          ref={input}
          type="text"
          value={value}
          onChange={(e) => {
            setValue(e.target.value);
            setOpen(true);
            setSel(-1);
            setHint("");
          }}
          onFocus={() => setOpen(true)}
          onBlur={() => setTimeout(() => setOpen(false), 120)}
          onKeyDown={key}
          placeholder="Search a policy theme across six budgets…"
          autoComplete="off"
          spellCheck={false}
          role="combobox"
          aria-expanded={open && matches.length > 0}
          aria-controls={list}
          aria-autocomplete="list"
          aria-activedescendant={sel >= 0 ? `${list}-${sel}` : undefined}
          aria-describedby={`${id}-help`}
        />
        {SpeechRec && (
          <button type="button" className={`mic ${listening ? "on" : ""}`} onClick={speak} aria-pressed={listening} aria-label="Speak your question" title="Speak your question">
            ●
          </button>
        )}
        <span className={`count ${left < 0 ? "warn" : ""}`} aria-hidden="true">
          {value.length > 120 || left < 0 ? `${left}` : ""}
        </span>
        <button className="btn" type="submit">
          Trace it <IconArrow />
        </button>
      </form>
      {open && matches.length > 0 && (
        <ul id={list} className="suggest" role="listbox">
          {matches.map((m, i) => (
            <li
              key={m}
              id={`${list}-${i}`}
              role="option"
              aria-selected={i === sel}
              onMouseDown={(e) => {
                e.preventDefault();
                setValue(m);
                go(m);
              }}
            >
              <span>{m}</span>
              <small>theme</small>
            </li>
          ))}
        </ul>
      )}
      <p id={`${id}-help`} className="sr-only">
        Up to {MAX_LEN} characters. Press the slash key anywhere to focus this box.
      </p>
      {hint && (
        <p role="alert" className="note" style={{ marginTop: 10, color: "var(--oxblood-ink)" }}>
          {hint}
        </p>
      )}
      <div className="search-row">
        <label className="toggle" title="Show the paragraphs themselves, with no AI-written sentence. Makes no Groq calls.">
          <input
            type="checkbox"
            checked={quotesOnly}
            onChange={(e) => {
              setQuotesOnly(e.target.checked);
              localStorage.setItem("pt.quotesOnly", e.target.checked ? "1" : "0");
            }}
          />
          Quotes only
        </label>
        {showExamples && (
          <div className="chips" aria-label="Examples">
            {EXAMPLES.map((e) => (
              <button key={e} type="button" className="chip" onClick={() => go(e)}>
                {e}
              </button>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
