"""PDF -> visual lines, each with page number, position, font size and bold flags.

PyMuPDF returns text as blocks > lines > spans. In these speeches a paragraph number ("4.")
is often a separate line object on the same baseline as the paragraph text, so spans are
regrouped by vertical position into *visual lines* (what a reader sees).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pymupdf

_SAME_LINE_TOLERANCE = 3.0  # points


@dataclass
class RawLine:
    page: int  # 1-based PDF page
    page_height: float
    y: float  # top of the line
    x0: float
    size: float  # dominant font size
    bold: bool  # at least 80% of the characters are bold
    lead_bold: bool  # the first span is bold (typical for "63." at the start of a paragraph)
    text: str


def _is_bold(span: dict) -> bool:
    return bool(span["flags"] & 16) or "bold" in span["font"].lower()


def parse_pdf(path: Path) -> tuple[list[RawLine], int]:
    """Return (lines in reading order, page count)."""
    doc = pymupdf.open(path)
    out: list[RawLine] = []
    try:
        for pno, page in enumerate(doc, start=1):
            objs = []  # (y_center, x0, y0, spans)
            for block in page.get_text("dict")["blocks"]:
                if block.get("type") != 0:
                    continue
                for line in block["lines"]:
                    spans = [s for s in line["spans"] if s["text"].strip()]
                    if not spans:
                        continue
                    x0, y0, _x1, y1 = line["bbox"]
                    objs.append(((y0 + y1) / 2, x0, y0, spans))
            objs.sort(key=lambda o: (o[0], o[1]))

            groups: list[list] = []
            for o in objs:
                if groups and abs(o[0] - groups[-1][0][0]) <= _SAME_LINE_TOLERANCE:
                    groups[-1].append(o)
                else:
                    groups.append([o])

            for g in groups:
                g.sort(key=lambda o: o[1])
                spans = [s for o in g for s in o[3]]
                text = " ".join(s["text"].strip() for s in spans)
                weight = sum(len(s["text"].strip()) for s in spans) or 1
                bold_chars = sum(len(s["text"].strip()) for s in spans if _is_bold(s))
                by_size: dict[float, int] = {}
                for s in spans:
                    sz = round(s["size"], 1)
                    by_size[sz] = by_size.get(sz, 0) + len(s["text"].strip())
                out.append(RawLine(
                    page=pno,
                    page_height=page.rect.height,
                    y=round(min(o[2] for o in g), 1),
                    x0=round(g[0][1], 1),
                    size=max(by_size, key=by_size.get),
                    bold=bold_chars / weight >= 0.8,
                    lead_bold=_is_bold(spans[0]),
                    text=text,
                ))
        return out, len(doc)
    finally:
        doc.close()
