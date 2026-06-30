"""
tests/test_matcher.py

Unit tests for matcher/matcher.py: the email > phone > exact name >
fuzzy name matching priority, and — most importantly — the safety
rule that two different people who happen to share a name (or even a
similar name) must NEVER be merged just because of that, when their
emails or phones disagree.
"""

from matcher.matcher import CandidateGroup, FUZZY_NAME_THRESHOLD, cluster_records, is_same_candidate


def _record(**kwargs):
    base = {
        "source": "linkedin",
        "full_name": None,
        "emails": [],
        "phones": [],
    }
    base.update(kwargs)
    return base


class TestEmailMatching:
    def test_matches_on_shared_email(self):
        a = _record(full_name="Jane Doe", emails=["jane@x.com"])
        b = _record(full_name="Jane Doe", emails=["jane@x.com"])
        group = CandidateGroup(a)
        assert is_same_candidate(b, group) is True

    def test_does_not_match_on_different_email_even_with_same_name(self):
        a = _record(full_name="Jane Doe", emails=["jane@x.com"])
        b = _record(full_name="Jane Doe", emails=["jane.different@y.com"])
        group = CandidateGroup(a)
        assert is_same_candidate(b, group) is False

    def test_email_match_takes_priority_over_name_mismatch(self):
        a = _record(full_name="Jane Doe", emails=["shared@x.com"])
        b = _record(full_name="Totally Different Name", emails=["shared@x.com"])
        group = CandidateGroup(a)
        assert is_same_candidate(b, group) is True


class TestPhoneMatching:
    def test_matches_on_shared_phone_when_no_email(self):
        a = _record(full_name="No Email Person", phones=["+919876543210"])
        b = _record(full_name="No Email Person", phones=["+919876543210"])
        group = CandidateGroup(a)
        assert is_same_candidate(b, group) is True

    def test_does_not_match_on_different_phone_same_name(self):
        a = _record(full_name="Same Name", phones=["+919876543210"])
        b = _record(full_name="Same Name", phones=["+911234567890"])
        group = CandidateGroup(a)
        assert is_same_candidate(b, group) is False

    def test_phone_not_consulted_when_emails_conflict(self):
        # Even if phones happen to match, a definitive email mismatch
        # must block the merge (email takes priority and is decisive).
        a = _record(full_name="X", emails=["a@x.com"], phones=["+919876543210"])
        b = _record(full_name="X", emails=["b@x.com"], phones=["+919876543210"])
        group = CandidateGroup(a)
        assert is_same_candidate(b, group) is False


class TestNameMatching:
    def test_exact_name_match_when_no_email_or_phone(self):
        a = _record(full_name="Karan Mehta")
        b = _record(full_name="Karan Mehta")
        group = CandidateGroup(a)
        assert is_same_candidate(b, group) is True

    def test_fuzzy_name_match_absorbs_formatting_noise(self):
        a = _record(full_name="Rohan Verma")
        b = _record(full_name="Rohan  Verma")  # double space
        group = CandidateGroup(a)
        assert is_same_candidate(b, group) is True

    def test_fuzzy_name_match_rejects_dissimilar_names(self):
        a = _record(full_name="Karan Mehta")
        b = _record(full_name="Pooja Iyer")
        group = CandidateGroup(a)
        assert is_same_candidate(b, group) is False

    def test_no_match_with_no_identity_signal_at_all(self):
        a = _record(full_name=None)
        b = _record(full_name=None)
        group = CandidateGroup(a)
        assert is_same_candidate(b, group) is False


class TestCriticalSafetyRule:
    """The headline safety requirement: same name + different emails
    must NEVER merge, regardless of name similarity."""

    def test_two_different_people_same_name_different_emails_not_merged(self):
        records = [
            _record(
                source="recruiter_csv", full_name="Aditi Sharma",
                emails=["aditi.sharma@gmail.com"], phones=[],
            ),
            _record(
                source="linkedin", full_name="Aditi Sharma",
                emails=["aditi.sharma.different@outlook.com"], phones=[],
            ),
        ]
        groups = cluster_records(records)
        assert len(groups) == 2

    def test_two_different_people_same_name_different_phones_not_merged(self):
        records = [
            _record(source="recruiter_csv", full_name="Rohan Verma", phones=["+919876543210"]),
            _record(source="linkedin", full_name="Rohan Verma", phones=["+919123456780"]),
        ]
        groups = cluster_records(records)
        assert len(groups) == 2

    def test_same_person_corroborated_across_three_sources(self):
        records = [
            _record(source="recruiter_csv", full_name="Aditi Sharma", emails=["aditi@x.com"]),
            _record(source="linkedin", full_name="Aditi Sharma", emails=["aditi@x.com"]),
            _record(source="github", full_name="Aditi Sharma", emails=["aditi@x.com"]),
        ]
        groups = cluster_records(records)
        assert len(groups) == 1
        assert len(groups[0]) == 3


class TestClusterRecords:
    def test_clusters_three_sources_for_one_person(self):
        records = [
            _record(source="recruiter_csv", full_name="Aditi Sharma", emails=["aditi@x.com"]),
            _record(source="linkedin", full_name="Aditi Sharma", emails=["aditi@x.com"]),
            _record(source="github", full_name="Aditi Sharma", phones=[]),
        ]
        groups = cluster_records(records)
        # The github record has no email/phone, but its exact name
        # matches with no conflicting strong signal -> safe to merge.
        assert len(groups) == 1

    def test_empty_input_returns_no_groups(self):
        assert cluster_records([]) == []

    def test_singleton_records_with_no_signal_stay_separate(self):
        records = [_record(full_name=None) for _ in range(3)]
        groups = cluster_records(records)
        assert len(groups) == 3

    def test_fuzzy_threshold_is_strict(self):
        assert FUZZY_NAME_THRESHOLD >= 85
