"""
merge.py

Merges raw candidate records from multiple sources into canonical
CandidateProfile objects.

Pipeline:
1. Normalize each raw record's scalar/array fields (email, phone,
   skills, dates, location, links) BEFORE matching/merging, so
   matching operates on clean data (e.g. case-insensitive email
   matching) and merged output is already normalized.
2. Cluster records across sources that represent the same real person
   using matcher.cluster_records, which applies the identity-matching
   priority: email > phone > exact name > fuzzy name (see
   matcher/matcher.py for full rules and safety guarantees).
3. For each group, merge fields using deterministic source-priority
   rules, track per-field provenance (every contributing source, not
   just the winner), and compute per-field + overall confidence
   (see merger/confidence.py).

Source priority (highest to lowest trust): linkedin > recruiter_csv > github
"""

import logging
from typing import Any

from matcher.matcher import cluster_records
from merger.confidence import compute_confidence
from merger.experience import merge_experience
from normalizer.dates import normalize_date
from normalizer.email import normalize_emails
from normalizer.links import normalize_links
from normalizer.location import normalize_location
from normalizer.phone import normalize_phones
from normalizer.skills import normalize_skills
from utils import CandidateProfile, EducationEntry, Skill

logger = logging.getLogger(__name__)

# Deterministic source priority: lower index = higher trust.
SOURCE_PRIORITY: list[str] = ["linkedin", "recruiter_csv", "github"]


def _source_rank(source: str) -> int:
    """Return a sort rank for a source name; unknown sources rank lowest."""
    try:
        return SOURCE_PRIORITY.index(source)
    except ValueError:
        return len(SOURCE_PRIORITY)


def _normalize_record(record: dict[str, Any]) -> dict[str, Any]:
    """Apply field-level normalization to a single raw record.

    Returns a new dict; does not mutate the input. Location and links
    are normalized here too (into Location/Link dataclass instances)
    so the merge stage never has to deal with raw strings.
    """
    normalized = dict(record)
    normalized["emails"] = normalize_emails(record.get("emails", []))
    normalized["phones"] = normalize_phones(record.get("phones", []))
    normalized["skills"] = normalize_skills(record.get("skills", []))
    normalized["location"] = normalize_location(record.get("location"))
    normalized["links"] = normalize_links(record.get("links", []))

    normalized_experience = []
    for exp in record.get("experience", []):
        normalized_experience.append({
            **exp,
            "start_date": normalize_date(exp.get("start_date")),
            "end_date": normalize_date(exp.get("end_date")),
        })
    normalized["experience"] = normalized_experience

    # Education grad_year is a bare year string (e.g. "2018"), not a
    # Jan-2023-style month/year date, so it is intentionally left
    # untouched here rather than run through normalize_date.
    normalized["education"] = list(record.get("education", []))

    full_name = record.get("full_name")
    normalized["full_name"] = " ".join(full_name.split()) if full_name else None

    return normalized


def _merge_scalar(
    field_name: str,
    records_by_priority: list[dict[str, Any]],
) -> tuple[Any, list[str]]:
    """Pick the highest-priority non-null value for a scalar field, but
    track EVERY distinct source that supplied a non-null value for it
    (not just the winner), so provenance reflects full corroboration.

    Never overwrites a valid value with null: the first non-null value
    found (in priority order) wins as the surviving value.

    Returns:
        (value, contributing_sources) — contributing_sources is empty
        if no record provided a non-null value.
    """
    value = None
    contributing_sources: list[str] = []
    for record in records_by_priority:
        candidate_value = record.get(field_name)
        if candidate_value is not None and candidate_value != "":
            if value is None:
                value = candidate_value
            source = record["source"]
            if source not in contributing_sources:
                contributing_sources.append(source)
    return value, contributing_sources


def _merge_array_unique(
    field_name: str,
    records_by_priority: list[dict[str, Any]],
) -> tuple[list[Any], list[str]]:
    """Merge an array-valued field uniquely across all records.

    Order: highest-priority source's items first, then lower-priority
    sources' novel items appended. Deduplicates by equality.

    Provenance lists every source that contributed at least one item
    to the merged array, in priority order.
    """
    merged: list[Any] = []
    seen: set[str] = set()
    contributing_sources: list[str] = []

    for record in records_by_priority:
        items = record.get(field_name) or []
        for item in items:
            key = str(item)
            if key not in seen:
                seen.add(key)
                merged.append(item)
        if items:
            contributing_sources.append(record["source"])

    return merged, contributing_sources


def _merge_education(
    records_by_priority: list[dict[str, Any]],
) -> tuple[list[EducationEntry], list[str]]:
    """Merge education entries uniquely (by school+degree)."""
    merged: list[EducationEntry] = []
    seen: set[tuple[Any, Any]] = set()
    contributing_sources: list[str] = []

    for record in records_by_priority:
        entries = record.get("education") or []
        for entry in entries:
            dedup_key = (entry.get("school"), entry.get("degree"))
            if dedup_key not in seen:
                seen.add(dedup_key)
                merged.append(EducationEntry(
                    school=entry.get("school"),
                    degree=entry.get("degree"),
                    field_of_study=entry.get("field_of_study"),
                    grad_year=entry.get("grad_year"),
                ))
        if entries:
            contributing_sources.append(record["source"])

    return merged, contributing_sources


def _merge_group(group_records: list[dict[str, Any]], candidate_id: str) -> CandidateProfile:
    """Merge all records in a matched group into one CandidateProfile."""
    # Sort by source priority so "first non-null wins" naturally
    # respects LinkedIn > Recruiter CSV > GitHub.
    records_by_priority = sorted(group_records, key=lambda r: _source_rank(r["source"]))

    provenance: dict[str, list[str]] = {}

    full_name, src = _merge_scalar("full_name", records_by_priority)
    if src:
        provenance["full_name"] = src

    location_raw, src = _merge_scalar("location", records_by_priority)
    if src:
        provenance["location"] = src

    headline, src = _merge_scalar("headline", records_by_priority)
    if src:
        provenance["headline"] = src

    years_experience, src = _merge_scalar("years_experience", records_by_priority)
    if src:
        provenance["years_experience"] = src

    emails, src = _merge_array_unique("emails", records_by_priority)
    if src:
        provenance["emails"] = src

    phones, src = _merge_array_unique("phones", records_by_priority)
    if src:
        provenance["phones"] = src

    links, src = _merge_array_unique("links", records_by_priority)
    if src:
        provenance["links"] = src

    skill_names, src = _merge_array_unique("skills", records_by_priority)
    skills = [Skill(name=name) for name in skill_names]
    if src:
        provenance["skills"] = src

    experience, src = merge_experience(records_by_priority)
    if src:
        provenance["experience"] = src

    education, src = _merge_education(records_by_priority)
    if src:
        provenance["education"] = src

    field_confidence, overall_confidence = compute_confidence(provenance)

    return CandidateProfile(
        candidate_id=candidate_id,
        full_name=full_name,
        emails=emails,
        phones=phones,
        location=location_raw,
        links=links,
        headline=headline,
        years_experience=years_experience,
        skills=skills,
        experience=experience,
        education=education,
        provenance=provenance,
        field_confidence=field_confidence,
        overall_confidence=overall_confidence,
    )


def merge_candidates(raw_records: list[dict[str, Any]]) -> list[CandidateProfile]:
    """Normalize, match, and merge raw candidate records from all sources
    into a list of canonical CandidateProfile objects.

    Args:
        raw_records: Flat list of raw candidate dicts from all parsers
            combined (each must have a "source" key).

    Returns:
        List of merged CandidateProfile objects, one per distinct
        real-world candidate detected across sources.
    """
    normalized_records = [_normalize_record(r) for r in raw_records]

    groups = cluster_records(normalized_records)

    profiles: list[CandidateProfile] = []
    for index, group_records in enumerate(groups, start=1):
        # Prefer a stable, human-readable candidate_id from the recruiter
        # CSV's own ID if present in the group; otherwise synthesize one.
        candidate_id = None
        for record in sorted(group_records, key=lambda r: _source_rank(r["source"])):
            if record.get("source") == "recruiter_csv" and record.get("source_candidate_id"):
                candidate_id = record["source_candidate_id"]
                break
        if candidate_id is None:
            candidate_id = f"GEN-{index:04d}"

        profile = _merge_group(group_records, candidate_id)
        profiles.append(profile)
        distinct_sources = sorted({r["source"] for r in group_records})
        logger.info(
            "Merged candidate %s from %d source(s): %s (overall_confidence=%.2f)",
            candidate_id, len(distinct_sources), distinct_sources, profile.overall_confidence,
        )

    return profiles
