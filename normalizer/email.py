"""
email.py

Normalizes and validates email addresses.

Rules:
- Lowercase
- Strip leading/trailing/internal whitespace
- Validate against a pragmatic (not RFC 5322-complete) regex

Invalid or unparseable input returns None rather than raising, so
upstream parsing never crashes on garbage data.
"""

import re

# Pragmatic email regex: good enough to catch the vast majority of
# malformed input (missing @, missing domain, illegal characters)
# without implementing the full RFC 5322 grammar, which is overkill
# for this pipeline's needs.
_EMAIL_REGEX = re.compile(
    r"^[a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+"
    r"@[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
    r"(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)+$"
)


def normalize_email(raw_email: str | None) -> str | None:
    """Normalize and validate a single email address.

    Args:
        raw_email: The raw, possibly messy email string. May be None.

    Returns:
        The lowercased, whitespace-stripped email if it passes
        validation; otherwise None.
    """
    if raw_email is None:
        return None

    # Strip all whitespace (not just leading/trailing) — emails should
    # never legitimately contain spaces, and exports sometimes inject
    # stray spaces or tabs into cells.
    cleaned = "".join(raw_email.split()).lower()

    if not cleaned:
        return None

    if not _EMAIL_REGEX.match(cleaned):
        return None

    return cleaned


def normalize_emails(raw_emails: list[str | None]) -> list[str]:
    """Normalize a list of raw emails, dropping invalid/duplicate entries.

    Order-preserving deduplication: the first valid occurrence wins.

    Args:
        raw_emails: List of raw email strings (may contain None/invalid entries).

    Returns:
        List of unique, normalized, valid emails.
    """
    seen: set[str] = set()
    result: list[str] = []
    for raw in raw_emails:
        normalized = normalize_email(raw)
        if normalized and normalized not in seen:
            seen.add(normalized)
            result.append(normalized)
    return result
