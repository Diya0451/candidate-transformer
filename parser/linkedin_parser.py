"""
linkedin_parser.py

Parses the LinkedIn JSON export (unstructured source) into a list of
raw, unnormalized candidate dictionaries with consistent keys.

Like recruiter_parser.py, this module only handles source-specific
flattening (nested contact/positions/education objects) and emits the
same generic intermediate shape used across all sources. Normalization
(email casing, phone E.164, skill aliasing, date formats) is deliberately
NOT done here — that's the normalizer's responsibility.
"""

import json
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


def _none_if_blank(value: Any) -> Any:
    """Convert empty/whitespace-only strings to None; pass through other types."""
    if value is None:
        return None
    if isinstance(value, str):
        stripped = value.strip()
        return stripped if stripped else None
    return value


def _normalize_whitespace(value: str | None) -> str | None:
    """Collapse internal multi-spaces (e.g. 'Rohan  Verma' -> 'Rohan Verma')."""
    if value is None:
        return None
    return " ".join(value.split())


def _parse_position(position: dict[str, Any]) -> dict[str, Any]:
    """Flatten a single LinkedIn position entry into our experience shape."""
    return {
        "company": _none_if_blank(position.get("company")),
        "title": _none_if_blank(position.get("title")),
        "start_date": _none_if_blank(position.get("start")),
        "end_date": _none_if_blank(position.get("end")),
    }


def _parse_education_entry(entry: dict[str, Any]) -> dict[str, Any]:
    """Flatten a single LinkedIn education entry into our education shape."""
    grad_year = entry.get("end_year")
    return {
        "school": _none_if_blank(entry.get("school")),
        "degree": _none_if_blank(entry.get("degree")),
        "field_of_study": _none_if_blank(entry.get("field")),
        "grad_year": str(grad_year) if grad_year is not None else None,
    }


def _record_to_candidate(record: dict[str, Any]) -> dict[str, Any]:
    """Convert a single LinkedIn JSON record into the generic raw-candidate shape."""
    profile_id = _none_if_blank(record.get("profile_id"))
    full_name = _normalize_whitespace(_none_if_blank(record.get("name")))

    contact = record.get("contact") or {}
    email = _none_if_blank(contact.get("email"))
    phone = _none_if_blank(contact.get("phone"))

    location = _none_if_blank(record.get("geo"))
    headline = _none_if_blank(record.get("headline"))

    raw_links = record.get("links") or []
    links = [link for link in (_none_if_blank(l) for l in raw_links) if link]

    raw_skills = record.get("skills") or []
    skills = [skill for skill in (_none_if_blank(s) for s in raw_skills) if skill]

    raw_positions = record.get("positions") or []
    experience = [_parse_position(p) for p in raw_positions if p]

    raw_education = record.get("education") or []
    education = [_parse_education_entry(e) for e in raw_education if e]

    return {
        "source": "linkedin",
        "source_candidate_id": profile_id,
        "full_name": full_name,
        "emails": [email] if email else [],
        "phones": [phone] if phone else [],
        "location": location,
        "links": links,
        "headline": headline,
        # LinkedIn export has no direct years_experience field; left for
        # the merger/derivation stage to compute from experience dates
        # if needed. Explicit None here, not a guess.
        "years_experience": None,
        "skills": skills,
        "experience": experience,
        "education": education,
    }


def parse_linkedin_json(file_path: str | Path) -> list[dict[str, Any]]:
    """Parse a LinkedIn JSON export into a list of raw candidate dicts.

    Never raises on record-level issues (a malformed single record is
    logged and skipped). A missing file or invalid top-level JSON raises
    an exception, since that's a pipeline-configuration error.

    Args:
        file_path: Path to the LinkedIn JSON file.

    Returns:
        List of raw candidate dicts, one per LinkedIn record.
    """
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"LinkedIn JSON not found: {path}")

    with path.open(encoding="utf-8") as f:
        try:
            data = json.load(f)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON in LinkedIn file {path}: {exc}") from exc

    if not isinstance(data, list):
        raise ValueError(
            f"Expected LinkedIn JSON file {path} to contain a top-level array, "
            f"got {type(data).__name__}"
        )

    candidates: list[dict[str, Any]] = []
    for index, record in enumerate(data):
        if not isinstance(record, dict):
            logger.warning("Skipping non-object LinkedIn record at index %d", index)
            continue
        try:
            candidates.append(_record_to_candidate(record))
        except Exception as exc:  # noqa: BLE001 - intentional broad catch for resilience
            logger.warning("Skipping malformed LinkedIn record at index %d: %s", index, exc)
            continue

    logger.info("Parsed %d candidate(s) from LinkedIn JSON: %s", len(candidates), path)
    return candidates
