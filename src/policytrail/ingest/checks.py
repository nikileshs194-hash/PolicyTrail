"""Structural checks on a segmented speech (architecture section 5.1).

Each check returns a list of messages; ``errors`` block the speech from being published,
``warnings`` are reported in ``ingest_report.md`` but do not block.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import pairwise

from .segment import RawParagraph, SegmentResult


@dataclass
class CheckResult:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def check_speech(
    res: SegmentResult,
    expected_last: int | None = None,
    tolerance: int = 2,
    max_gap: int = 3,
) -> CheckResult:
    out = CheckResult()
    paras: list[RawParagraph] = res.paragraphs
    out.warnings.extend(res.warnings)

    if not paras:
        out.errors.append("no paragraphs found")
        return out

    # numbering: starts at 1, strictly increasing, gaps small
    if paras[0].para_no != 1:
        out.errors.append(f"first paragraph is {paras[0].para_no}, expected 1")
    for a, b in pairwise(paras):
        if b.para_no <= a.para_no:
            out.errors.append(f"paragraph numbers not increasing: {a.para_no} then {b.para_no}")
        elif b.para_no - a.para_no > max_gap:
            out.errors.append(f"gap of {b.para_no - a.para_no} after paragraph {a.para_no}")

    # no empty / tiny paragraphs
    for p in paras:
        if not p.text.strip():
            out.errors.append(f"paragraph {p.para_no} is empty")
        elif len(p.text) < 20:
            out.warnings.append(f"paragraph {p.para_no} is very short ({len(p.text)} characters)")
        if p.page_end < p.page_start:
            out.errors.append(f"paragraph {p.para_no} has page_end before page_start")

    # Part A present, parts in order
    if paras[0].part != "A":
        out.errors.append("Part A missing: the first paragraph is not in Part A")
    parts = [p.part for p in paras]
    if "B" in parts and "A" in parts[parts.index("B"):]:
        out.errors.append("Part A paragraphs appear after Part B started")
    if "B" not in parts:
        out.warnings.append("no Part B paragraphs found")

    # count close to the number printed in the PDF
    last = paras[-1].para_no
    if expected_last is None:
        out.warnings.append("no expected paragraph count configured for this speech")
    elif abs(last - expected_last) > tolerance:
        out.errors.append(f"last paragraph is {last}, expected {expected_last} +/- {tolerance}")
    if len(paras) != last:
        out.warnings.append(
            f"{last - len(paras)} paragraph number(s) skipped (found {len(paras)}, last is {last})")

    if res.annexure_marker is None:
        out.warnings.append("no annexure marker found (fine for speeches without annexures)")
    return out
