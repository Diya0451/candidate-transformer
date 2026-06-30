"""
schema.py (canonical data model)

Defines the canonical candidate profile shape used throughout the
pipeline, after merging. Implemented as dataclasses for simplicity,
zero external dependency at the model layer, and easy JSON
serialization via `asdict`.

Note: this lives in utils.py rather than validator/schema.py because
it's a shared *data model* used by matcher, merger, projector, AND
validator — not a validation concern itself. validator/schema.py
instead holds the JSON Schema document used to validate the
serialized output.
"""

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class Skill:
    """A single normalized skill."""
    name: str


@dataclass
class Location:
    """A structured location, parsed from a free-text string.

    `country` is an ISO 3166-1 alpha-2 code (e.g. "IN", "US") when it
    could be resolved; otherwise None. See normalizer/location.py.
    """
    city: str | None = None
    region: str | None = None
    country: str | None = None  # ISO 3166-1 alpha-2


@dataclass
class Link:
    """A single classified link (e.g. LinkedIn, GitHub, portfolio)."""
    url: str
    type: str | None = None  # "linkedin" | "github" | "twitter" | "other" | ...


@dataclass
class ExperienceEntry:
    """A single work-experience entry."""
    company: str | None = None
    title: str | None = None
    start_date: str | None = None  # YYYY-MM or None
    end_date: str | None = None    # YYYY-MM or None (None = ongoing)


@dataclass
class EducationEntry:
    """A single education entry."""
    school: str | None = None
    degree: str | None = None
    field_of_study: str | None = None
    grad_year: str | None = None


@dataclass
class CandidateProfile:
    """The canonical, merged candidate profile.

    This is the single source of truth produced by the merger stage.
    The projector later reshapes this into whatever output shape the
    runtime config requests; it never mutates this object directly.
    """
    candidate_id: str
    full_name: str | None = None
    emails: list[str] = field(default_factory=list)
    phones: list[str] = field(default_factory=list)
    location: Location | None = None
    links: list[Link] = field(default_factory=list)
    headline: str | None = None
    years_experience: float | None = None
    skills: list[Skill] = field(default_factory=list)
    experience: list[ExperienceEntry] = field(default_factory=list)
    education: list[EducationEntry] = field(default_factory=list)

    # Maps each top-level field name -> the list of every distinct
    # source that contributed to it, ordered highest-priority first,
    # e.g. {"headline": ["linkedin"], "skills": ["linkedin", "recruiter_csv"]}.
    # A single field can legitimately have multiple contributing
    # sources (e.g. an array field merged from several sources, or a
    # scalar field where one source provided the winning value but
    # other sources independently corroborated it).
    provenance: dict[str, list[str]] = field(default_factory=dict)

    # Per-field confidence score in [0.0, 1.0]. See
    # merger/confidence.py for the full algorithm; in short, each
    # field's confidence reflects how many distinct sources
    # corroborated it (and, for matching, how strong the identity
    # signal was).
    field_confidence: dict[str, float] = field(default_factory=dict)

    # Aggregate confidence score in [0.0, 1.0]: the weighted average
    # of field_confidence, weighted by each field's importance to
    # candidate identification/evaluation. See merger/confidence.py.
    overall_confidence: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a plain JSON-compatible dict."""
        return asdict(self)
