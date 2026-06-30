"""
tests/test_pipeline.py

Pytest suite covering:
- Normalization (email, phone, skills, dates)
- Merge logic (priority, array uniqueness, provenance, confidence)
- Projection (field selection, renaming, on_missing strategies)
- Validation (schema pass/fail)
- End-to-end pipeline edge cases (garbage input, empty sources, missing files)
"""

import json

import pytest

from merger.merge import merge_candidates
from normalizer.dates import normalize_date
from normalizer.email import normalize_email, normalize_emails
from normalizer.phone import normalize_phone, normalize_phones
from normalizer.skills import normalize_skill, normalize_skills
from parser.linkedin_parser import parse_linkedin_json
from parser.recruiter_parser import parse_recruiter_csv
from projector.projector import ProjectionError, project_profile, project_profiles
from validator.validator import ProfileValidationError, validate_profile, validate_profiles


# ---------------------------------------------------------------------------
# Normalization: email
# ---------------------------------------------------------------------------

class TestEmailNormalization:
    def test_lowercases_and_strips_whitespace(self):
        assert normalize_email("  Aditi.Sharma@Gmail.com ") == "aditi.sharma@gmail.com"

    def test_rejects_invalid_email(self):
        assert normalize_email("not-an-email") is None

    def test_rejects_missing_at_symbol(self):
        assert normalize_email("foo.bar.com") is None

    def test_handles_none(self):
        assert normalize_email(None) is None

    def test_handles_empty_string(self):
        assert normalize_email("") is None

    def test_dedups_case_variants(self):
        result = normalize_emails(["A@B.com", "a@b.com", "c@d.com"])
        assert result == ["a@b.com", "c@d.com"]

    def test_drops_invalid_entries_in_list(self):
        result = normalize_emails(["valid@x.com", "garbage", None, ""])
        assert result == ["valid@x.com"]


# ---------------------------------------------------------------------------
# Normalization: phone
# ---------------------------------------------------------------------------

class TestPhoneNormalization:
    def test_normalizes_to_e164_with_default_region(self):
        assert normalize_phone("9876543210") == "+919876543210"

    def test_normalizes_already_formatted_number(self):
        assert normalize_phone("+91 98765 12345") == "+919876512345"

    def test_rejects_garbage(self):
        assert normalize_phone("not-a-phone") is None

    def test_rejects_too_short_number(self):
        assert normalize_phone("123") is None

    def test_handles_none(self):
        assert normalize_phone(None) is None

    def test_dedups_equivalent_numbers(self):
        result = normalize_phones(["9876543210", "+91 98765 43210"])
        assert result == ["+919876543210"]


# ---------------------------------------------------------------------------
# Normalization: skills
# ---------------------------------------------------------------------------

class TestSkillNormalization:
    @pytest.mark.parametrize("raw,expected", [
        ("nodejs", "Node.js"),
        ("Node JS", "Node.js"),
        ("node.js", "Node.js"),
        ("cpp", "C++"),
        ("Cpp", "C++"),
        ("C++", "C++"),
        ("javascript", "JavaScript"),
        ("sql", "SQL"),
    ])
    def test_canonical_aliases(self, raw, expected):
        assert normalize_skill(raw) == expected

    def test_unknown_skill_falls_back_to_title_case(self):
        assert normalize_skill("graphql basics") == "Graphql Basics"

    def test_handles_none_and_blank(self):
        assert normalize_skill(None) is None
        assert normalize_skill("   ") is None

    def test_dedups_across_aliases(self):
        result = normalize_skills(["nodejs", "Node JS", "node.js"])
        assert result == ["Node.js"]


# ---------------------------------------------------------------------------
# Normalization: dates
# ---------------------------------------------------------------------------

class TestDateNormalization:
    def test_month_year_to_iso(self):
        assert normalize_date("Jan 2023") == "2023-01"
        assert normalize_date("December 2022") == "2022-12"

    def test_idempotent_on_already_normalized(self):
        assert normalize_date("2023-01") == "2023-01"

    def test_present_maps_to_none(self):
        assert normalize_date("Present") is None
        assert normalize_date("present") is None
        assert normalize_date("Current") is None

    def test_handles_none_and_blank(self):
        assert normalize_date(None) is None
        assert normalize_date("") is None

    def test_bare_year_defaults_to_january(self):
        assert normalize_date("2023") == "2023-01"

    def test_garbage_returns_none(self):
        assert normalize_date("not a date") is None


# ---------------------------------------------------------------------------
# Merge
# ---------------------------------------------------------------------------

@pytest.fixture
def two_source_records():
    """Two records for the same candidate (matched by email), one per source,
    with deliberately conflicting/complementary fields to exercise merge rules.
    """
    return [
        {
            "source": "recruiter_csv",
            "source_candidate_id": "CAND-X",
            "full_name": "Jane Doe",
            "emails": ["jane.doe@gmail.com"],
            "phones": ["9876543210"],
            "location": "Mumbai, India",
            "links": [],
            "headline": "Old Headline From CSV",
            "years_experience": 4.0,
            "skills": ["nodejs"],
            "experience": [],
            "education": [],
        },
        {
            "source": "linkedin",
            "source_candidate_id": "li-1",
            "full_name": "Jane Doe",
            "emails": ["jane.doe@gmail.com"],
            "phones": [],  # LinkedIn has no phone -> CSV's phone must survive
            "location": None,  # LinkedIn has no location -> CSV's location must survive
            "links": ["https://linkedin.com/in/janedoe"],
            "headline": "Senior Engineer @ Acme",  # LinkedIn wins on conflict
            "years_experience": None,
            "skills": ["Python"],
            "experience": [],
            "education": [],
        },
    ]


class TestMerge:
    def test_linkedin_wins_on_conflicting_scalar(self, two_source_records):
        profiles = merge_candidates(two_source_records)
        assert len(profiles) == 1
        assert profiles[0].headline == "Senior Engineer @ Acme"
        assert profiles[0].provenance["headline"] == ["linkedin", "recruiter_csv"]

    def test_never_overwrites_valid_value_with_null(self, two_source_records):
        profiles = merge_candidates(two_source_records)
        # LinkedIn's phone is empty; recruiter CSV's valid phone must survive.
        assert profiles[0].phones == ["+919876543210"]
        assert profiles[0].provenance["phones"] == ["recruiter_csv"]
        # Same for location.
        assert profiles[0].location.city == "Mumbai"
        assert profiles[0].location.country == "IN"
        assert profiles[0].provenance["location"] == ["recruiter_csv"]

    def test_skills_merged_uniquely_across_sources(self, two_source_records):
        profiles = merge_candidates(two_source_records)
        skill_names = {s.name for s in profiles[0].skills}
        assert skill_names == {"Node.js", "Python"}
        # Both sources contributed a skill -> provenance lists both.
        assert profiles[0].provenance["skills"] == ["linkedin", "recruiter_csv"]

    def test_confidence_two_sources_is_corroborated(self, two_source_records):
        profiles = merge_candidates(two_source_records)
        # Both sources provided a non-null headline -> 2 contributing sources.
        assert profiles[0].field_confidence["headline"] == 0.85
        # Skills were contributed by both sources -> 2 contributing sources.
        assert profiles[0].field_confidence["skills"] == 0.85
        assert 0.0 < profiles[0].overall_confidence <= 1.0

    def test_confidence_one_source(self):
        single = [{
            "source": "linkedin",
            "source_candidate_id": "li-2",
            "full_name": "Solo Candidate",
            "emails": ["solo@x.com"],
            "phones": [],
            "location": None,
            "links": [],
            "headline": None,
            "years_experience": None,
            "skills": [],
            "experience": [],
            "education": [],
        }]
        profiles = merge_candidates(single)
        # Only emails has a single contributing source -> field confidence 0.5.
        assert profiles[0].field_confidence["emails"] == 0.5
        # Headline/skills/etc. have zero contributing sources -> 0.0.
        assert profiles[0].field_confidence["headline"] == 0.0
        assert profiles[0].overall_confidence == round(0.20 * 0.5, 4)

    def test_uses_recruiter_csv_candidate_id_when_available(self, two_source_records):
        profiles = merge_candidates(two_source_records)
        assert profiles[0].candidate_id == "CAND-X"

    def test_distinct_candidates_not_merged(self, two_source_records):
        unrelated = {
            "source": "linkedin",
            "source_candidate_id": "li-99",
            "full_name": "Totally Different Person",
            "emails": ["different@x.com"],
            "phones": [],
            "location": None,
            "links": [],
            "headline": None,
            "years_experience": None,
            "skills": [],
            "experience": [],
            "education": [],
        }
        profiles = merge_candidates(two_source_records + [unrelated])
        assert len(profiles) == 2

    def test_matches_by_name_when_no_email(self):
        records = [
            {
                "source": "recruiter_csv", "source_candidate_id": "CAND-Y",
                "full_name": "No Email Person", "emails": [], "phones": ["9876543210"],
                "location": None, "links": [], "headline": "Engineer",
                "years_experience": None, "skills": [], "experience": [], "education": [],
            },
            {
                "source": "linkedin", "source_candidate_id": "li-3",
                "full_name": "No Email Person", "emails": [], "phones": [],
                "location": "Delhi, India", "links": [], "headline": None,
                "years_experience": None, "skills": [], "experience": [], "education": [],
            },
        ]
        profiles = merge_candidates(records)
        assert len(profiles) == 1
        assert profiles[0].location.city == "Delhi"
        assert profiles[0].location.country == "IN"

    def test_experience_merged_despite_slightly_different_dates(self):
        records = [
            {
                "source": "recruiter_csv", "source_candidate_id": "CAND-Z",
                "full_name": "Dev Person", "emails": ["dev@x.com"], "phones": [],
                "location": None, "links": [], "headline": None,
                "years_experience": None, "skills": [],
                "experience": [{
                    "company": "Razorpay", "title": "Backend Engineer",
                    "start_date": "Jan 2021", "end_date": "Present",
                }],
                "education": [],
            },
            {
                "source": "linkedin", "source_candidate_id": "li-4",
                "full_name": "Dev Person", "emails": ["dev@x.com"], "phones": [],
                "location": None, "links": [], "headline": None,
                "years_experience": None, "skills": [],
                "experience": [{
                    "company": "Razorpay", "title": "Backend Engineer",
                    "start_date": "Feb 2021", "end_date": None,
                }],
                "education": [],
            },
        ]
        profiles = merge_candidates(records)
        assert len(profiles[0].experience) == 1
        merged_entry = profiles[0].experience[0]
        # Earliest known start date wins.
        assert merged_entry.start_date == "2021-01"
        # "Present"/None (ongoing) beats a concrete end date.
        assert merged_entry.end_date is None
        assert profiles[0].provenance["experience"] == ["linkedin", "recruiter_csv"]

    def test_distinct_jobs_not_merged(self):
        records = [{
            "source": "linkedin", "source_candidate_id": "li-5",
            "full_name": "Multi Job Person", "emails": ["multi@x.com"], "phones": [],
            "location": None, "links": [], "headline": None,
            "years_experience": None, "skills": [],
            "experience": [
                {"company": "Razorpay", "title": "Backend Engineer",
                 "start_date": "Jan 2021", "end_date": "Present"},
                {"company": "Flipkart", "title": "Backend Engineer",
                 "start_date": "Jun 2018", "end_date": "Dec 2020"},
            ],
            "education": [],
        }]
        profiles = merge_candidates(records)
        assert len(profiles[0].experience) == 2


# ---------------------------------------------------------------------------
# Projection
# ---------------------------------------------------------------------------

@pytest.fixture
def sample_profile_dict():
    return {
        "candidate_id": "CAND-1",
        "full_name": "Jane Doe",
        "emails": ["jane.doe@gmail.com"],
        "phones": ["+919876543210"],
        "location": {"city": "Mumbai", "region": None, "country": "IN"},
        "links": [],
        "headline": "Senior Engineer",
        "years_experience": 4.0,
        "skills": [{"name": "Python"}],
        "experience": [],
        "education": [],
        "provenance": {"headline": ["linkedin"]},
        "field_confidence": {"headline": 0.5},
        "overall_confidence": 0.8,
    }


@pytest.fixture
def sparse_profile_dict():
    return {
        "candidate_id": "CAND-2",
        "full_name": None,
        "emails": [],
        "phones": [],
        "location": None,
        "links": [],
        "headline": None,
        "years_experience": None,
        "skills": [],
        "experience": [],
        "education": [],
        "provenance": {},
        "field_confidence": {},
        "overall_confidence": 0.0,
    }


class TestProjection:
    def test_field_selection_and_rename(self, sample_profile_dict):
        config = {
            "fields": [
                {"path": "full_name"},
                {"path": "emails[0]", "rename": "primary_email"},
            ],
            "include_confidence": False,
            "include_provenance": False,
            "on_missing": "null",
        }
        result = project_profile(sample_profile_dict, config)
        assert result == {"full_name": "Jane Doe", "primary_email": "jane.doe@gmail.com"}

    def test_provenance_and_confidence_toggle(self, sample_profile_dict):
        config = {
            "fields": [{"path": "full_name"}],
            "include_confidence": True,
            "include_provenance": True,
            "on_missing": "null",
        }
        result = project_profile(sample_profile_dict, config)
        assert result["overall_confidence"] == 0.8
        assert result["provenance"] == {"headline": ["linkedin"]}

    def test_on_missing_null(self, sparse_profile_dict):
        config = {
            "fields": [{"path": "full_name"}],
            "include_confidence": False,
            "include_provenance": False,
            "on_missing": "null",
        }
        result = project_profile(sparse_profile_dict, config)
        assert result == {"full_name": None}

    def test_on_missing_omit(self, sparse_profile_dict):
        config = {
            "fields": [{"path": "full_name"}, {"path": "candidate_id"}],
            "include_confidence": False,
            "include_provenance": False,
            "on_missing": "omit",
        }
        result = project_profile(sparse_profile_dict, config)
        assert result == {"candidate_id": "CAND-2"}

    def test_on_missing_error(self, sparse_profile_dict):
        config = {
            "fields": [{"path": "full_name"}],
            "include_confidence": False,
            "include_provenance": False,
            "on_missing": "error",
        }
        with pytest.raises(ProjectionError):
            project_profile(sparse_profile_dict, config)

    def test_array_index_out_of_range_treated_as_missing(self, sparse_profile_dict):
        config = {
            "fields": [{"path": "emails[0]", "rename": "primary_email"}],
            "include_confidence": False,
            "include_provenance": False,
            "on_missing": "null",
        }
        result = project_profile(sparse_profile_dict, config)
        assert result == {"primary_email": None}

    def test_invalid_path_raises(self, sample_profile_dict):
        config = {
            "fields": [{"path": "not a valid path!!"}],
            "on_missing": "null",
        }
        with pytest.raises(ProjectionError):
            project_profile(sample_profile_dict, config)

    def test_project_profiles_batch(self, sample_profile_dict, sparse_profile_dict):
        config = {
            "fields": [{"path": "candidate_id"}],
            "include_confidence": False,
            "include_provenance": False,
            "on_missing": "null",
        }
        results = project_profiles([sample_profile_dict, sparse_profile_dict], config)
        assert results == [{"candidate_id": "CAND-1"}, {"candidate_id": "CAND-2"}]


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

class TestValidation:
    def test_valid_profile_passes(self, sample_profile_dict):
        validate_profile(sample_profile_dict)  # should not raise

    def test_confidence_out_of_range_fails(self, sample_profile_dict):
        bad = dict(sample_profile_dict)
        bad["overall_confidence"] = 5.0
        with pytest.raises(ProfileValidationError):
            validate_profile(bad)

    def test_wrong_type_for_emails_fails(self, sample_profile_dict):
        bad = dict(sample_profile_dict)
        bad["emails"] = "not-a-list"
        with pytest.raises(ProfileValidationError):
            validate_profile(bad)

    def test_missing_required_field_fails(self, sample_profile_dict):
        bad = dict(sample_profile_dict)
        del bad["candidate_id"]
        with pytest.raises(ProfileValidationError):
            validate_profile(bad)

    def test_validate_profiles_collects_all_errors(self, sample_profile_dict):
        bad1 = dict(sample_profile_dict)
        bad1["overall_confidence"] = 5.0
        bad2 = dict(sample_profile_dict)
        bad2["emails"] = "not-a-list"
        errors = validate_profiles([sample_profile_dict, bad1, bad2])
        assert len(errors) == 2


# ---------------------------------------------------------------------------
# Edge cases / resilience (parsers)
# ---------------------------------------------------------------------------

class TestParserResilience:
    def test_recruiter_csv_missing_file_raises(self):
        with pytest.raises(FileNotFoundError):
            parse_recruiter_csv("input/does_not_exist.csv")

    def test_linkedin_json_missing_file_raises(self):
        with pytest.raises(FileNotFoundError):
            parse_linkedin_json("input/does_not_exist.json")

    def test_linkedin_json_invalid_json_raises_readable_error(self, tmp_path):
        bad_file = tmp_path / "broken.json"
        bad_file.write_text("{not valid json", encoding="utf-8")
        with pytest.raises(ValueError):
            parse_linkedin_json(str(bad_file))

    def test_linkedin_json_top_level_not_a_list_raises(self, tmp_path):
        bad_file = tmp_path / "wrong_shape.json"
        bad_file.write_text(json.dumps({"not": "a list"}), encoding="utf-8")
        with pytest.raises(ValueError):
            parse_linkedin_json(str(bad_file))

    def test_recruiter_csv_handles_empty_rows_gracefully(self, tmp_path):
        csv_file = tmp_path / "sparse.csv"
        csv_file.write_text(
            "candidate_id,full_name,email,phone,location,headline,skills,"
            "years_experience,company,title,start_date,end_date,school,"
            "degree,field_of_study,grad_year\n"
            "CAND-EMPTY,,,,,,,,,,,,,,,\n",
            encoding="utf-8",
        )
        records = parse_recruiter_csv(str(csv_file))
        assert len(records) == 1
        assert records[0]["full_name"] is None
        assert records[0]["emails"] == []

    def test_linkedin_json_skips_non_object_records(self, tmp_path):
        json_file = tmp_path / "mixed.json"
        json_file.write_text(json.dumps([
            {"profile_id": "li-1", "name": "Valid Person", "contact": {}},
            "this is not an object",
            42,
        ]), encoding="utf-8")
        records = parse_linkedin_json(str(json_file))
        assert len(records) == 1
        assert records[0]["full_name"] == "Valid Person"


# ---------------------------------------------------------------------------
# End-to-end integration
# ---------------------------------------------------------------------------

class TestEndToEnd:
    def test_full_pipeline_with_sample_input(self):
        raw = parse_recruiter_csv("input/recruiter.csv") + parse_linkedin_json("input/linkedin.json")
        profiles = merge_candidates(raw)
        profile_dicts = [p.to_dict() for p in profiles]

        # No validation errors expected on well-formed sample data.
        assert validate_profiles(profile_dicts) == []

        with open("config/config.json", encoding="utf-8") as f:
            config = json.load(f)

        projected = project_profiles(profile_dicts, config)
        assert len(projected) == len(profiles)

        # Aditi Sharma should be present, merged from 2 sources.
        aditi = next(p for p in projected if p["candidate_id"] == "CAND-1001")
        assert aditi["full_name"] == "Aditi Sharma"
        assert 0.0 < aditi["overall_confidence"] <= 1.0
        assert {"name": "Node.js"} in aditi["skills"]
        assert aditi["location"]["country"] == "IN"

    def test_pipeline_does_not_crash_on_fully_empty_sources(self, tmp_path):
        empty_csv = tmp_path / "empty.csv"
        empty_csv.write_text(
            "candidate_id,full_name,email,phone,location,headline,skills,"
            "years_experience,company,title,start_date,end_date,school,"
            "degree,field_of_study,grad_year\n",
            encoding="utf-8",
        )
        empty_json = tmp_path / "empty.json"
        empty_json.write_text("[]", encoding="utf-8")

        recruiter_records = parse_recruiter_csv(str(empty_csv))
        linkedin_records = parse_linkedin_json(str(empty_json))
        assert recruiter_records == []
        assert linkedin_records == []

        profiles = merge_candidates(recruiter_records + linkedin_records)
        assert profiles == []
