# Demo Video Script (~2.5 minutes)

**[0:00–0:15] Problem**
"Candidate data lives in multiple systems — a recruiter's CSV export, a
LinkedIn profile, sometimes GitHub — and they disagree with each other.
This project builds a pipeline that merges them into one trustworthy
candidate profile, while tracking exactly where every fact came from and
how confident we are in it."

**[0:15–0:40] Architecture**
"The pipeline has six stages: parse, normalize, match, merge, validate, and
project. Each source gets its own parser that flattens it into a shared
intermediate shape. Normalizers clean up emails, phones, skills, dates,
locations, and links. A dedicated matcher module clusters records across
sources into one group per real person, using a strict priority — email,
then phone, then exact name, then fuzzy name as a last resort. The merger
then merges fields using a deterministic source priority — LinkedIn beats
Recruiter CSV beats GitHub — tags every field with *every* contributing
source, and computes a confidence score per field and overall."
*(show the architecture diagram from TECHNICAL_DESIGN.md)*

**[0:40–1:05] Matching deep-dive**
"The matcher is its own module on purpose — identity resolution is a
sharp-edged problem worth isolating and testing. The key guarantee: two
records are never merged on name alone if their emails or phones actively
disagree. So two different people named 'Aditi Sharma' with different
emails stay two separate candidates, no matter how similar their names
are. Fuzzy matching with RapidFuzz only kicks in when there's no
conflicting strong signal — it absorbs things like double-spaced names,
not genuinely different people."
*(show matcher/matcher.py and tests/test_matcher.py::TestCriticalSafetyRule)*

**[1:05–1:30] Code walkthrough**
"Here's `merger/merge.py` — for scalar fields like headline, we walk
sources in priority order and take the first non-null value, but
provenance still records *every* source that supplied a value, not just
the winner, so you can see corroboration. Experience entries get merged
intelligently too — `merger/experience.py` treats two job entries as the
same role if company and title match and the dates are close, even if the
exact start dates differ by a month across sources."
*(scroll through merge.py, confidence.py, and experience.py)*

**[1:30–1:50] Running the pipeline**
"Let's run it with `--verbose`." *(run `python main.py --verbose`, show log
output)* "You can see the matcher's decisions logged in real time — email
mismatches blocking a merge, experience entries getting combined — then
the merger reporting each candidate's overall confidence."

**[1:50–2:15] Output**
*(open output/candidates.json)*
"Look at Aditi Sharma — merged from both sources. Her location is now a
structured object: city, region, and an ISO country code, not a raw
string. Her skills are structured too. And here's the provenance map:
headline shows *both* sources, because both asserted a headline — even
though LinkedIn's won on priority. Phone only shows recruiter_csv, since
LinkedIn had none for her. Field-level confidence shows exactly that:
0.85 for headline since two sources agree, lower for phone since only one
did."

**[2:15–2:30] Configuration + close**
"All of this output shape is driven by `config/config.json` — field
selection, renaming, an `on_missing` strategy, and toggles for provenance,
overall confidence, and now per-field confidence. And the whole thing is
resilient: empty source files, malformed records, invalid phone numbers —
none of it crashes; it degrades gracefully and logs what happened. 78
passing tests cover every stage, including a dedicated suite proving two
different people sharing a name never get merged. That's the project."
