# Multi-Source Candidate Data Transformer

A production-style pipeline that ingests candidate data from multiple sources
(structured and unstructured), normalizes it, merges conflicting records into
a single canonical profile per candidate, tracks data provenance, computes
confidence scores, validates the result, and finally projects it into a
caller-defined output shape via runtime configuration.

## Overview

Recruiting and sourcing systems typically pull candidate data from several
independent systems — an ATS export (recruiter CSV), a LinkedIn scrape/export
(unstructured JSON), and optionally GitHub. These sources disagree with each
other, use inconsistent formatting, and are individually incomplete. This
project builds a deterministic, explainable pipeline that reconciles them
into one trustworthy candidate record, while never silently discarding data
or crashing on malformed input.

The design optimizes for three things an interviewer will care about:

1. **Determinism** — the same input always produces the same output; merge
   conflicts are resolved by an explicit, documented source-priority order,
   not best-guess heuristics.
2. **Explainability** — every field in the final profile carries provenance
   (which source it came from) and the profile carries an aggregate
   confidence score, so a human can audit *why* the data looks the way it does.
3. **Separation of concerns** — parsing, normalization, matching, merging,
   validation, and output shaping are independent stages connected by one
   shared data contract (the canonical schema), so any stage can be
   modified, tested, or swapped without touching the others.

## Architecture

```
 recruiter.csv ──┐
                  ├─► parser/ ─► raw records (generic shape) ─┐
 linkedin.json ──┘                                            │
                                                                ▼
                                              normalizer/ (email, phone,
                                              skills, dates, location,
                                              links) applied inside the
                                              merge stage
                                                                │
                                                                ▼
                                              matcher/ ─► clusters records
                                              into one group per real person
                                              (email > phone > exact name >
                                               fuzzy name)
                                                                │
                                                                ▼
                                              merger/  ─► CandidateProfile
                                              (field merge + multi-source
                                               provenance + per-field and
                                               overall confidence)
                                                                │
                                                                ▼
                                              validator/ ─► JSON Schema
                                              check (readable errors)
                                                                │
                                                                ▼
                                              projector/ ─► config.json
                                              driven reshaping
                                                                │
                                                                ▼
                                              output/candidates.json
```

## Folder Structure

```
candidate-transformer/
├── input/
│   ├── recruiter.csv          # structured source
│   └── linkedin.json          # unstructured source
├── output/
│   └── candidates.json        # pipeline output (generated)
├── config/
│   └── config.json            # runtime projection config
├── parser/
│   ├── recruiter_parser.py    # CSV -> raw candidate dicts
│   └── linkedin_parser.py     # JSON -> raw candidate dicts
├── normalizer/
│   ├── email.py
│   ├── phone.py
│   ├── skills.py
│   ├── dates.py
│   ├── location.py            # free-text location -> Location(city, region, country)
│   └── links.py                # raw URL -> classified Link(url, type)
├── matcher/
│   └── matcher.py              # identity resolution: email > phone > exact name > fuzzy name
├── merger/
│   ├── merge.py                 # field merge + multi-source provenance
│   ├── confidence.py            # per-field + overall confidence algorithm
│   └── experience.py            # intelligent experience dedup/overlap merge
├── validator/
│   ├── schema.py                # JSON Schema document
│   └── validator.py             # validation logic + readable errors
├── projector/
│   └── projector.py             # config-driven output shaping
├── utils.py                     # canonical CandidateProfile dataclasses
│                                 # (Skill, Location, Link, ExperienceEntry, EducationEntry)
├── main.py                      # pipeline orchestrator / CLI entry point
├── requirements.txt
├── README.md
└── tests/
    ├── test_pipeline.py         # parsing, normalization, merge, projection, validation
    └── test_matcher.py          # dedicated matcher unit tests
```

## Setup

Requires Python 3.11+ (uses `X | None` union syntax and modern `dict`/`list`
generics).

### Installation

```bash
cd candidate-transformer
pip install -r requirements.txt
```

### Running

```bash
python main.py
```

This uses the default paths (`input/recruiter.csv`, `input/linkedin.json`,
`config/config.json`) and writes the projected output to
`output/candidates.json`.

All paths are overridable:

```bash
python main.py \
  --recruiter-csv input/recruiter.csv \
  --linkedin-json input/linkedin.json \
  --config config/config.json \
  --output output/candidates.json \
  --fail-on-validation-error \  # optional: exit non-zero on any schema failure
  --verbose                      # optional: DEBUG logging (matcher/merge decisions)
```

### Running tests

```bash
pytest tests/ -v
```

## Configuration

The projection layer is entirely driven by `config/config.json`. It controls
what the *caller* sees, independent of what the pipeline *computes*:

| Key | Type | Description |
|---|---|---|
| `fields` | array | List of `{path, rename?, type?}` entries. `path` supports dot-free top-level field names plus a single array index, e.g. `emails[0]`. `rename` controls the output key name; defaults to the path's field name. |
| `include_provenance` | boolean | Whether to attach the `provenance` map to each output record. |
| `include_confidence` | boolean | Whether to attach `overall_confidence` to each output record. |
| `include_field_confidence` | boolean | Whether to attach the per-field `field_confidence` map to each output record. |
| `on_missing` | `"null"` \| `"omit"` \| `"error"` | Strategy when a configured field has no value: fill with `null`, drop the key entirely, or raise a `ProjectionError`. |

Because reshaping lives entirely in this layer, adding a new output contract
(e.g. for a different downstream consumer) never requires touching the
merger or normalizer code.

## Identity Matching (matcher/)

Candidates from different sources are clustered into one group per real
person by `matcher/matcher.py`, applying this priority, strictly in order:

1. **Email** — exact match on any normalized email address.
2. **Phone** — exact match on any normalized E.164 phone number (used
   only when neither side has a usable email to compare).
3. **Exact name** — case-insensitive, whitespace-normalized full name
   (used only when neither side has email/phone to compare).
4. **Fuzzy name** — RapidFuzz `token_sort_ratio` similarity ≥ 90/100,
   the last-resort fallback for typos/formatting noise (e.g. double
   spaces), not for merging genuinely different names.

**Safety guarantee:** two records are never merged on name alone (exact
or fuzzy) when both sides carry a strong identity signal (email or
phone) that disagrees. Concretely: if both records have at least one
email, they match **iff** an email is shared — the algorithm does
**not** fall through to name matching even if those emails differ. The
same rule applies one level down to phone numbers. This is what
guarantees that two different people who happen to share a name, but
have different emails, are never incorrectly merged (see
`tests/test_matcher.py::TestCriticalSafetyRule`).

## Merge Strategy (merger/merge.py)

Once matched, fields are merged with a deterministic, documented priority:

```
LinkedIn  >  Recruiter CSV  >  GitHub
```

Rules applied during merge:

- **Scalar fields** (name, location, headline, years_experience): the
  highest-priority source that has a non-null value wins. A valid value is
  **never** overwritten by a null/missing value from a higher-priority
  source — we iterate priority order and take the first non-null hit, we
  don't blindly take the top source's value regardless of nullity.
- **Array fields** (emails, phones, links, skills): merged as the **union**
  of all sources, deduplicated, with the highest-priority source's items
  ordered first.
- **Experience**: deduplicated and merged *intelligently* by
  `merger/experience.py` — two entries are treated as the same job when
  company and title match (case-insensitively) and their dates are
  close (within 2 months) or their date ranges overlap, even if the
  exact start/end dates differ slightly across sources. Matched entries
  are combined into the earliest known start date and the latest known
  end date (an open-ended/"Present" end beats any concrete end date).
- **Education**: merged as a deduplicated list, keyed on school+degree.

### Provenance

Every merged field records **every distinct source that contributed to
it** — not just the winner — in a `provenance: {field_name: [source, ...]}`
map, ordered highest-priority first. This means a scalar field where two
sources independently agree shows both sources, giving visibility into
corroboration, not just "who won."

## Data Model (utils.py)

Structured fields use dedicated dataclasses instead of raw strings:

- **`Skill(name)`** — a single canonical skill.
- **`Location(city, region, country)`** — parsed from free-text location
  strings (`normalizer/location.py`); `country` is an **ISO 3166-1
  alpha-2** code (e.g. `"IN"`, `"US"`) when resolvable, else `None`.
- **`Link(url, type)`** — classified by domain (`normalizer/links.py`),
  e.g. `type="linkedin"` or `type="github"`; unrecognized domains get
  `type="other"` rather than being dropped.

## Normalization Strategy

| Field | Rule |
|---|---|
| Email | Lowercase, strip all whitespace, validate against a pragmatic regex. Invalid emails are dropped (`None`), never half-fixed. |
| Phone | Parsed and formatted to **E.164** using the `phonenumbers` library, with India (`IN`) as the default region for numbers lacking an explicit country code. |
| Skills | Mapped through a curated canonical alias table (e.g. `nodejs` / `Node JS` / `node.js` → `Node.js`, `cpp` → `C++`). Unknown skills are not dropped — they're best-effort title-cased rather than discarded, since an unrecognized skill is still signal. |
| Dates | `"Jan 2023"` → `"2023-01"`. `"Present"` / `"Current"` / similar → `None` (open-ended). Already-normalized `"YYYY-MM"` strings pass through idempotently. |
| Location | `"Bengaluru, Karnataka, India"` → `Location(city="Bengaluru", region="Karnataka", country="IN")`. Country resolved via a curated name/alias table to its ISO alpha-2 code; unrecognized country text leaves `country=None` rather than guessing. |
| Links | Classified by domain into `Link(url, type)`, e.g. `linkedin.com` → `type="linkedin"`. |

## Confidence Scoring (merger/confidence.py)

Confidence is computed in two layers — see the module docstring in
`merger/confidence.py` for full detail.

**Per-field confidence** is based on how many distinct sources
contributed a non-empty value to that field:

| Distinct contributing sources | Confidence |
|---|---|
| 0 | 0.0 |
| 1 | 0.5 |
| 2 | 0.85 |
| 3+ | 1.0 |

**Overall confidence** is the weighted average of per-field confidence,
using fixed weights that reflect each field's importance for
identifying/evaluating a candidate (email and phone are weighted
highest since they're also the primary matching signals):

| Field | Weight |
|---|---|
| email | 0.20 |
| phone | 0.15 |
| headline | 0.10 |
| experience | 0.15 |
| education | 0.10 |
| skills | 0.10 |
| location | 0.10 |
| links | 0.10 |

Weights live in one place (`merger/confidence.FIELD_WEIGHTS`) so they're
easy to audit or tune without touching merge logic.

## Example Input

`input/recruiter.csv` (excerpt):
```csv
candidate_id,full_name,email,phone,location,headline,skills,years_experience,...
CAND-1001,Aditi Sharma,Aditi.Sharma@gmail.com,9876543210,"Bengaluru, India",Backend Engineer,"nodejs;Python;sql",5,...
```

`input/linkedin.json` (excerpt):
```json
{
  "profile_id": "li-9001",
  "name": "Aditi Sharma",
  "contact": { "email": "aditi.sharma@gmail.com", "phone": null },
  "headline": "Senior Backend Engineer @ Razorpay",
  "skills": ["Node JS", "Python", "SQL", "System Design"]
}
```

## Example Output

`output/candidates.json` (one record, using the default `config.json`):
```json
{
  "candidate_id": "CAND-1001",
  "full_name": "Aditi Sharma",
  "primary_email": "aditi.sharma@gmail.com",
  "emails": ["aditi.sharma@gmail.com"],
  "primary_phone": "+919876543210",
  "location": { "city": "Bengaluru", "region": "Karnataka", "country": "IN" },
  "headline": "Senior Backend Engineer @ Razorpay",
  "skills": [{ "name": "Node.js" }, { "name": "Python" }, { "name": "SQL" }, { "name": "System Design" }],
  "provenance": {
    "headline": ["linkedin", "recruiter_csv"],
    "phones": ["recruiter_csv"],
    "skills": ["linkedin", "recruiter_csv"]
  },
  "overall_confidence": 0.7625,
  "field_confidence": { "headline": 0.85, "phones": 0.5, "skills": 0.85, "..." : "..." }
}
```

Note how `headline` shows **both** sources in provenance (both asserted a
non-null headline; LinkedIn's was the surviving value due to priority),
while `phones` survived from the recruiter CSV alone because LinkedIn had
no phone for this candidate — demonstrating both the multi-source
provenance model and the "never overwrite valid data with null" rule.

## Error Handling Philosophy

The pipeline is designed to **never crash on malformed input data**:

- Missing/blank CSV cells → `None`, not an exception.
- Invalid emails/phones → dropped (`None`), not retained as garbage.
- Malformed individual JSON records → logged and skipped; the rest of the
  file still processes.
- Empty source files → an empty candidate list, not an error.

It **does** intentionally raise on pipeline-configuration problems (a
missing input file, invalid top-level JSON, a malformed `config.json`,
or — when `--fail-on-validation-error` is set — a profile that fails schema
validation), since those indicate the pipeline itself is misconfigured
rather than that the data is merely messy.

## Out of Scope (Deliberately Not Implemented)

- **Automatic `years_experience` derivation** from merged experience date
  ranges — kept as a verbatim pass-through from the recruiter CSV to avoid
  silently asserting a number nobody actually reported.
- **International phone parsing beyond `phonenumbers`' built-in defaults**
  — the pipeline assumes India (`IN`) as the default region for numbers
  without an explicit country code; a true multi-region deployment would
  source this from candidate locale metadata instead.
- **LinkedIn scraping** — the pipeline only consumes a pre-exported
  LinkedIn JSON file; it does not scrape LinkedIn itself.

## Future Improvements

- **GitHub source**: add `github_parser.py` (lowest merge priority) to
  enrich profiles with repos/languages/contribution signal — the merge
  priority list (`SOURCE_PRIORITY`) already accounts for it.
- **Configurable source priority**: currently a code constant
  (`merger.merge.SOURCE_PRIORITY`); could move into `config.json` so
  priority can change per environment without a code change.
- **Configurable fuzzy-match threshold**: `matcher.matcher.FUZZY_NAME_THRESHOLD`
  is currently a code constant; could be exposed via config for tuning
  per deployment without a code change.
- **Skill taxonomy as a service**: the canonical skill alias table is a
  small curated dict; at scale this would be backed by a managed taxonomy
  (e.g. a database table or external service) supporting fuzzy/ML-based
  matching for skills outside the curated list.
- **Streaming/batch scale-out**: current implementation loads all records
  into memory; for very large candidate pools this would move to a
  streaming or chunked-batch architecture (e.g. process-per-shard keyed by
  match key) since clustering is naturally partitionable by candidate
  identity.
