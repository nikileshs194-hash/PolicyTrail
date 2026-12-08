import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, type SpeechInfo } from "./api";
import ParagraphDrawer from "./components/ParagraphDrawer";
import Palette from "./components/Palette";

export interface CitationTarget {
  speechId: string;
  paraNo: number;
  quote?: string;
}
interface Ctx {
  openCitation: (t: CitationTarget) => void;
  openPalette: () => void;
  speeches: SpeechInfo[];
  generation: string | null; // "groq" | "extractive only"
  serverDown: boolean;
  indexVersion: string;
}
const C = createContext<Ctx | null>(null);
export const useApp = () => {
  const v = useContext(C);
  if (!v) throw new Error("useApp outside provider");
  return v;
};

export function AppProvider({ children }: { children: ReactNode }) {
  const [target, setTarget] = useState<CitationTarget | null>(null);
  const [palette, setPalette] = useState(false);
  const [speeches, setSpeeches] = useState<SpeechInfo[]>([]);
  const [generation, setGeneration] = useState<string | null>(null);
  const [serverDown, setServerDown] = useState(false);
  const [indexVersion, setIndexVersion] = useState("");

  useEffect(() => {
    api.speeches().then((r) => setSpeeches(r.speeches), () => setServerDown(true));
    api.health().then((h) => {
      setGeneration(h.generation);
      setIndexVersion(h.index_version);
    }, () => setServerDown(true));
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPalette((p) => !p);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const openCitation = useCallback((t: CitationTarget) => setTarget(t), []);
  const openPalette = useCallback(() => setPalette(true), []);
  const value = useMemo(
    () => ({ openCitation, openPalette, speeches, generation, serverDown, indexVersion }),
    [openCitation, openPalette, speeches, generation, serverDown, indexVersion],
  );

  return (
    <C.Provider value={value}>
      {children}
      {target && <ParagraphDrawer target={target} onNavigate={setTarget} onClose={() => setTarget(null)} />}
      {palette && <Palette onClose={() => setPalette(false)} />}
    </C.Provider>
  );
}
