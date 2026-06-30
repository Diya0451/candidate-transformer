"""
validator/validator.py

Validates a candidate profile dict against the canonical JSON Schema
defined in validator/schema.py. Raises a readable ProfileValidationError
on failure rather than letting raw jsonschema exceptions (which can be
verbose/cryptic) bubble up.
"""

import logging
from typing import Any

import jsonschema

from validator.schema import CANDIDATE_PROFILE_SCHEMA

logger = logging.getLogger(__name__)


class ProfileValidationError(Exception):
    """Raised when a candidate profile fails schema validation.

    Carries a human-readable message describing exactly which field
    failed and why, suitable for surfacing in logs or API error responses.
    """


def validate_profile(profile_dict: dict[str, Any]) -> None:
    """Validate a single candidate profile dict against the canonical schema.

    Args:
        profile_dict: The serialized candidate profile (e.g. from
            CandidateProfile.to_dict()).

    Raises:
        ProfileValidationError: If the profile does not conform to the
            schema. The error message identifies the offending field
            path and the reason.
    """
    validator = jsonschema.Draft7Validator(CANDIDATE_PROFILE_SCHEMA)
    errors = sorted(validator.iter_errors(profile_dict), key=lambda e: list(e.path))

    if not errors:
        return

    candidate_id = profile_dict.get("candidate_id", "<unknown>")
    messages = []
    for error in errors:
        field_path = ".".join(str(p) for p in error.path) or "<root>"
        messages.append(f"field '{field_path}': {error.message}")

    readable = "; ".join(messages)
    raise ProfileValidationError(
        f"Validation failed for candidate_id={candidate_id!r}: {readable}"
    )


def validate_profiles(profile_dicts: list[dict[str, Any]]) -> list[str]:
    """Validate a batch of candidate profiles.

    Unlike validate_profile, this does NOT raise on individual
    failures — it collects readable error messages so the pipeline can
    report all problems at once rather than failing on the first bad
    record. The caller decides whether to treat any failures as fatal.

    Args:
        profile_dicts: List of serialized candidate profile dicts.

    Returns:
        List of readable error message strings (empty if all valid).
    """
    errors: list[str] = []
    for profile_dict in profile_dicts:
        try:
            validate_profile(profile_dict)
        except ProfileValidationError as exc:
            logger.warning(str(exc))
            errors.append(str(exc))
    return errors
