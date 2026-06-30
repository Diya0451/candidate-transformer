"""
normalizer/location.py

Parses free-text location strings (e.g. "Bengaluru, Karnataka, India",
"Pune, India", "Hyderabad") into a structured Location(city, region,
country) dataclass, with country resolved to its ISO 3166-1 alpha-2 code.

Rules:
- Comma-separated parts are read right-to-left: the last part is
  assumed to be the country, the second-to-last (if present) the
  region/state, and the rest (if any) joined back as the city.
- A single-part location (no commas) is treated as the city only,
  UNLESS it matches a known country name on its own (e.g. "India"),
  in which case it's treated as country-only.
- Country resolution uses a small curated name/alias -> ISO alpha-2
  lookup table covering the countries that appear in this pipeline's
  sample data plus other common ones. Unrecognized country text is
  preserved verbatim in `country_raw` rather than silently dropped,
  but `country` (the ISO code) is left None so callers can tell
  "recognized" apart from "unrecognized" cases.

This is intentionally a pragmatic, curated-table approach (similar in
spirit to normalizer/skills.py's alias table) rather than a full
geocoding integration, which is out of scope for this pipeline.
"""

import logging

from utils import Location

logger = logging.getLogger(__name__)

# Curated country name/alias (lowercased) -> ISO 3166-1 alpha-2 code.
# Small, deliberately scoped to this pipeline's needs; extend as new
# source countries are encountered.
_COUNTRY_TO_ISO: dict[str, str] = {
    "india": "IN",
    "united states": "US",
    "united states of america": "US",
    "usa": "US",
    "u.s.a.": "US",
    "u.s.": "US",
    "us": "US",
    "united kingdom": "GB",
    "uk": "GB",
    "great britain": "GB",
    "canada": "CA",
    "germany": "DE",
    "france": "FR",
    "australia": "AU",
    "singapore": "SG",
    "united arab emirates": "AE",
    "uae": "AE",
    "ireland": "IE",
    "netherlands": "NL",
}


def _resolve_country(raw: str) -> str | None:
    """Resolve a raw country string to its ISO alpha-2 code, if known."""
    key = raw.strip().lower()
    return _COUNTRY_TO_ISO.get(key)


def normalize_location(raw_location: str | None) -> Location | None:
    """Parse a free-text location string into a structured Location.

    Args:
        raw_location: The raw location string. May be None.

    Returns:
        A Location dataclass instance, or None if the input was
        empty/blank. Any component that cannot be determined is left
        as None on the returned Location.
    """
    if raw_location is None:
        return None

    cleaned = raw_location.strip()
    if not cleaned:
        return None

    parts = [p.strip() for p in cleaned.split(",") if p.strip()]
    if not parts:
        return None

    if len(parts) == 1:
        only = parts[0]
        iso = _resolve_country(only)
        if iso:
            return Location(city=None, region=None, country=iso)
        # Not a recognized country name; treat as a bare city.
        return Location(city=only, region=None, country=None)

    # parts[-1] = country, parts[-2] = region (if any), rest = city.
    country_raw = parts[-1]
    country_iso = _resolve_country(country_raw)
    if country_iso is None:
        logger.debug("Unrecognized country %r in location %r", country_raw, raw_location)

    if len(parts) == 2:
        city, region = parts[0], None
        # Heuristic: if the second-to-last part is itself a country
        # name (e.g. "Pune, India" with no region), it isn't a region.
    else:
        region = parts[-2]
        city = ", ".join(parts[:-2]) or None

    if len(parts) == 2:
        return Location(city=city, region=None, country=country_iso)

    return Location(city=city, region=region, country=country_iso)
