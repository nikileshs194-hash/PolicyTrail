import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api";

interface Entry {
  label: string;
  hint: string;
  go: () => void;
}

/** Ctrl/⌘ + K: jump to a page or run a theme. Keyboard-first by design. */
export default function Palette({ onClose }: { onClose: () => void }) {
  const nav = useNavigate();
  const [q, setQ] = useState("");
  const [themes, setThemes] = useState<string[]>([]);
  const [sel, setSel] = useState(0);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    input.current?.focus();
    api.themes().then((r) => setThemes(r.themes.map((t) => t.name)), () => setThemes([]));
  }, []);

  const entries: Entry[] = useMemo(() => {
    const go = (to: string) => () => {
      nav(to);
      onClose();
    };
    const pages: Entry[] = [
      { label: "Home", hint: "Page", go: go("/") },
      { label: "Search themes", hint: "Page", go: go("/ask") },
      { label: "Theme atlas (heatmap)", hint: "Page", go: go("/atlas") },
      { label: "How accurate is this?", hint: "Page", go: go("/accuracy") },
    ];
    const t = themes.map((name) => ({ label: name, hint: "Run theme", go: go(`/ask?q=${encodeURIComponent(name)}`) }));
    const all = [...t, ...pages];
    const needle = q.trim().toLowerCase();
    const hit = all.filter((e) => e.label.toLowerCase().includes(needle));
    if (needle && !hit.some((e) => e.label.toLowerCase() === needle)) {
      hit.unshift({ label: `Search “${q.trim()}”`, hint: "Run theme", go: go(`/ask?q=${encodeURIComponent(q.trim())}`) });
    }
    return hit.slice(0, 40);
  }, [q, themes, nav, onClose]);

  useEffect(() => setSel(0), [q]);

  const key = (e: React.KeyboardEvent) => {
    if (e.key === "Escape") onClose();
    else if (e.key === "ArrowDown") {
      e.preventDefault();
      setSel((s) => Math.min(entries.length - 1, s + 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setSel((s) => Math.max(0, s - 1));
    } else if (e.key === "Enter") entries[sel]?.go();
  };

  return (
    <>
      <div className="scrim" onClick={onClose} />
      <div className="palette" role="dialog" aria-modal="true" aria-label="Quick search" onKeyDown={key}>
        <input
          ref={input}
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Search a theme, or jump to a page…"
          role="combobox"
          aria-expanded="true"
          aria-controls="palette-list"
          aria-activedescendant={entries[sel] ? `pal-${sel}` : undefined}
          maxLength={200}
        />
        <ul id="palette-list" role="listbox">
          {entries.map((e, i) => (
            <li key={e.label + i} id={`pal-${i}`} role="option" aria-selected={i === sel} onMouseEnter={() => setSel(i)} onClick={e.go}>
              <span>{e.label}</span>
              <small>{e.hint}</small>
            </li>
          ))}
          {entries.length === 0 && <li aria-selected="false">Nothing matches. Press Enter to search anyway.</li>}
        </ul>
      </div>
    </>
  );
}
