"""
normalizer/links.py

Classifies raw link URLs into structured Link(url, type) entries,
e.g. tagging "https://linkedin.com/in/x" as type "linkedin" and
"https://github.com/x" as type "github", so downstream consumers
don't have to re-parse URLs to know what a link points to.

Unrecognized domains get type "other" rather than being dropped —
a link is still useful even if we can't classify it.
"""

from urllib.parse import urlparse

from utils import Link

# Domain substring -> link type. Checked in order; first match wins.
_DOMAIN_TYPES: list[tuple[str, str]] = [
    ("linkedin.com", "linkedin"),
    ("github.com", "github"),
    ("twitter.com", "twitter"),
    ("x.com", "twitter"),
    ("stackoverflow.com", "stackoverflow"),
    ("medium.com", "portfolio"),
]


def classify_link(raw_url: str | None) -> Link | None:
    """Classify a single raw URL into a structured Link.

    Args:
        raw_url: The raw URL string. May be None.

    Returns:
        A Link dataclass instance, or None if input was empty/blank.
    """
    if raw_url is None:
        return None

    cleaned = raw_url.strip()
    if not cleaned:
        return None

    host = urlparse(cleaned if "://" in cleaned else f"//{cleaned}").netloc.lower()
    link_type = "other"
    for domain, type_name in _DOMAIN_TYPES:
        if domain in host:
            link_type = type_name
            break

    return Link(url=cleaned, type=link_type)


def normalize_links(raw_links: list[str | None]) -> list[Link]:
    """Classify a list of raw URLs, dropping blanks and de-duplicating by URL.

    Order-preserving deduplication: the first occurrence wins.

    Args:
        raw_links: List of raw URL strings (may contain None/blank entries).

    Returns:
        List of unique, classified Link instances.
    """
    seen: set[str] = set()
    result: list[Link] = []
    for raw in raw_links:
        link = classify_link(raw)
        if link and link.url not in seen:
            seen.add(link.url)
            result.append(link)
    return result
