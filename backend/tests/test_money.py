"""Tests for money.py: the currencies a library may charge in, and the
decimals each carries."""

import pytest

from money import EXPONENTS, UnknownCurrency, exponent, exponent_table


class TestTheExponentTable:
    def test_a_repeated_code_is_refused(self):
        with pytest.raises(ValueError, match="listed twice"):
            exponent_table([("EUR", 2), ("EUR", 2)])

    @pytest.mark.parametrize(("code", "places"), [("eur", 2), ("EURO", 2), ("EUR", 4), ("EUR", -1)])
    def test_a_code_or_an_exponent_that_cannot_be_stored_is_refused(self, code, places):
        with pytest.raises(ValueError, match="cannot be stored"):
            exponent_table([(code, places)])

    @pytest.mark.parametrize(("code", "places"), [("EUR", 2), ("JPY", 0), ("KWD", 3), ("CHF", 2)])
    def test_the_vendored_list_carries_each_currency_with_its_decimals(self, code, places):
        assert exponent(code) == places

    def test_an_unknown_code_is_refused(self):
        with pytest.raises(UnknownCurrency):
            exponent("XXX")

    def test_no_fund_code_or_unit_of_account_is_listed(self):
        assert not {"XXX", "XTS", "XAU", "CLF", "UYW", "USN"} & set(EXPONENTS)
