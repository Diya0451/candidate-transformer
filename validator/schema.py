"""
validator/schema.py

Holds the JSON Schema document used to validate the canonical
candidate profile's serialized (dict) form, after merging and before
projection. This is a structural contract: it does NOT re-implement
business rules (those live in matcher/merger); it only catches
shape/type regressions, e.g. a field accidentally becoming a string
instead of a list.
"""

from typing import Any

_LOCATION_SCHEMA: dict[str, Any] = {
    "type": ["object", "null"],
    "properties": {
        "city": {"type": ["string", "null"]},
        "region": {"type": ["string", "null"]},
        # ISO 3166-1 alpha-2 country code, e.g. "IN", "US".
        "country": {"type": ["string", "null"], "minLength": 2, "maxLength": 2},
    },
    "additionalProperties": False,
}

_LINK_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "url": {"type": "string"},
        "type": {"type": ["string", "null"]},
    },
    "required": ["url"],
    "additionalProperties": False,
}

_SKILL_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "name": {"type": "string"},
    },
    "required": ["name"],
    "additionalProperties": False,
}

CANDIDATE_PROFILE_SCHEMA: dict[str, Any] = {
    "$schema": "http://json-schema.org/draft-07/schema#",
    "title": "CandidateProfile",
    "type": "object",
    "required": ["candidate_id", "emails", "phones", "skills", "overall_confidence"],
    "properties": {
        "candidate_id": {"type": "string", "minLength": 1},
        "full_name": {"type": ["string", "null"]},
        "emails": {
            "type": "array",
            "items": {"type": "string"},
        },
        "phones": {
            "type": "array",
            "items": {"type": "string"},
        },
        "location": _LOCATION_SCHEMA,
        "links": {
            "type": "array",
            "items": _LINK_SCHEMA,
        },
        "headline": {"type": ["string", "null"]},
        "years_experience": {"type": ["number", "null"]},
        "skills": {
            "type": "array",
            "items": _SKILL_SCHEMA,
        },
        "experience": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "company": {"type": ["string", "null"]},
                    "title": {"type": ["string", "null"]},
                    "start_date": {"type": ["string", "null"]},
                    "end_date": {"type": ["string", "null"]},
                },
                "additionalProperties": False,
            },
        },
        "education": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "school": {"type": ["string", "null"]},
                    "degree": {"type": ["string", "null"]},
                    "field_of_study": {"type": ["string", "null"]},
                    "grad_year": {"type": ["string", "null"]},
                },
                "additionalProperties": False,
            },
        },
        "provenance": {
            "type": "object",
            "additionalProperties": {
                "type": "array",
                "items": {"type": "string"},
            },
        },
        "field_confidence": {
            "type": "object",
            "additionalProperties": {"type": "number", "minimum": 0.0, "maximum": 1.0},
        },
        "overall_confidence": {
            "type": "number",
            "minimum": 0.0,
            "maximum": 1.0,
        },
    },
    "additionalProperties": False,
}
