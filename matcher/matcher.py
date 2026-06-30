"""
matcher/matcher.py

Decides whether raw candidate records (already normalized by
`normalizer/`) represent the same real-world person, and clusters a
flat list of records into groups accordingly.

This was previously a single `_match_key` helper inside `merger/merge.py`.
It has been pulled out into its own module because identity resolution
is a distinct, independently-testable concern from field merging, and
because the matching rules are subtle enough (see priority below) to
deserve focused unit tests.

Matching priority (highest confidence signal first):

    1. Email       - exact match on any normalized email address.
    2. Phone       - exact match on any normalized E.164 phone number.
    3. Exact name  - case-insensitive, whitespace-normalized full name.
    4. Fuzzy name  - RapidFuzz token-sort-ratio similarity >= threshold.

Safety rule (critical): a candidate is NEVER matched on name alone
(exact or fuzzy) when both records carry a *strong* identity signal
(email or phone) that disagrees. Two people who happen to share a name
but have different emails or different phone numbers must never be
merged. Concretely:

  - If both sides have at least one email, the records match
    if-and-only-if there is at least one common email; the algorithm
    does NOT fall through to name matching in this case, even if the
    emails disagree.
  - If neither side has emails (or only one side does, so there's
    nothing to compare), the same rule applies one level down to
    phone numbers.
  - Only once both email and phone are non-discriminating (absent on
    at least one side, so there's no evidence of conflict) does the
    algorithm fall back to name-based matching.
  - Fuzzy name matching additionally requires a similarity score
    above FUZZY_NAME_THRESHOLD (default 90/100), a fairly strict bar
    intended to absorb typos/formatting noise ("Rohan  Verma" vs
    "Rohan Verma"), not to merge genuinely different names.
"""

import logging
from typing import Any

from rapidfuzz import fuzz

logger = logging.getLogger(__name__)

# Minimum RapidFuzz token-sort-ratio (0-100) required for two full
# names to be considered the same person when no email/phone signal
# is available. Deliberately strict: this is a last-resort fallback,
# not a primary matching strategy.
FUZZY_NAME_THRESHOLD = 90


def _normalized_name(record: dict[str, Any]) -> str | None:
    full_name = record.get("full_name")
    if not full_name:
        return None
    return " ".join(full_name.split()).strip().lower()


class CandidateGroup:
    """Mutable accumulator of identity signals for one clustered candidate.

    Tracks the union of emails/phones/names seen across every record
    folded into this group so far, so each new record can be compared
    against the *group's* combined identity, not just the first record.
    """

    __slots__ = ("records", "emails", "phones", "names")

    def __init__(self, first_record: dict[str, Any]) -> None:
        self.records: list[dict[str, Any]] = [first_record]
        self.emails: set[str] = set(first_record.get("emails") or [])
        self.phones: set[str] = set(first_record.get("phones") or [])
        self.names: set[str] = set()
        name = _normalized_name(first_record)
        if name:
            self.names.add(name)

    def add(self, record: dict[str, Any]) -> None:
        self.records.append(record)
        self.emails.update(record.get("emails") or [])
        self.phones.update(record.get("phones") or [])
        name = _normalized_name(record)
        if name:
            self.names.add(name)


def is_same_candidate(record: dict[str, Any], group: CandidateGroup) -> bool:
    """Decide whether `record` belongs to `group`, applying the matching
    priority documented at module level.

    Args:
        record: A single normalized raw candidate record.
        group: The candidate group's accumulated identity signals.

    Returns:
        True if `record` should be folded into `group`.
    """
    record_emails = set(record.get("emails") or [])
    record_phones = set(record.get("phones") or [])
    record_name = _normalized_name(record)

    # --- 1. Email: definitive when both sides have at least one. ---
    if record_emails and group.emails:
        match = bool(record_emails & group.emails)
        if not match:
            logger.debug(
                "Email mismatch blocks merge: %s vs %s", record_emails, group.emails
            )
        return match

    # --- 2. Phone: definitive when both sides have at least one. ---
    if record_phones and group.phones:
        match = bool(record_phones & group.phones)
        if not match:
            logger.debug(
                "Phone mismatch blocks merge: %s vs %s", record_phones, group.phones
            )
        return match

    # No conflicting strong signal on either side; safe to consider name.
    if not record_name or not group.names:
        return False

    # --- 3. Exact name. ---
    if record_name in group.names:
        return True

    # --- 4. Fuzzy name (RapidFuzz), strict threshold only. ---
    best_score = max(fuzz.token_sort_ratio(record_name, gn) for gn in group.names)
    if best_score >= FUZZY_NAME_THRESHOLD:
        logger.debug(
            "Fuzzy name match: %r ~ group names %s (score=%.1f)",
            record_name, group.names, best_score,
        )
        return True

    return False


def cluster_records(records: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Cluster a flat list of normalized raw records into groups that
    each represent one real-world candidate.

    Records are processed in input order. Each record is compared
    against every existing group (in creation order); it joins the
    first group it matches, or starts a new group if none match.

    Args:
        records: Normalized raw candidate records (post-normalizer,
            pre-merge), each expected to carry "emails", "phones",
            and "full_name" keys.

    Returns:
        List of groups, each a list of the original record dicts.
    """
    groups: list[CandidateGroup] = []

    for record in records:
        matched_group = None
        for group in groups:
            if is_same_candidate(record, group):
                matched_group = group
                break

        if matched_group is None:
            groups.append(CandidateGroup(record))
        else:
            matched_group.add(record)

    return [group.records for group in groups]
