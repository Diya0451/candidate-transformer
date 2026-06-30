"""
phone.py

Normalizes phone numbers to E.164 format using the `phonenumbers` library.

Rules:
- Parse with a default region (India, since our sample data is India-centric)
  for numbers that don't include a country code.
- Validate the parsed number.
- Output in E.164 format (e.g. +919876543210).

Invalid or unparseable input returns None rather than raising.
"""

import logging

import phonenumbers
from phonenumbers import NumberParseException

logger = logging.getLogger(__name__)

# Default region used when a raw phone number has no explicit country code.
# This is a pipeline-level assumption documented here and in the README;
# in a true multi-region deployment this would come from candidate
# location/locale metadata instead of a hardcoded constant.
DEFAULT_REGION = "IN"


def normalize_phone(raw_phone: str | None, default_region: str = DEFAULT_REGION) -> str | None:
    """Normalize a single phone number to E.164 format.

    Args:
        raw_phone: The raw, possibly messy phone string. May be None.
        default_region: ISO 3166-1 alpha-2 region code used when the
            number has no explicit country code (e.g. "IN", "US").

    Returns:
        The E.164-formatted phone number (e.g. "+919876543210") if
        valid; otherwise None.
    """
    if raw_phone is None:
        return None

    cleaned = raw_phone.strip()
    if not cleaned:
        return None

    try:
        parsed = phonenumbers.parse(cleaned, default_region)
    except NumberParseException as exc:
        logger.debug("Could not parse phone %r: %s", raw_phone, exc)
        return None

    if not phonenumbers.is_valid_number(parsed):
        logger.debug("Phone %r parsed but is not a valid number", raw_phone)
        return None

    return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)


def normalize_phones(
    raw_phones: list[str | None], default_region: str = DEFAULT_REGION
) -> list[str]:
    """Normalize a list of raw phone numbers, dropping invalid/duplicate entries.

    Order-preserving deduplication: the first valid occurrence wins.

    Args:
        raw_phones: List of raw phone strings (may contain None/invalid entries).
        default_region: ISO 3166-1 alpha-2 region code for numbers without
            an explicit country code.

    Returns:
        List of unique, normalized, valid E.164 phone numbers.
    """
    seen: set[str] = set()
    result: list[str] = []
    for raw in raw_phones:
        normalized = normalize_phone(raw, default_region)
        if normalized and normalized not in seen:
            seen.add(normalized)
            result.append(normalized)
    return result
