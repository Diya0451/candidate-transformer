"""
skills.py

Normalizes raw skill strings into a canonical form using an alias
mapping (e.g. "nodejs", "Node JS", "node.js" -> "Node.js").

Unknown skills (no alias match) are passed through with simple
title-casing cleanup rather than dropped, since an unrecognized skill
is still useful signal — we just can't canonicalize its exact casing.
"""

import re

# Canonical skill name -> set of known raw aliases (lowercased, whitespace-
# and punctuation-insensitive at lookup time; see _normalize_key).
# This is intentionally a small curated seed list; in production this
# would likely be backed by a database table or external taxonomy service.
_CANONICAL_SKILLS: dict[str, list[str]] = {
    "Node.js": ["nodejs", "node js", "node.js", "node"],
    "C++": ["cpp", "c++", "c plus plus"],
    "C#": ["csharp", "c#", "c sharp"],
    "JavaScript": ["javascript", "js", "java script"],
    "TypeScript": ["typescript", "ts"],
    "Python": ["python", "py"],
    "Java": ["java"],
    "SQL": ["sql"],
    "Git": ["git"],
    "Docker": ["docker"],
    "Kubernetes": ["kubernetes", "k8s"],
    "React": ["react", "react.js", "reactjs"],
    "CSS": ["css"],
    "HTML": ["html"],
    "System Design": ["system design"],
    "AWS": ["aws", "amazon web services"],
}


def _normalize_key(raw: str) -> str:
    """Produce a lookup key: lowercase, strip, collapse internal whitespace
    and remove punctuation EXCEPT '+' and '#' (which are meaningful in
    C++ / C#), so 'Node JS', 'node.js', 'nodejs' all map to the same key.
    """
    lowered = raw.strip().lower()
    # Replace any character that's not alphanumeric, '+', '#', or whitespace.
    stripped_punct = re.sub(r"[^a-z0-9+#\s]", " ", lowered)
    collapsed = " ".join(stripped_punct.split())
    return collapsed


# Build a reverse lookup: normalized alias key -> canonical name.
# Built once at import time for O(1) lookups.
_ALIAS_TO_CANONICAL: dict[str, str] = {}
for _canonical, _aliases in _CANONICAL_SKILLS.items():
    for _alias in _aliases:
        _ALIAS_TO_CANONICAL[_normalize_key(_alias)] = _canonical
    # Also map the canonical name itself, in case it appears verbatim.
    _ALIAS_TO_CANONICAL[_normalize_key(_canonical)] = _canonical


def _fallback_title_case(raw: str) -> str:
    """Best-effort cleanup for skills with no known canonical mapping.

    Strips whitespace and applies title-casing per word, while leaving
    already-capitalized acronym-like tokens (all-uppercase, len <= 5)
    alone to avoid mangling things like "CI/CD" into "Ci/Cd".
    """
    cleaned = " ".join(raw.split())
    words = cleaned.split(" ")
    result_words = []
    for word in words:
        if word.isupper() and len(word) <= 5:
            result_words.append(word)
        else:
            result_words.append(word.capitalize())
    return " ".join(result_words)


def normalize_skill(raw_skill: str | None) -> str | None:
    """Normalize a single raw skill string to its canonical form.

    Args:
        raw_skill: The raw skill string. May be None.

    Returns:
        The canonical skill name if a mapping exists, otherwise a
        best-effort cleaned-up version of the original. None if input
        is None/blank.
    """
    if raw_skill is None:
        return None

    cleaned = raw_skill.strip()
    if not cleaned:
        return None

    key = _normalize_key(cleaned)
    if key in _ALIAS_TO_CANONICAL:
        return _ALIAS_TO_CANONICAL[key]

    return _fallback_title_case(cleaned)


def normalize_skills(raw_skills: list[str | None]) -> list[str]:
    """Normalize a list of raw skills, deduplicating canonical names.

    Order-preserving deduplication: the first occurrence's position wins.

    Args:
        raw_skills: List of raw skill strings (may contain None/blank entries).

    Returns:
        List of unique, canonical skill names.
    """
    seen: set[str] = set()
    result: list[str] = []
    for raw in raw_skills:
        normalized = normalize_skill(raw)
        if normalized and normalized not in seen:
            seen.add(normalized)
            result.append(normalized)
    return result
