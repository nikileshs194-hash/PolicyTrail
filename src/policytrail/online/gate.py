"""Relevance gate (feature A5): turns scores into a decision and a confidence label.

Two levels, both on the *fused* score (cross-encoder logit + literal-term bonus):

* speech level - ``speech_score`` (best paragraph plus a small count bonus) reaching ``threshold``
  makes the speech a "mention"; ``lo <= score < threshold`` is the borderline band, where an optional
  LLM yes/no may still accept it. Both numbers come from cross-validated calibration.
* paragraph level - for a mention, paragraphs at or above ``para_floor`` are returned (capped).

Confidence (per speech):
  High    mention at least ``high_margin`` above the threshold, or "No mention" below the band
  Medium  mention within ``high_margin`` of the threshold
  Low     the decision is close: accepted only by the borderline check, or "No mention" inside the band
"""

from __future__ import annotations

from dataclasses import dataclass

DEFAULT_HIGH_MARGIN = 2.0


@dataclass(frozen=True)
class Gate:
    threshold: float
    lo: float                # lower edge of the borderline band (<= threshold)
    para_floor: float = -3.0
    high_margin: float = DEFAULT_HIGH_MARGIN

    def __post_init__(self) -> None:
        if self.lo > self.threshold:
            raise ValueError("borderline band must start at or below the threshold")

    def passes(self, score: float) -> bool:
        return score >= self.threshold

    def borderline(self, score: float) -> bool:
        return self.lo <= score < self.threshold

    def confidence(self, passing_score: float | None, speech_score: float,
                   borderline_accepted: bool = False) -> str:
        if passing_score is not None:
            return "High" if passing_score >= self.threshold + self.high_margin else "Medium"
        if borderline_accepted or speech_score >= self.lo:
            return "Low"
        return "High"


def gate_from_settings(retrieval) -> Gate:
    """Build the gate from config; refuses to run uncalibrated (threshold is set by Phase 4)."""
    if retrieval.relevance_threshold is None or not retrieval.borderline_band:
        raise ValueError(
            "relevance_threshold / borderline_band are not set: run `policytrail eval-retrieval` "
            "to calibrate them on the gold set")
    lo, _hi = retrieval.borderline_band
    return Gate(retrieval.relevance_threshold, lo, retrieval.paragraph_floor)
