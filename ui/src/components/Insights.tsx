import type { Timeline } from "../api";
import { useApp } from "../ctx";
import { crores, SHORT } from "../lib";

const uniq = (xs: string[]) => [...new Set(xs)];
const list = (xs: string[], max = 6) => xs.slice(0, max).join(", ") + (xs.length > max ? ` and ${xs.length - max} more` : "");

/** Year-to-year changes, derived only from the cited paragraphs (schemes and section headings). No judgement. */
export function ChangesPanel({ t }: { t: Timeline }) {
  const rows = t.speeches.map((s) => ({
    id: s.speech_id,
    mention: s.status === "mention",
    paras: s.items.length,
    schemes: uniq(s.items.flatMap((i) => i.schemes.map((x) => x.scheme))),
    sections: uniq(s.items.map((i) => i.section ?? "").filter(Boolean)),
  }));
  if (rows.filter((r) => r.mention).length < 2) return null;
  return (
    <details className="receipt changes">
      <summary>What changed from one speech to the next</summary>
      <ol className="changes-list">
        {rows.map((r, i) => {
          const prev = i > 0 ? rows[i - 1] : null;
          const lines: string[] = [];
          if (!r.mention) lines.push(prev?.mention ? `Not mentioned here, although ${SHORT[prev.id]} covered it.` : "Not mentioned.");
          else if (!prev) lines.push(`${r.paras} paragraph${r.paras === 1 ? "" : "s"} cited. This is the earliest speech in the set.`);
          else if (!prev.mention) lines.push(`Covered here after ${SHORT[prev.id]} did not mention it. ${r.paras} paragraph${r.paras === 1 ? "" : "s"} cited.`);
          else {
            const d = r.paras - prev.paras;
            lines.push(`${r.paras} paragraph${r.paras === 1 ? "" : "s"} cited (${d === 0 ? "same as" : d > 0 ? `${d} more than` : `${-d} fewer than`} ${SHORT[prev.id]}).`);
          }
          if (r.mention && prev?.mention) {
            const cont = r.schemes.filter((x) => prev.schemes.includes(x));
            const fresh = r.schemes.filter((x) => !prev.schemes.includes(x));
            const gone = prev.schemes.filter((x) => !r.schemes.includes(x));
            if (fresh.length) lines.push(`New schemes named: ${list(fresh)}.`);
            if (cont.length) lines.push(`Named again: ${list(cont)}.`);
            if (gone.length) lines.push(`Named before, not here: ${list(gone)}.`);
            const newSec = r.sections.filter((x) => !prev.sections.includes(x));
            if (newSec.length) lines.push(`New section headings: ${list(newSec, 4)}.`);
          } else if (r.mention && r.schemes.length) lines.push(`Schemes named: ${list(r.schemes)}.`);
          return (
            <li key={r.id} className={r.mention ? "" : "none"}>
              <strong>{SHORT[r.id]}</strong>
              {lines.map((l, k) => <p key={k}>{l}</p>)}
            </li>
          );
        })}
      </ol>
      <p className="note">Built only from the paragraphs cited above. It lists what each speech names; it does not say whether anything was delivered or whether it worked.</p>
    </details>
  );
}

/** The largest rupee amount quoted for the theme in each speech, as written. */
export function AmountsChart({ t }: { t: Timeline }) {
  const { openCitation } = useApp();
  const per = t.speeches.map((s) => {
    const all = s.items.flatMap((it) => it.amounts.filter((a) => a.kind === "money").map((a) => ({ a, it, v: crores(a.text) })));
    const known = all.filter((x) => x.v != null) as { a: { text: string }; it: (typeof s.items)[number]; v: number }[];
    const best = known.sort((x, y) => y.v - x.v)[0];
    return { s, count: all.length, best };
  });
  const max = Math.max(0, ...per.map((p) => p.best?.v ?? 0));
  if (max === 0) return null;
  return (
    <details className="receipt amounts-chart">
      <summary>Largest rupee amount quoted, speech by speech</summary>
      <ul className="bars">
        {per.map(({ s, count, best }) => (
          <li key={s.speech_id}>
            <span className="lab">{SHORT[s.speech_id]}</span>
            <span className="track" aria-hidden="true">
              {best && <span className="fill" style={{ width: `${Math.max(2, (Math.sqrt(best.v) / Math.sqrt(max)) * 100)}%` }} />}
            </span>
            {best ? (
              <button type="button" className="cite" onClick={() => openCitation({ speechId: s.speech_id, paraNo: best.it.para_no, quote: best.it.quote })}>
                {best.a.text} · Para {best.it.para_no}
              </button>
            ) : (
              <span className="note">{s.status === "no_mention" ? "No mention" : count ? "amount has no stated unit" : "no rupee amount cited"}</span>
            )}
          </li>
        ))}
      </ul>
      <p className="note">Bar length uses a square-root scale so small and very large figures can share one chart. Amounts are copied exactly as written; they are not adjusted for inflation, and different speeches may be quoting different things.</p>
    </details>
  );
}
