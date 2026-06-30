"""
merger/confidence.py

Computes confidence scores for a merged candidate profile.

## Algorithm

Confidence is computed in two layers:

### 1. Per-field confidence

For every tracked field, we look at how many *distinct sources*
contributed a non-empty value to that field (its provenance list —
see CandidateProfile.provenance) and map that count to a score:

    0 contributing sources -> 0.0   (field is empty/unknown)
    1 contributing source  -> 0.5   (single, uncorroborated source)
    2 contributing sources -> 0.85  (corroborated by a second source)
    3+ contributing sources -> 1.0  (strongly corroborated)

This is a simple, deterministic, explainable proxy for "how much do
we trust this field": more independent sources agreeing on or
contributing to a fact is more trustworthy than one source asserting
it alone. It deliberately does NOT try to detect semantic agreement
vs. disagreement between sources (e.g. two different headlines) —
the merge stage already resolves conflicts via source priority before
confidence is computed, so by the time we score a field, provenance
reflects "sources that contributed to the surviving merged value or
its corroborating array members", not raw conflict count.

### 2. Overall confidence

The overall (aggregate) confidence is the weighted average of the
per-field confidences above, using fixed weights reflecting how
important each field typically is for identifying and evaluating a
candidate:

    Field          Weight
    -----          ------
    email          0.20
    phone          0.15
    headline       0.10
    experience     0.15
    education      0.10
    skills         0.10
    location       0.10
    links          0.10
    -----          ------
    total          1.00

Email and phone are weighted highest because they are also the
primary *matching* signals (see matcher/matcher.py) — a profile with
a corroborated email is both easier to identify confidently and more
likely to be correctly merged. Experience is weighted above the
remaining fields because it's typically the highest-signal field for
evaluating a candidate. Fields absent from a given profile (e.g. no
links found anywhere) contribute 0.0 at their configured weight,
which naturally pulls overall_confidence down for sparse profiles —
this mirrors the previous (pre-refactor) source-count-based behavior
while now being explainable per field.

Weights are intentionally kept in one place (FIELD_WEIGHTS below) so
they're easy to audit or tune without touching merge logic.
"""

from typing import Any

# Field name (as it appears in CandidateProfile.provenance) -> weight
# used when computing overall_confidence. Must sum to 1.0.
FIELD_WEIGHTS: dict[str, float] = {
    "emails": 0.20,
    "phones": 0.15,
    "headline": 0.10,
    "experience": 0.15,
    "education": 0.10,
    "skills": 0.10,
    "location": 0.10,
    "links": 0.10,
}

assert abs(sum(FIELD_WEIGHTS.values()) - 1.0) < 1e-9, "FIELD_WEIGHTS must sum to 1.0"


def field_confidence_from_source_count(distinct_source_count: int) -> float:
    """Map a distinct-contributing-source count to a per-field confidence.

    See module docstring "Per-field confidence" for the rationale.
    """
    if distinct_source_count <= 0:
        return 0.0
    if distinct_source_count == 1:
        return 0.5
    if distinct_source_count == 2:
        return 0.85
    return 1.0


def compute_field_confidence(provenance: dict[str, list[str]]) -> dict[str, float]:
    """Compute per-field confidence for every field tracked in FIELD_WEIGHTS.

    Args:
        provenance: The profile's provenance map (field name -> list
            of distinct contributing sources).

    Returns:
        Map of field name -> confidence score in [0.0, 1.0], one
        entry per field in FIELD_WEIGHTS (present even if the field
        has no provenance at all, scoring 0.0 in that case).
    """
    scores: dict[str, float] = {}
    for field_name in FIELD_WEIGHTS:
        sources = provenance.get(field_name) or []
        scores[field_name] = field_confidence_from_source_count(len(sources))
    return scores


def compute_overall_confidence(field_confidence: dict[str, float]) -> float:
    """Compute the weighted-average overall confidence from per-field scores.

    Args:
        field_confidence: Map of field name -> confidence score, as
            produced by compute_field_confidence.

    Returns:
        Weighted average in [0.0, 1.0], rounded to 4 decimal places
        for stable, readable output.
    """
    total = 0.0
    for field_name, weight in FIELD_WEIGHTS.items():
        total += weight * field_confidence.get(field_name, 0.0)
    return round(total, 4)


def compute_confidence(provenance: dict[str, list[str]]) -> tuple[dict[str, float], float]:
    """Convenience wrapper: compute both per-field and overall confidence.

    Returns:
        (field_confidence, overall_confidence)
    """
    field_confidence = compute_field_confidence(provenance)
    overall = compute_overall_confidence(field_confidence)
    return field_confidence, overall
