"""
merger/experience.py

Merges work-experience entries across sources, detecting duplicate
jobs even when their recorded dates differ slightly, and combining
overlapping stints at the same company/title into a single entry
with the broadest known date range.

## Why this exists

The original merge logic deduplicated experience entries by an exact
(company, title, start_date) tuple. That breaks for the very common
case where two sources report slightly different dates for the same
job — e.g. recruiter CSV says "Jan 2021" and LinkedIn says "Feb 2021"
for the same Razorpay role — which produced duplicate entries instead
of one corroborated entry.

## Matching rule

Two experience entries are considered the *same job* when:

  1. `company` matches case-insensitively (after whitespace
     normalization), AND
  2. `title` matches case-insensitively (after whitespace
     normalization), AND
  3. their date ranges are "close" — either within
     DATE_TOLERANCE_MONTHS of each other on start_date, or their
     [start_date, end_date] ranges overlap at all (treating a None
     end_date as "ongoing", i.e. open-ended into the future).

Entries with a missing company AND missing title are never merged
with anything (too little signal to be confident), and are kept as
distinct entries.

## Merge behavior

When two entries are matched as the same job, the combined entry
takes the *earliest* known start_date and the *latest* known
end_date (None/ongoing beats any concrete end_date, since "still
there" is a more complete answer than a stale end date). Provenance
for the merged entry includes every source that contributed.
"""

import logging
from typing import Any

from utils import ExperienceEntry

logger = logging.getLogger(__name__)

# Two start dates within this many months of each other are treated
# as referring to the same job-start event (absorbs reporting noise
# like "Jan 2021" vs "Feb 2021" for the same hire).
DATE_TOLERANCE_MONTHS = 2


def _month_index(date_str: str | None) -> int | None:
    """Convert a YYYY-MM string into a single comparable integer (year*12+month)."""
    if date_str is None:
        return None
    try:
        year_str, month_str = date_str.split("-")
        return int(year_str) * 12 + int(month_str)
    except (ValueError, AttributeError):
        return None


def _normalized(value: str | None) -> str:
    return " ".join((value or "").split()).strip().lower()


def _dates_close(a: str | None, b: str | None) -> bool:
    """True if two YYYY-MM start dates are within DATE_TOLERANCE_MONTHS."""
    idx_a, idx_b = _month_index(a), _month_index(b)
    if idx_a is None or idx_b is None:
        return idx_a == idx_b  # both unparseable/None -> treat as equal
    return abs(idx_a - idx_b) <= DATE_TOLERANCE_MONTHS


def _ranges_overlap(a_start: str | None, a_end: str | None, b_start: str | None, b_end: str | None) -> bool:
    """True if [a_start, a_end] and [b_start, b_end] overlap.

    A None end is treated as open-ended (ongoing, i.e. extends past
    any finite date). A None start is treated as unknown and is
    conservatively assumed NOT to overlap (no evidence either way).
    """
    a_start_idx, b_start_idx = _month_index(a_start), _month_index(b_start)
    if a_start_idx is None or b_start_idx is None:
        return False

    a_end_idx = _month_index(a_end)
    b_end_idx = _month_index(b_end)
    a_end_eff = a_end_idx if a_end_idx is not None else float("inf")
    b_end_eff = b_end_idx if b_end_idx is not None else float("inf")

    return a_start_idx <= b_end_eff and b_start_idx <= a_end_eff


def _is_same_job(existing: dict[str, Any], candidate: dict[str, Any]) -> bool:
    company_a, company_b = _normalized(existing.get("company")), _normalized(candidate.get("company"))
    title_a, title_b = _normalized(existing.get("title")), _normalized(candidate.get("title"))

    if not company_a and not title_a:
        return False
    if not company_b and not title_b:
        return False
    if company_a != company_b or title_a != title_b:
        return False

    if _dates_close(existing.get("start_date"), candidate.get("start_date")):
        return True

    return _ranges_overlap(
        existing.get("start_date"), existing.get("end_date"),
        candidate.get("start_date"), candidate.get("end_date"),
    )


def _earliest(a: str | None, b: str | None) -> str | None:
    idx_a, idx_b = _month_index(a), _month_index(b)
    if idx_a is None:
        return b
    if idx_b is None:
        return a
    return a if idx_a <= idx_b else b


def _latest_end(a: str | None, b: str | None) -> str | None:
    """None (ongoing) beats any concrete date; otherwise pick the later one."""
    if a is None or b is None:
        return None
    idx_a, idx_b = _month_index(a), _month_index(b)
    if idx_a is None or idx_b is None:
        return None
    return a if idx_a >= idx_b else b


def merge_experience(
    records_by_priority: list[dict[str, Any]],
) -> tuple[list[ExperienceEntry], list[str]]:
    """Merge experience entries across records, deduplicating intelligently.

    Args:
        records_by_priority: Normalized records for one candidate
            group, sorted highest-priority source first.

    Returns:
        (merged_entries, contributing_sources) — contributing_sources
        lists every distinct source that contributed at least one
        experience entry, in priority order.
    """
    merged_dicts: list[dict[str, Any]] = []
    contributing_sources: list[str] = []

    for record in records_by_priority:
        source = record["source"]
        contributed = False
        for entry in record.get("experience") or []:
            matched_index = None
            for index, existing in enumerate(merged_dicts):
                if _is_same_job(existing, entry):
                    matched_index = index
                    break

            if matched_index is None:
                merged_dicts.append({
                    "company": entry.get("company"),
                    "title": entry.get("title"),
                    "start_date": entry.get("start_date"),
                    "end_date": entry.get("end_date"),
                })
                contributed = True
            else:
                existing = merged_dicts[matched_index]
                existing["start_date"] = _earliest(existing["start_date"], entry.get("start_date"))
                existing["end_date"] = _latest_end(existing["end_date"], entry.get("end_date"))
                # Prefer a non-null title/company if the existing entry was missing one.
                existing["company"] = existing["company"] or entry.get("company")
                existing["title"] = existing["title"] or entry.get("title")
                contributed = True
                logger.debug(
                    "Merged overlapping experience entry %r/%r from source %r",
                    existing["company"], existing["title"], source,
                )

        if contributed and source not in contributing_sources:
            contributing_sources.append(source)

    merged_entries = [ExperienceEntry(**d) for d in merged_dicts]
    return merged_entries, contributing_sources
