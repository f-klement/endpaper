"""Tests for backend/schemas/quote.py."""

from schemas.quote import QuoteWithBookOut


class TestTheRowOfTheQuoteListing:
    def test_a_held_cover_is_shown_under_the_book_and_not_its_instance(self):
        """The stored form names the instance; the route reads the id as a
        copy's (owner, Q225)."""
        row = QuoteWithBookOut.model_validate(
            {
                "id": 1,
                "book_id": 2,
                "user_id": 3,
                "text": "A line",
                "created_at": "2026-01-01T00:00:00",
                "updated_at": "2026-01-01T00:00:00",
                "book_title": "A Book",
                "book_cover_url": "/covers/9.jpg?v=0a1b2c3d",
            }
        )

        assert row.book_cover_url == "/covers/2.jpg?v=0a1b2c3d"
