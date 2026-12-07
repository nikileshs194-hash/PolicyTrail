"""Split a cleaned speech (a list of lines) into numbered paragraphs.

A speech is a salutation, then paragraphs numbered 1, 2, 3 ... (the number is printed in bold at
the start of the first line), grouped under bold section headings and under PART A / PART B, and
finally annexure tables. The segmenter is a single pass state machine:

* Everything before paragraph 1 (cover, contents page, repeated title block, salutation) is skipped.
* A paragraph starts at a line whose bold lead is ``N.`` and where N is the previous number + 1
  (a jump of up to ``max_gap`` is accepted with a warning). Numbered or lettered *list items*
  inside a paragraph ("1)", "a)", or "3." that is not the next number) never start a paragraph.
* A bold, short, non-sentence line that is followed by a paragraph start is a section heading
  (consecutive heading lines are joined into one multi-line heading).
* ``PART A`` / ``PART B`` marker lines switch the Part.
* The first annexure marker after the body ends the speech: annexure tables are not paragraphs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from itertools import pairwise

from .clean import CleanLine

_PARA_START = re.compile(r"^(\d{1,3})\s?\.\s+(?=\S)")  # "119 ." occurs in the 2022-23 PDF
_PART = re.compile(r"^part\s*[-–—]?\s*([AB])\.?$", re.IGNORECASE)
_ANNEXURE = re.compile(r"^annex(?:ures?)?\b", re.IGNORECASE)  # 2022-23 says "Annex to Part A"
_DECORATION = re.compile(r"^[*•\s_-]{3,}$")
_SENTENCE_END = (".", "?", "!", ":", ";", '"', "”", "’", ")")
MAX_HEADING_CHARS = 90
MAX_HEADING_LINES = 4


@dataclass
class RawParagraph:
    para_no: int
    part: str
    section: str | None
    text: str
    page_start: int
    page_end: int
    line_count: int


@dataclass
class SegmentResult:
    paragraphs: list[RawParagraph] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    skipped_before_body: int = 0
    annexure_lines: int = 0          # lines dropped after the annexure marker
    annexure_marker: str | None = None
    salutations: int = 0             # "Hon'ble Speaker Sir," lines between paragraphs, dropped
    orphan_lines: list[str] = field(default_factory=list)  # text outside any paragraph
    headings: list[str] = field(default_factory=list)
    part_markers: list[str] = field(default_factory=list)


def _para_number(line: CleanLine) -> int | None:
    """Number printed in bold at the start of a line, else None."""
    if not (line.lead_bold or line.bold):
        return None
    m = _PARA_START.match(line.text)
    return int(m.group(1)) if m else None


def _is_part_marker(line: CleanLine) -> str | None:
    if not line.bold:
        return None
    m = _PART.match(line.text.strip())
    return m.group(1).upper() if m else None


def _is_annexure_marker(line: CleanLine) -> bool:
    return line.bold and bool(_ANNEXURE.match(line.text.strip()))


_SALUTATION = re.compile(r"^(?:hon.ble\s+)?(?:mr\.?\s+)?speaker\b[^.]{0,20},$", re.IGNORECASE)


def _is_salutation(line: CleanLine) -> bool:
    return not line.bold and bool(_SALUTATION.match(line.text.strip()))


def _heading_candidate(line: CleanLine) -> bool:
    t = line.text.strip()
    return (line.bold and 0 < len(t) <= MAX_HEADING_CHARS and not t.endswith(_SENTENCE_END)
            and not _PARA_START.match(t) and _is_part_marker(line) is None
            and not _is_annexure_marker(line))


def join_heading_lines(group: list[CleanLine]) -> str:
    """Join stacked heading lines. Lines closer than 1.5 line heights are one wrapped heading
    (joined with a space); a bigger gap means a separate sub-heading (joined with " > ")."""
    out = [group[0].text.strip()]
    for prev, line in pairwise(group):
        close = line.page == prev.page and 0 <= line.y - prev.y <= 1.5 * max(line.size, 1.0)
        # the Interim PDF spaces wrapped lines widely; a comma or a lowercase start still says "wrapped"
        continues = prev.text.rstrip().endswith(",") or line.text.lstrip()[:1].islower()
        if close or continues:
            out[-1] += " " + line.text.strip()
        else:
            out.append(line.text.strip())
    return " > ".join(out)


def find_body_start(lines: list[CleanLine]) -> int | None:
    """Index of the line that starts paragraph 1 (skips cover page and contents)."""
    for i, line in enumerate(lines):
        if _para_number(line) == 1:
            return i
    return None


def segment(lines: list[CleanLine], max_gap: int = 3) -> SegmentResult:
    res = SegmentResult()
    start = find_body_start(lines)
    if start is None:
        res.warnings.append("no paragraph 1 found: speech not segmented")
        return res
    res.skipped_before_body = start

    part: str = "A"
    section: str | None = None
    expected = 1
    cur_no: int | None = None
    cur_lines: list[CleanLine] = []
    cur_part, cur_section = part, section

    def flush() -> None:
        nonlocal cur_no, cur_lines
        if cur_no is None:
            return
        text = " ".join(x.text.strip() for x in cur_lines)
        text = _PARA_START.sub("", text, count=1).strip()
        res.paragraphs.append(RawParagraph(
            para_no=cur_no, part=cur_part, section=cur_section, text=text,
            page_start=min(x.page for x in cur_lines),
            page_end=max(x.page_end for x in cur_lines), line_count=len(cur_lines)))
        cur_no, cur_lines = None, []

    i = start
    n = len(lines)
    while i < n:
        line = lines[i]

        if _DECORATION.match(line.text.strip()):  # "*****" closing the speech
            i += 1
            continue

        marker = _is_part_marker(line)
        if marker is not None:
            flush()
            if marker != part:
                section = None  # a re-stated "Part A" heading inside Part A keeps the section
            part = marker
            res.part_markers.append(f"{line.text.strip()} (page {line.page})")
            i += 1
            continue

        if _is_annexure_marker(line) and cur_no is not None:
            flush()
            res.annexure_marker = f"{line.text.strip()} (page {line.page})"
            res.annexure_lines = n - i
            break

        num = _para_number(line)
        if num is not None and expected <= num <= expected + max_gap:
            if num != expected:
                res.warnings.append(
                    f"paragraph numbering jumps {expected} -> {num} on page {line.page}")
            flush()
            cur_no, cur_part, cur_section = num, part, section
            cur_lines = [line]
            expected = num + 1
            i += 1
            continue

        if _heading_candidate(line):
            j = i
            while j < n and j - i < MAX_HEADING_LINES and _heading_candidate(lines[j]):
                j += 1
            end = j  # heading is lines[i:end]
            if j < n and _is_salutation(lines[j]):
                j += 1  # "Hon'ble Speaker Sir," sits between a Part B heading and paragraph 98
            nxt = lines[j] if j < n else None
            nxt_no = _para_number(nxt) if nxt is not None else None
            confirmed = (
                nxt is None
                or (nxt_no is not None and expected <= nxt_no <= expected + max_gap)
                or _is_part_marker(nxt) is not None
                or _is_annexure_marker(nxt)
            )
            if confirmed:
                flush()
                section = join_heading_lines(lines[i:end])
                res.headings.append(section)
                res.salutations += j - end
                i = j
                continue

        if cur_no is None:
            if _is_salutation(line):
                res.salutations += 1
            else:
                res.orphan_lines.append(line.text.strip())
        else:
            cur_lines.append(line)
        i += 1

    flush()
    return res
