"""Build data/compare/compare.json: India vs the other four largest economies.

    python scripts/build_compare.py

Inputs (all in data/compare/):
  fiscal.json        IMF Fiscal Monitor (Oct 2025) general-government ratios + World Bank GDP
  raw_<country>.json cited budget-document facts for the US, China, Germany and Japan
  (India's side is read from the six speeches in this app, extractive mode: exact paragraphs, no AI.)

Output: compare.json, served by GET /api/compare. It holds only figures and quotes taken from a
source; the observations are computed from those numbers and never judge a government.
"""
import json
import statistics

from policytrail.online.factory import build_service
from policytrail.settings import DATA_DIR, load_settings

OUT = DATA_DIR / "compare"
THEMES = {  # comparison theme -> theme searched in India's speeches
    "Defence": "Defence",
    "Healthcare": "Healthcare",
    "Education": "Education",
    "Infrastructure": "Infrastructure and capital expenditure",
    "Green energy and climate": "Green energy and climate",
    "AI and technology": "Artificial Intelligence",
    "Agriculture": "Agriculture",
    "Manufacturing and industry": "Manufacturing and PLI",
    "Tax policy": "Income tax relief",
}
PEERS = ["United States", "China", "Germany", "Japan"]
RAW = {"United States": "raw_usa.json", "China": "raw_china.json", "Germany": "raw_germany.json", "Japan": "raw_japan.json"}
YEARS = ["2020", "2021", "2022", "2023", "2024"]


def india_side() -> dict:
    cfg = load_settings()
    service = build_service(DATA_DIR, cfg, use_llm=False, guarded=False)
    out = {}
    for theme, query in THEMES.items():
        ans = service.answer(query, "extractive")
        per = []
        tl = (ans.get("timelines") or [{}])[0]
        for s in tl.get("speeches", []):
            if s["status"] != "mention":
                per.append({"speech_id": s["speech_id"], "label": s["label"], "mentions": 0, "items": []})
                continue
            items = [{"para_no": i["para_no"], "quote": i["quote"], "citation": i["citation"],
                      "amounts": [a["text"] for a in i.get("amounts", [])][:3]} for i in s["items"][:2]]
            per.append({"speech_id": s["speech_id"], "label": s["label"], "mentions": len(s["items"]), "items": items})
        out[theme] = per
    return out


def peer_side() -> dict:
    out = {}
    for c, fn in RAW.items():
        p = OUT / fn
        if not p.exists():
            out[c] = None
            continue
        out[c] = json.loads(p.read_text(encoding="utf-8"))
    return out


def observations(fiscal: dict) -> list[dict]:
    """Plain, computed comparisons of the numbers. No verdicts."""
    cs = fiscal["countries"]
    obs = []

    def avg(c, k):
        v = [cs[c][k][y] for y in YEARS if cs[c][k].get(y) is not None]
        return statistics.mean(v)

    labels = {"revenue": ("general-government revenue", "% of GDP"),
              "expenditure": ("general-government spending", "% of GDP"),
              "balance": ("overall balance (negative = deficit)", "% of GDP"),
              "debt": ("gross public debt", "% of GDP")}
    for k, (name, unit) in labels.items():
        ranked = sorted(cs, key=lambda c: avg(c, k), reverse=True)
        peers = [c for c in cs if c != "India"]
        pavg = statistics.mean(avg(c, k) for c in peers)
        obs.append({
            "id": k,
            "text": (f"Average {name}, 2020-2024: India {avg('India', k):.1f}{unit[0]} of GDP against a peer average of "
                     f"{pavg:.1f}%. Highest: {ranked[0]} ({avg(ranked[0], k):.1f}%); lowest: {ranked[-1]} ({avg(ranked[-1], k):.1f}%)."),
            "source": "IMF Fiscal Monitor, October 2025",
        })
    # GDP growth in US dollars, 2020 -> 2024
    g = {c: cs[c]["gdp_usd_bn"]["2024"] / cs[c]["gdp_usd_bn"]["2020"] - 1 for c in cs}
    order = sorted(g, key=g.get, reverse=True)
    obs.append({"id": "gdp", "text": "GDP in current US dollars, change 2020 to 2024: " +
                "; ".join(f"{c} {g[c] * 100:+.0f}%" for c in order) + ". Exchange-rate moves are included.",
                "source": "World Bank, NY.GDP.MKTP.CD"})
    return obs


def gaps(india: dict, peers: dict) -> list[dict]:
    """Themes that several peers' documents raise and India's six speeches rarely or never name."""
    rows = []
    for theme in THEMES:
        i_total = sum(s["mentions"] for s in india[theme])
        i_years = sum(1 for s in india[theme] if s["mentions"])
        counts = {}
        for c in PEERS:
            d = peers.get(c)
            if not d:
                continue
            counts[c] = sum(1 for y in d["years"].values() for pr in y.get("priorities", []) if pr.get("theme") == theme)
        rows.append({"theme": theme, "india_speeches_with_mention": i_years, "india_paragraphs": i_total,
                     "peer_priority_counts": counts})
    return rows


def main() -> None:
    fiscal = json.loads((OUT / "fiscal.json").read_text(encoding="utf-8"))
    india = india_side()
    peers = peer_side()
    doc = {"fiscal": fiscal, "themes": list(THEMES), "india": india, "peers": peers,
           "observations": observations(fiscal), "coverage": gaps(india, peers),
           "disclaimer": ("This page sets out what each government's own budget documents say, next to published "
                          "fiscal figures. It does not rate any government, say what India should do, or say whose "
                          "budget is better. Figures use different national definitions; read each source note.")}
    (OUT / "compare.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    print("wrote compare.json; peers present:", [c for c, v in peers.items() if v])


if __name__ == "__main__":
    main()
