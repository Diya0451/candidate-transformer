# Technical Design Document: Multi-Source Candidate Data Transformer

## Problem Statement

Candidate data relevant to a single real person is scattered across
independent systems (an ATS/recruiter export, a LinkedIn profile, optionally
GitHub), each with different schemas, different completeness, and
occasionally conflicting facts. Downstream consumers (search, ranking,
matching systems) need one canonical, trustworthy profile per candidate,
with visibility into *which source* each fact came from and *how confident*
we are in the merged result, without the pipeline crashing on the inevitable
messy, partial, or malformed input typical of real-world exports.

## Architecture Diagram

```
recruiter.csv ─► RecruiterParser ─┐
                                    ├─► [raw records, generic shape] ─► Normalize
linkedin.json ─► LinkedInParser  ─┘    (email/phone/skills/dates/location/links)
                                                                              │
                                                                              ▼
                                                                  Matcher (email >
                                                                  phone > exact name
                                                                  > fuzzy name)
                                                                              │
                                                                              ▼
                                                                  Merger (field merge +
                                                                  multi-source provenance
                                                                  + per-field/overall
                                                                  confidence)
                                                                              │
                                                                              ▼
                                                                  CandidateProfile[]
                                                                              │
                                                                              ▼
                                                                    Validator (JSON
                                                                    Schema, readable
                                                                    errors)
                                                                              │
                                                                              ▼
                                                              Projector (config.json
                                                              driven: select / rename
                                                              / provenance toggle /
                                                              confidence toggles /
                                                              missing-value strategy)
                                                                              │
                                                                              ▼
                                                              output/candidates.json
```

## Pipeline

1. **Parse** — each source has a dedicated parser
   (`parser/recruiter_parser.py`, `parser/linkedin_parser.py`) that knows
   only that source's quirks (CSV delimiters vs nested JSON) and emits a
   shared, generic intermediate dict shape. Parsers never normalize values;
   they only flatten structure.
2. **Normalize** — applied inside the merge stage, per-field, via
   `normalizer/{email,phone,skills,dates,location,links}.py`. Each
   normalizer is a pure function: garbage in → `None` out, never an
   exception. `location.py` parses free text into a structured
   `Location(city, region, country)` with country resolved to ISO
   3166-1 alpha-2; `links.py` classifies URLs into `Link(url, type)`.
3. **Match** — `matcher/matcher.py` clusters normalized records that
   represent the same real candidate, applying the priority email >
   phone > exact name > fuzzy name (RapidFuzz), with the explicit
   safety rule that conflicting email/phone signals always block a
   name-based merge, never falling through to a weaker signal when a
   stronger one disagrees.
4. **Merge** — `merger/merge.py` merges each matched group's fields
   using a deterministic source-priority order, building a
   `provenance` map (every contributing source per field, not just the
   winner) and per-field + overall confidence scores
   (`merger/confidence.py`). Experience entries are deduplicated and
   combined intelligently by `merger/experience.py`, tolerating small
   date discrepancies across sources.
5. **Validate** — `validator/validator.py` checks each merged profile
   against a JSON Schema (`validator/schema.py`) describing the canonical
   shape's types/required fields, raising a readable
   `ProfileValidationError` identifying the exact offending field.
6. **Project** — `projector/projector.py` reshapes validated profiles per
   `config/config.json`: field selection, renaming, provenance/confidence
   toggles, and a configurable missing-value strategy.

## Canonical Schema

Implemented as Python dataclasses (`utils.py: CandidateProfile`, `Skill`,
`Location`, `Link`, `ExperienceEntry`, `EducationEntry`) for a
zero-dependency, directly JSON-serializable data model. Structured
fields (skills, location, links) use dedicated dataclasses instead of
raw strings, and provenance/field-confidence are tracked per field:

```
candidate_id: str
full_name: str | None
emails: list[str]
phones: list[str]
location: Location | None          # {city, region, country (ISO alpha-2)}
links: list[Link]                  # [{url, type}]
headline: str | None
years_experience: float | None
skills: list[Skill]                # [{name}]
experience: list[ExperienceEntry]
education: list[EducationEntry]
provenance: dict[str, list[str]]   # field -> every contributing source
field_confidence: dict[str, float] # field -> confidence in [0.0, 1.0]
overall_confidence: float          # weighted average of field_confidence
```

## Conflict Resolution

Deterministic source priority: **LinkedIn > Recruiter CSV > GitHub**.

- Scalars: first non-null value found, walking sources in priority order —
  a higher-priority source's *null* never overwrites a lower-priority
  source's *valid* value. Provenance still records every source that
  supplied a non-null value, not just the winner.
- Arrays: union across all sources, deduplicated, higher-priority items
  first.
- Education: deduplicated by a composite key (school+degree); conflicting
  near-duplicates are intentionally kept as separate entries rather than
  guessed away, since silently picking one would hide a real data
  discrepancy worth surfacing to a human reviewer.
- Experience: deduplicated by `merger/experience.py`, matching same
  company+title (case-insensitive) entries whose dates are within 2
  months of each other OR whose ranges overlap — absorbing the common
  case where two sources report slightly different start/end dates for
  the same job. Matched entries combine into the earliest known start
  and the latest known end (an open/"Present" end always wins over a
  concrete end date, since "still there" is more complete information).
  Entries that genuinely differ in title for the same company (e.g.
  "Software Engineer" vs "Software Engineer II") are intentionally kept
  separate — a title change is a real, surfaceable fact, not noise.

## Normalization Strategy

Email: lowercase + whitespace-stripped + regex-validated. Phone: parsed to
E.164 via the `phonenumbers` library with a configurable default region.
Skills: canonical alias table (e.g. `nodejs`/`Node JS`/`node.js` →
`Node.js`); unrecognized skills fall back to best-effort title-casing rather
than being dropped. Dates: `"Mon YYYY"` → `"YYYY-MM"`; `"Present"`/`"Current"`
→ `None` (open-ended); already-ISO dates pass through idempotently. Location:
free text → `Location(city, region, country)`, country resolved via a
curated table to ISO 3166-1 alpha-2 (unresolved country text leaves
`country=None` rather than guessing). Links: classified by domain into
`Link(url, type)` (e.g. `linkedin.com` → `type="linkedin"`).

## Projection Layer

The only stage aware of *output* shape; entirely driven by
`config/config.json` (field selection with array-index support like
`emails[0]`, renaming, provenance/confidence toggles, and an `on_missing`
strategy of `null`/`omit`/`error`). This means new output contracts for new
downstream consumers require zero code changes upstream.

## Validation

JSON Schema (Draft-07) via the `jsonschema` library, checked against the
*canonical* (pre-projection) profile — catching structural regressions
(wrong types, out-of-range confidence, unexpected extra fields) early,
before they propagate into a potentially silently-wrong projected output.

## Edge Cases Handled

Missing files → `FileNotFoundError` (fail loud, config problem). Malformed
JSON / wrong top-level type → `ValueError` with a readable message.
Individual malformed CSV rows or JSON records → logged + skipped, rest of
file still processes. Blank/missing fields anywhere → `None`, never a
crash. Invalid email/phone → dropped, not silently retained as garbage.
Candidates with zero matching sources for a given field → field stays
`None`/empty array, confidence reflects fewer contributing sources. Fully
empty source files → empty result, not an error.

## Trade-offs

- **Rule-based matching (email/phone/name/fuzzy-name), not ML-based entity
  resolution**: simpler, fully deterministic, and auditable, at the cost
  of missing matches where the same person used a completely different
  name and a different email/phone across sources (no signal at all to
  match on). Acceptable for this assignment's scope.
- **Strict, asymmetric matching priority**: email and phone are treated
  as *decisive* when present on both sides — if they disagree, the
  algorithm never falls through to name matching, even if names match
  exactly. This deliberately trades a small amount of recall (a
  same-person-different-email case won't be merged) for a strong
  precision guarantee (two different people are never merged just
  because they share a name).
- **In-memory batch processing, not streaming**: simplest correct
  implementation for the given input sizes; documented as a scalability
  trade-off below.
- **Curated skill alias dict, not an external taxonomy service**: zero
  external dependency / zero network call, at the cost of a finite known
  skill set; unrecognized skills degrade gracefully rather than being lost.
- **Curated country name table, not a geocoding service**: same trade-off
  as the skill alias table — zero external dependency, finite known
  country list, unresolved country text preserved as `None` rather than
  guessed.

## Scalability

Each pipeline stage is a pure function over its input list, with no shared
mutable state, which makes horizontal scaling straightforward: candidate
matching/merging is naturally partitionable by match key (email/name hash),
so for very large datasets the pipeline could shard records by match-key
hash across workers, merge each shard independently, and concatenate
results — no cross-shard coordination needed since one candidate's records
always hash to the same shard. The current implementation intentionally
favors simplicity (single-process, in-memory) appropriate to the
assignment's scale, with the architecture leaving an explicit path to
distributed execution without changing the merge logic itself.
