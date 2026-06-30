"""
dates.py

Normalizes date strings into YYYY-MM format.

Rules:
- "Jan 2023" -> "2023-01"
- "2023-01" (already normalized) -> "2023-01" (idempotent)
- "Present" / "Current" / "" / None -> None (ongoing / open-ended)

Unparseable dates return None rather than raising.
"""

import logging
import re

logger = logging.getLogger(__name__)

_MONTH_ABBR_TO_NUM: dict[str, str] = {
    "jan": "01", "feb": "02", "mar": "03", "apr": "04",
    "may": "05", "jun": "06", "jul": "07", "aug": "08",
    "sep": "09", "oct": "10", "nov": "11", "dec": "12",
}

# Matches forms like "Jan 2023", "January 2023", "jan2023"
_MONTH_YEAR_PATTERN = re.compile(
    r"^([a-zA-Z]{3,9})\.?\s*(\d{4})$"
)

# Matches an already-normalized "YYYY-MM" string.
_ISO_YEAR_MONTH_PATTERN = re.compile(r"^(\d{4})-(\d{2})$")

# Matches a bare year, e.g. "2023" (used as a fallback, assumes January).
_YEAR_ONLY_PATTERN = re.compile(r"^(\d{4})$")

# Values that represent "ongoing"/no end date.
_PRESENT_VALUES = {"present", "current", "currently", "ongoing", "now", "till date", "to date"}


def normalize_date(raw_date: str | None) -> str | None:
    """Normalize a raw date string to YYYY-MM format.

    Args:
        raw_date: The raw date string (e.g. "Jan 2023", "2023-01",
            "Present", or None).

    Returns:
        A "YYYY-MM" formatted string, or None if the date represents
        an open-ended/ongoing period or could not be parsed.
    """
    if raw_date is None:
        return None

    cleaned = raw_date.strip()
    if not cleaned:
        return None

    if cleaned.lower() in _PRESENT_VALUES:
        return None

    iso_match = _ISO_YEAR_MONTH_PATTERN.match(cleaned)
    if iso_match:
        year, month = iso_match.groups()
        if 1 <= int(month) <= 12:
            return f"{year}-{month}"
        logger.debug("Invalid month in ISO-formatted date %r", raw_date)
        return None

    month_year_match = _MONTH_YEAR_PATTERN.match(cleaned)
    if month_year_match:
        month_raw, year = month_year_match.groups()
        month_key = month_raw.lower()[:3]
        month_num = _MONTH_ABBR_TO_NUM.get(month_key)
        if month_num:
            return f"{year}-{month_num}"
        logger.debug("Unrecognized month name %r in date %r", month_raw, raw_date)
        return None

    year_only_match = _YEAR_ONLY_PATTERN.match(cleaned)
    if year_only_match:
        (year,) = year_only_match.groups()
        return f"{year}-01"

    logger.debug("Could not parse date %r", raw_date)
    return None
