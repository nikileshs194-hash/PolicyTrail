"""Rule-based extraction of amounts, counts and percentages (feature A10).

Everything is stored **exactly as written** in the speech: no currency conversion, no rounding,
no unit normalisation. Each hit carries its character offsets in the paragraph text so a later
quote check can find it again.
"""

from __future__ import annotations

import re

_NUM = r"\d[\d,]*(?:\.\d+)?"
_UNIT = r"(?:lakh\s+crore|thousand\s+crore|crore|lakh|thousand|million|billion|trillion)"

# money: ₹ / Rs / Rs. / INR + number (+ unit)
_MONEY = re.compile(
    rf"(?:₹|\bRs\.?|\bINR)\s?{_NUM}(?:\s?{_UNIT})?(?!\w)", re.IGNORECASE)
# counts: "1 crore farmers", "10 lakh jobs", "3 crore households"
_COUNT = re.compile(rf"(?<![\w₹.,]){_NUM}\s{_UNIT}\s+[A-Za-z][A-Za-z-]+", re.IGNORECASE)
# percentages: "7.5 per cent", "10%"
_PERCENT = re.compile(rf"(?<![\w.]){_NUM}\s?(?:per\s+cent|%)", re.IGNORECASE)


def extract_amounts(text: str) -> list[dict]:
    """Return ``[{"text", "kind", "start", "end"}]`` sorted by position, no overlaps."""
    hits: list[dict] = []
    taken: list[tuple[int, int]] = []

    def free(a: int, b: int) -> bool:
        return all(b <= s or a >= e for s, e in taken)

    for kind, pattern in (("money", _MONEY), ("count", _COUNT), ("percent", _PERCENT)):
        for m in pattern.finditer(text):
            if free(m.start(), m.end()):
                taken.append((m.start(), m.end()))
                hits.append({"text": m.group(0), "kind": kind, "start": m.start(), "end": m.end()})
    hits.sort(key=lambda h: h["start"])
    return hits
