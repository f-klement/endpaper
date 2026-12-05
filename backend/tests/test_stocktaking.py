"""Tests for backend/stocktaking.py: what each sighting accounts for."""

import pytest

from stocktaking import Reconciliation, Sighting, StocktakeMatch, proves_it_is_back, reconcile

ISBN = "9780306406157"


def _label(code: str, copy: int | None) -> Sighting:
    return Sighting(code=code, candidates=() if copy is None else (copy,), match=StocktakeMatch.LABEL)


def _isbn(*copies: int) -> Sighting:
    return Sighting(code=ISBN, candidates=copies)


class TestReconcile:
    def test_expected_but_not_seen_and_seen_but_not_expected_are_distinct_sets(self):
        found = reconcile(frozenset({1, 2}), frozenset(), [_label("A1", 2), _label("A3", 3)])
        assert (found.missing, found.unexpected) == (frozenset({1}), frozenset({3}))

    def test_an_unknown_code_is_reported_verbatim_and_in_order(self):
        found = reconcile(
            frozenset(), frozenset(), [_label("Z9", None), Sighting(code="junk", candidates=())]
        )
        assert found.unknown == ("Z9", "junk")

    def test_two_scans_of_one_isbn_account_for_two_copies(self):
        found = reconcile(frozenset({1, 2}), frozenset(), [_isbn(1, 2), _isbn(1, 2)])
        assert found == Reconciliation(matched={1: StocktakeMatch.ISBN, 2: StocktakeMatch.ISBN})

    def test_a_third_scan_of_an_isbn_held_twice_is_a_copy_the_catalogue_does_not_hold(self):
        found = reconcile(frozenset({1, 2}), frozenset(), [_isbn(1, 2)] * 3)
        assert found.unknown == (ISBN,)

    def test_an_isbn_scan_accounts_for_the_copy_expected_here_before_one_filed_elsewhere(self):
        found = reconcile(frozenset({2}), frozenset(), [_isbn(1, 2)])
        assert (found.missing, found.unexpected) == (frozenset(), frozenset())

    def test_an_isbn_scan_accounts_for_a_copy_on_the_shelf_before_one_out(self):
        found = reconcile(frozenset({1, 2}), frozenset({1}), [_isbn(1, 2)])
        assert (found.on_loan, found.seen_while_out) == (frozenset({1}), frozenset())

    def test_a_repeated_accession_is_one_sighting(self):
        found = reconcile(frozenset({1}), frozenset(), [_label("A1", 1), _label("A1", 1)])
        assert found == Reconciliation(matched={1: StocktakeMatch.LABEL})

    def test_a_copy_on_loan_is_on_loan_not_missing(self):
        found = reconcile(frozenset({1}), frozenset({1}), [])
        assert (found.on_loan, found.missing) == (frozenset({1}), frozenset())

    def test_a_copy_seen_while_recorded_out_is_a_return_never_recorded(self):
        found = reconcile(frozenset({1}), frozenset({1}), [_label("A1", 1)])
        assert (found.seen_while_out, found.on_loan) == (frozenset({1}), frozenset())

    def test_a_label_keeps_its_copy_from_an_isbn_scan_made_before_it(self):
        found = reconcile(frozenset({1, 2}), frozenset(), [_isbn(1, 2), _label("A1", 1)])
        assert (found.missing, found.unknown) == (frozenset(), ())

    def test_unknown_codes_keep_scan_order_whichever_kind_claims_first(self):
        found = reconcile(
            frozenset(), frozenset(), [Sighting(code="junk", candidates=()), _label("Z9", None)]
        )
        assert found.unknown == ("junk", "Z9")

    def test_each_seen_copy_says_whether_its_own_label_or_an_isbn_named_it(self):
        found = reconcile(frozenset(), frozenset(), [_isbn(1, 2), _label("A2", 2)])
        assert found.matched == {1: StocktakeMatch.ISBN, 2: StocktakeMatch.LABEL}

    def test_a_copy_named_by_its_label_and_its_existing_number_is_one_sighting(self):
        found = reconcile(frozenset({1}), frozenset(), [_label("A1", 1), _label("OLD-7", 1)])
        assert found == Reconciliation(matched={1: StocktakeMatch.LABEL})


def _search(copy: int) -> Sighting:
    return Sighting(code=f"search:{copy}", candidates=(copy,), match=StocktakeMatch.SEARCH)


class TestATickFromASearch:
    def test_a_copy_ticked_from_a_search_is_seen_and_says_so(self):
        found = reconcile(frozenset({1}), frozenset(), [_search(1)])
        assert found == Reconciliation(matched={1: StocktakeMatch.SEARCH})

    def test_a_search_tick_keeps_its_copy_from_an_isbn_scan_made_before_it(self):
        found = reconcile(frozenset({1, 2}), frozenset(), [_isbn(1, 2), _search(1)])
        assert (found.missing, found.unknown) == (frozenset(), ())

    def test_a_copy_its_label_and_a_search_both_name_reads_as_its_label_named_it(self):
        found = reconcile(frozenset({1}), frozenset(), [_search(1), _label("A1", 1)])
        assert (found.matched, found.unknown) == ({1: StocktakeMatch.LABEL}, ())

    def test_a_copy_ticked_twice_is_one_sighting(self):
        found = reconcile(frozenset({1}), frozenset(), [_search(1), _search(1)])
        assert found == Reconciliation(matched={1: StocktakeMatch.SEARCH})


@pytest.mark.parametrize(
    ("match", "proves"),
    [
        (StocktakeMatch.LABEL, True),
        (StocktakeMatch.SEARCH, True),
        (StocktakeMatch.ISBN, False),
        (None, False),
    ],
)
def test_only_a_sighting_naming_the_very_copy_proves_it_is_back(match, proves):
    assert proves_it_is_back(match) is proves
