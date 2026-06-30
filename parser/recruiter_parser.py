"""
recruiter_parser.py

Parses the recruiter CSV (structured source) into a list of raw,
unnormalized candidate dictionaries with consistent keys.

This module is intentionally "dumb" about normalization — it only
handles CSV-specific concerns (delimiters, blank cells, multi-value
cells) and emits a generic intermediate shape that downstream stages
(normalizer, merger) can consume regardless of which source produced it.
"""

import csv
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# Recruiter CSVs commonly use ';' or ',' to separate multiple skills
# within a single cell. We support both to be resilient to export variance.
SKILL_DELIMITERS = (";", ",")


def _split_skills(raw_skills: str) -> list[str]:
    """Split a raw skills cell into a list of individual skill strings.

    Handles empty cells and either delimiter gracefully. Does NOT
    normalize casing/aliases — that's the normalizer's job.
    """
    if not raw_skills or not raw_skills.strip():
        return []

    delimiter = ";" if ";" in raw_skills else ","
    parts = [s.strip() for s in raw_skills.split(delimiter)]
    return [p for p in parts if p]


def _none_if_blank(value: str | None) -> str | None:
    """Convert empty/whitespace-only strings to None for consistency."""
    if value is None:
        return None
    stripped = value.strip()
    return stripped if stripped else None


def _row_to_candidate(row: dict[str, str]) -> dict[str, Any]:
    """Convert a single CSV row into the generic raw-candidate shape.

    The output intentionally mirrors the shape produced by other
    parsers (e.g. linkedin_parser) so the merger can treat all
    sources uniformly: a flat dict of scalar/array fields, plus
    single-item `experience` and `education` lists built from the
    row's flat columns.
    """
    candidate_id = _none_if_blank(row.get("candidate_id"))
    full_name = _none_if_blank(row.get("full_name"))
    email = _none_if_blank(row.get("email"))
    phone = _none_if_blank(row.get("phone"))
    location = _none_if_blank(row.get("location"))
    headline = _none_if_blank(row.get("headline"))
    years_experience_raw = _none_if_blank(row.get("years_experience"))
    skills = _split_skills(row.get("skills", ""))

    # Build a single experience entry from flat columns, if any company/title present.
    experience: list[dict[str, Any]] = []
    company = _none_if_blank(row.get("company"))
    title = _none_if_blank(row.get("title"))
    if company or title:
        experience.append({
            "company": company,
            "title": title,
            "start_date": _none_if_blank(row.get("start_date")),
            "end_date": _none_if_blank(row.get("end_date")),
        })

    # Build a single education entry from flat columns, if any school present.
    education: list[dict[str, Any]] = []
    school = _none_if_blank(row.get("school"))
    if school:
        education.append({
            "school": school,
            "degree": _none_if_blank(row.get("degree")),
            "field_of_study": _none_if_blank(row.get("field_of_study")),
            "grad_year": _none_if_blank(row.get("grad_year")),
        })

    years_experience: float | None = None
    if years_experience_raw is not None:
        try:
            years_experience = float(years_experience_raw)
        except ValueError:
            logger.warning(
                "Could not parse years_experience=%r for candidate_id=%r; setting to None",
                years_experience_raw, candidate_id,
            )

    return {
        "source": "recruiter_csv",
        "source_candidate_id": candidate_id,
        "full_name": full_name,
        "emails": [email] if email else [],
        "phones": [phone] if phone else [],
        "location": location,
        "links": [],
        "headline": headline,
        "years_experience": years_experience,
        "skills": skills,
        "experience": experience,
        "education": education,
    }


def parse_recruiter_csv(file_path: str | Path) -> list[dict[str, Any]]:
    """Parse a recruiter CSV file into a list of raw candidate dicts.

    Never raises on row-level issues (malformed numbers, blank fields) —
    individual row problems are logged and degrade gracefully to None.
    A missing or unreadable file raises FileNotFoundError, since that's
    a pipeline-configuration error that should NOT be silently swallowed.

    Args:
        file_path: Path to the recruiter CSV file.

    Returns:
        List of raw candidate dicts, one per CSV row.
    """
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"Recruiter CSV not found: {path}")

    candidates: list[dict[str, Any]] = []
    with path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row_number, row in enumerate(reader, start=2):  # header is row 1
            try:
                candidates.append(_row_to_candidate(row))
            except Exception as exc:  # noqa: BLE001 - intentional broad catch for resilience
                logger.warning("Skipping malformed CSV row %d: %s", row_number, exc)
                continue

    logger.info("Parsed %d candidate(s) from recruiter CSV: %s", len(candidates), path)
    return candidates
