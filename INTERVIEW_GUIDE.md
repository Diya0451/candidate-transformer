# Interview Guide: Multi-Source Candidate Data Transformer

This guide summarizes the project's design decisions and prepares answers
for the questions an interviewer is most likely to ask. Pair it with
`TECHNICAL_DESIGN.md` (full architecture) and `DEMO_SCRIPT.md` (live walkthrough).

## 30-Second Pitch

"A deterministic pipeline that ingests candidate data from a structured
source (recruiter CSV) and an unstructured source (LinkedIn JSON),
normalizes every field, identifies which records belong to the same real
person, merges them with explicit source-priority rules, and produces a
single trustworthy profile per candidate — with full provenance (which
sources contributed each field) and a confidence score, both per-field and
overall. Output shape is entirely config-driven, so adding a new
downstream consumer never touches pipeline code."

## Likely Questions & Answers

### "Why is matching a separate module from merging?"
Identity resolution ("are these two records the same person?") and field
merging ("which source wins for this field?") are genuinely different
problems with different failure modes. Conflating them made the original
merge logic harder to test in isolation and harder to reason about
correctness for — especially the safety-critical rule that name
similarity must never override a real identity conflict. Splitting them
out means `matcher/matcher.py` can be unit-tested exhaustively
(`tests/test_matcher.py`) without dragging in merge/confidence concerns.

### "Walk me through the matching priority and why that order."
Email first (globally near-unique, low false-positive rate), then phone
(same property, slightly less universal), then exact name, then fuzzy
name as the last resort. The order reflects descending confidence in the
signal. The critical design decision is what happens when a *weaker*
signal would suggest a match but a *stronger* signal already present on
both sides disagrees: the algorithm never falls through. If both records
have emails and they don't overlap, that's decisive — full stop, no name
fallback — even if the names are identical. This is what guarantees the
"two different Aditi Sharmas with different emails" case in the
requirements never merges.

### "Why RapidFuzz and what threshold, and why?"
`token_sort_ratio` handles word-order and whitespace noise well (e.g.
double spaces, "Verma Rohan" vs "Rohan Verma") without needing custom
tokenization. The threshold (90/100) is deliberately strict — fuzzy
matching is a last-resort fallback for formatting noise, not a primary
matching strategy, so a high bar minimizes false positives. It's a
constant in `matcher.matcher.FUZZY_NAME_THRESHOLD` so it's auditable and
tunable in one place.

### "How does provenance work, and why store every source instead of just the winner?"
Each field's provenance is a list of every distinct source that supplied
a non-null/non-empty value, ordered by priority. The motivating case: if
two independent sources agree on a headline, that's stronger evidence
than one source asserting it alone — even though only the higher-priority
value survives into the merged output. Storing only the winner would
throw away that corroboration signal, which is exactly what the
confidence algorithm needs.

### "Explain the confidence algorithm. Why those weights?"
Two layers: per-field confidence is a step function of how many distinct
sources contributed to that field (0 / 0.5 / 0.85 / 1.0 for 0/1/2/3+
sources) — see `merger/confidence.py`'s docstring for the full table.
Overall confidence is the weighted average of all per-field scores.
Weights favor email and phone (0.20 / 0.15) since they're also the
primary matching signals — a profile with a corroborated email is both
easier to match correctly and more trustworthy — followed by experience
(0.15) as the highest-signal field for evaluating a candidate, with the
rest evenly weighted at 0.10. Weights live in one constant
(`FIELD_WEIGHTS`) specifically so they can be audited or tuned without
touching merge logic.

### "Why dataclasses for Skill/Location/Link instead of raw strings?"
Raw strings (`"Bengaluru, Karnataka, India"`) bury structure a consumer
will eventually need (filter by city, region, or country) inside
unstructured text that has to be re-parsed downstream. Parsing once, at
ingestion, into `Location(city, region, country)` — with country
normalized to ISO 3166-1 alpha-2 — means every downstream consumer gets
consistent, queryable structure for free. Same logic for `Link(url,
type)`: classifying by domain once means a consumer asking "does this
candidate have a GitHub?" doesn't need to re-parse URLs.

### "How does experience deduplication handle near-duplicate dates?"
`merger/experience.py` treats two entries as the same job when company
and title match (case-insensitively) AND either their start dates are
within 2 months of each other, or their date ranges overlap at all
(treating a missing end date as open-ended/ongoing). Matched entries
combine into the earliest known start and the latest known end — an
open/"Present" end always wins over a concrete one, since "still there"
is strictly more information. Entries with the same company but a
genuinely different title (e.g. a promotion from "Software Engineer" to
"Software Engineer II") are intentionally kept as separate entries — that
title difference is real signal, not formatting noise.

### "What would you do differently at 10x scale?"
Each stage is a pure function over its input list with no shared mutable
state, so candidate clustering is naturally partitionable: shard raw
records by a hash of their strongest identity signal (email if present),
process each shard independently through match → merge, and concatenate
results — no cross-shard coordination needed, since one candidate's
records always hash to the same shard (with the caveat that
phone/name-only fallback matching is harder to shard purely by email
hash, which would need a secondary pass). See `TECHNICAL_DESIGN.md` →
Scalability for the full writeup.

### "What's explicitly out of scope, and why?"
Automatic `years_experience` derivation from experience date ranges,
international phone parsing beyond `phonenumbers`' defaults, and LinkedIn
scraping (the pipeline consumes a pre-exported JSON file only) — all
deliberately excluded to keep the scope focused on data reconciliation
rather than data acquisition or inference. See README → "Out of Scope."

## Quick Reference: Test Suite

- `tests/test_pipeline.py` — normalization, merge, projection, validation,
  parser resilience, full end-to-end pipeline.
- `tests/test_matcher.py` — matcher priority chain, and specifically
  `TestCriticalSafetyRule`, proving two different people sharing a name
  with different emails/phones never merge.

Run with `pytest tests/ -v` (78 tests as of this revision).
