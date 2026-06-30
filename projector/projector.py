"""
projector/projector.py

Reshapes a canonical candidate profile dict into the final output
shape, driven entirely by a runtime config (see config/config.json).

Supports:
- Selecting a subset of fields (by path, including array indexing
  like "emails[0]")
- Renaming fields in the output
- Toggling provenance/confidence inclusion
- A missing-value strategy: "null" | "omit" | "error"

This is intentionally the ONLY layer that knows about output shape.
Upstream stages (merger) never need to change when a new output
contract is required — only the config does.
"""

import logging
import re
from typing import Any

logger = logging.getLogger(__name__)

# Matches a path segment with an optional array index, e.g. "emails[0]" -> ("emails", 0)
_PATH_SEGMENT_PATTERN = re.compile(r"^([a-zA-Z_][a-zA-Z0-9_]*)(?:\[(\d+)\])?$")


class ProjectionError(Exception):
    """Raised when on_missing == "error" and a configured field is missing,
    or when the config itself is malformed.
    """


def _parse_path(path: str) -> tuple[str, int | None]:
    """Parse a single-segment field path like "emails[0]" into (field, index).

    Note: this implementation supports exactly one level of array
    indexing on a top-level field, which covers every case in our
    canonical schema (no nested arrays-of-arrays). A deeper path
    grammar would be straightforward to add but is unnecessary here.
    """
    match = _PATH_SEGMENT_PATTERN.match(path.strip())
    if not match:
        raise ProjectionError(f"Invalid field path in config: {path!r}")
    field_name, index_str = match.groups()
    index = int(index_str) if index_str is not None else None
    return field_name, index


def _resolve_value(profile_dict: dict[str, Any], path: str) -> tuple[Any, bool]:
    """Resolve a config field path against the profile dict.

    Returns:
        (value, was_present) — was_present is False if the field name
        doesn't exist on the profile at all, or an array index is out
        of range; in both cases value is None.
    """
    field_name, index = _parse_path(path)

    if field_name not in profile_dict:
        return None, False

    raw_value = profile_dict[field_name]

    if index is None:
        return raw_value, True

    if not isinstance(raw_value, list):
        logger.warning(
            "Config path %r expects an array on field %r but found %s",
            path, field_name, type(raw_value).__name__,
        )
        return None, False

    if index < 0 or index >= len(raw_value):
        return None, False

    return raw_value[index], True


def _output_key(field_config: dict[str, Any]) -> str:
    """Determine the output key for a field config entry: explicit
    `rename` if provided, otherwise the path's field-name segment
    (stripping any array index, e.g. "emails[0]" -> "emails").
    """
    if "rename" in field_config and field_config["rename"]:
        return field_config["rename"]
    field_name, _ = _parse_path(field_config["path"])
    return field_name


def project_profile(
    profile_dict: dict[str, Any],
    config: dict[str, Any],
) -> dict[str, Any]:
    """Project a single canonical profile dict into the configured output shape.

    Args:
        profile_dict: The serialized canonical CandidateProfile.
        config: The runtime projection config (see config/config.json).

    Returns:
        The projected output dict.

    Raises:
        ProjectionError: If on_missing == "error" and a configured
            field is missing/unavailable, or the config is malformed.
    """
    on_missing = config.get("on_missing", "null")
    if on_missing not in {"null", "omit", "error"}:
        raise ProjectionError(f"Invalid on_missing strategy in config: {on_missing!r}")

    field_configs = config.get("fields", [])
    if not field_configs:
        raise ProjectionError("Config must specify at least one field under 'fields'")

    output: dict[str, Any] = {}

    for field_config in field_configs:
        if "path" not in field_config:
            raise ProjectionError(f"Field config missing required 'path': {field_config!r}")

        path = field_config["path"]
        output_key = _output_key(field_config)
        value, was_present = _resolve_value(profile_dict, path)

        if not was_present or value is None:
            if on_missing == "omit":
                continue
            if on_missing == "error":
                raise ProjectionError(
                    f"Required field '{path}' is missing for "
                    f"candidate_id={profile_dict.get('candidate_id', '<unknown>')!r}"
                )
            # on_missing == "null"
            output[output_key] = None
            continue

        output[output_key] = value

    if config.get("include_provenance", False):
        output["provenance"] = profile_dict.get("provenance", {})

    if config.get("include_confidence", False):
        output["overall_confidence"] = profile_dict.get("overall_confidence")

    if config.get("include_field_confidence", False):
        output["field_confidence"] = profile_dict.get("field_confidence", {})

    return output


def project_profiles(
    profile_dicts: list[dict[str, Any]],
    config: dict[str, Any],
) -> list[dict[str, Any]]:
    """Project a batch of canonical profiles into the configured output shape.

    Args:
        profile_dicts: List of serialized canonical CandidateProfile dicts.
        config: The runtime projection config.

    Returns:
        List of projected output dicts, in the same order as input.
    """
    return [project_profile(p, config) for p in profile_dicts]
