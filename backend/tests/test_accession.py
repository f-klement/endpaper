"""The accession number's rules on the Python side alone.

What both implementations must agree on is in `conformance/cases/accession.json`;
what is here is what only this side does, or what a case file cannot state.
"""

import random

import pytest

import accession
import isbn


class TestMinting:
    @pytest.mark.parametrize("book_id", [0, -1, accession.MAX_SERIAL + 1])
    def test_an_id_no_nine_digit_code_can_carry_is_refused(self, book_id: int):
        """Past the serial a code would be ten long, an ISBN-10's length."""
        with pytest.raises(ValueError, match="outside the range"):
            accession.mint(book_id)

    def test_every_minted_code_is_an_accession_number(self):
        ids = [1, accession.MAX_SERIAL, *random.Random(31).sample(range(1, accession.MAX_SERIAL), 500)]
        assert [book_id for book_id in ids if not accession.is_accession(accession.mint(book_id))] == []

    def test_every_minted_code_is_as_wide_as_the_column(self):
        assert len(accession.mint(accession.MAX_SERIAL)) == accession.ACCESSION_LENGTH


class TestTheCheckDigit:
    """The measurement Damm was chosen on, held rather than quoted."""

    @staticmethod
    def _codes() -> list[str]:
        return [
            accession.mint(book_id)
            for book_id in random.Random(25).sample(range(1, accession.MAX_SERIAL), 200)
        ]

    def test_no_single_digit_error_is_accepted(self):
        accepted = [
            mutated
            for code in self._codes()
            for position in range(len(code))
            for digit in "0123456789"
            if digit != code[position]
            and accession.is_accession(mutated := code[:position] + digit + code[position + 1 :])
        ]
        assert accepted == []

    def test_no_adjacent_transposition_is_accepted(self):
        accepted = [
            mutated
            for code in self._codes()
            for position in range(len(code) - 1)
            if code[position] != code[position + 1]
            and accession.is_accession(
                mutated := code[:position] + code[position + 1] + code[position] + code[position + 2 :]
            )
        ]
        assert accepted == []


class TestTheCardNumber:
    """The library card's shape: what a case file cannot state over a sample."""

    @staticmethod
    def _cards() -> list[str]:
        sample = random.Random(827).sample(range(accession.CARD_SERIAL_MAX), 200)
        serials = [0, accession.CARD_SERIAL_MAX, *sample]
        return [accession.card_code(serial) for serial in serials]

    @pytest.mark.parametrize("serial", [-1, accession.CARD_SERIAL_MAX + 1])
    def test_a_serial_no_eleven_digit_card_can_carry_is_refused(self, serial: int):
        with pytest.raises(ValueError, match="outside the range"):
            accession.card_code(serial)

    def test_every_issued_card_is_eleven_long(self):
        assert {len(card) for card in self._cards()} == {accession.CARD_LENGTH}

    def test_every_issued_card_classifies_as_a_card_and_as_nothing_else(self):
        cards = self._cards()
        assert [card for card in cards if accession.classify(card) != "card"] == []
        assert [card for card in cards if accession.is_accession(card) or isbn.parse(card)] == []

    def test_no_single_digit_error_is_accepted(self):
        accepted = [
            mutated
            for card in self._cards()
            for position in range(len(card))
            for digit in "0123456789"
            if digit != card[position]
            and accession.is_card(mutated := card[:position] + digit + card[position + 1 :])
        ]
        assert accepted == []

    def test_no_adjacent_transposition_is_accepted(self):
        accepted = [
            mutated
            for card in self._cards()
            for position in range(len(card) - 1)
            if card[position] != card[position + 1]
            and accession.is_card(
                mutated := card[:position] + card[position + 1] + card[position] + card[position + 2 :]
            )
        ]
        assert accepted == []


class TestThePickupCode:
    def test_every_drawn_code_reads_as_a_pickup_code(self):
        drawn = [accession.pickup_code() for _ in range(500)]
        assert [code for code in drawn if not accession.is_pickup_code(code)] == []

    def test_any_one_character_changed_is_refused(self):
        code = accession.pickup_code()
        changed = [
            code[:at] + other + code[at + 1 :]
            for at in range(len(code))
            for other in accession.PICKUP_ALPHABET
            if other != code[at]
        ]
        assert [typed for typed in changed if accession.is_pickup_code(typed)] == []

    def test_lower_case_and_a_wedges_return_still_read(self):
        code = accession.pickup_code()
        assert accession.is_pickup_code(f"{code.lower()}\n")

    def test_a_minted_card_or_accession_number_is_no_pickup_code(self):
        codes = (accession.card_code(2), accession.mint(7))
        assert [code for code in codes if accession.is_pickup_code(code)] == []
