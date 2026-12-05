"""The SIP2 validation subset, driven as a function over request lines with a fake door. No socket."""

from dataclasses import dataclass, field
from datetime import datetime

import pytest
from hypothesis import given
from hypothesis import strategies as st

import sip2
from models import VALIDATION_CALLER_NAME_MAX
from ratelimit import PATRON_VALIDATION_LIMIT, patron_validation_limiter, validation_caller_key
from schemas.patron_account import VALIDATION_SECRET_MAX, VALIDATION_USER_MAX
from schemas.user import MAX_PASSWORD_BYTES
from sip2 import Caller, Malformed, Request, Session, Unsupported, Verdict, checksum, parse
from tests.strategies import answer_of, witness

NOW = datetime(2026, 12, 1, 9, 30, 5)
DATE = "20261201   Z093005"


VENDOR = Caller(7, "vendor's digest")


@dataclass
class FakeDoor:
    """A door with one caller, `vendor` and `s3cret`, id 7, and one valid patron, `C1` with PIN `1234`."""

    is_open: bool = True
    withdrawn: bool = False
    asked: list[tuple[Caller, str, str]] = field(default_factory=list)

    def open(self) -> bool:
        return self.is_open

    def login(self, user: str, password: str, now: datetime) -> Caller | None:
        return VENDOR if (user, password) == ("vendor", "s3cret") else None

    def validate(self, caller: Caller, patron: str, password: str, now: datetime) -> Verdict:
        self.asked.append((caller, patron, password))
        if self.withdrawn:
            return Verdict.CLOSE
        return Verdict.VALID if (patron, password) == ("C1", "1234") else Verdict.NOT_VALID


LOGIN = b"9300CNvendor|COs3cret|CPdesk|"

#: The HTTP door's bounds, which SIP2 reads its four door fields under.
_BOUNDS = [
    ("AA", VALIDATION_USER_MAX),
    ("AD", MAX_PASSWORD_BYTES),
    ("CN", VALIDATION_CALLER_NAME_MAX),
    ("CO", VALIDATION_SECRET_MAX),
]


def checked(body: str) -> bytes:
    """`body` with a sequence digit and its correct checksum, as a client with error detection sends it."""
    body += "AY1AZ"
    return (body + checksum(body.encode())).encode()


def logged_in(door: FakeDoor | None = None) -> Session:
    session = Session(door or FakeDoor())
    assert session.answer(LOGIN, NOW).data == b"941\r"
    return session


def fields_of(reply: bytes) -> dict[str, str]:
    return {part[:2]: part[2:] for part in reply.decode().rstrip("\r").split("|")[1:] if part}


class TestTheChecksum:
    def test_a_checksum_brings_the_byte_sum_to_zero(self):
        data = b"9300CNvendor|COs3cret|AY1AZ"
        assert (sum(data) + int(checksum(data), 16)) % 0x10000 == 0

    def test_a_checksum_is_four_upper_case_hex_digits(self):
        assert checksum(b"\x01") == "FFFF"

    def test_a_line_with_a_wrong_checksum_is_malformed(self):
        assert isinstance(parse(LOGIN + b"AY1AZ0000"), Malformed)

    def test_a_line_with_its_checksum_in_lower_case_parses(self):
        line = checked("9300CNvendor|COs3cret|").decode()
        assert isinstance(parse((line[:-4] + line[-4:].lower()).encode()), Request)

    def test_a_trailer_followed_by_a_line_feed_is_not_read_as_a_trailer(self):
        request = parse(checked("9300CNvendor|COs3cret|") + b"\n")
        assert isinstance(request, Request)
        assert request.checked is False


class TestParsing:
    def test_a_login_yields_its_fixed_and_variable_fields(self):
        request = parse(LOGIN)
        assert isinstance(request, Request)
        assert request.fixed == ("0", "0")
        assert request.fields == {"CN": "vendor", "CO": "s3cret", "CP": "desk"}

    def test_a_checked_line_yields_its_sequence_digit(self):
        request = parse(checked("9300CNvendor|COs3cret|"))
        assert isinstance(request, Request)
        assert (request.sequence, request.checked) == ("1", True)

    def test_the_trailer_is_not_read_as_a_field(self):
        request = parse(checked("9300CNvendor|COs3cret|"))
        assert isinstance(request, Request)
        assert set(request.fields) == {"CN", "CO"}

    def test_a_last_field_without_its_separator_is_read(self):
        request = parse(b"9300CNvendor|COs3cret")
        assert isinstance(request, Request)
        assert request.fields["CO"] == "s3cret"

    def test_the_first_of_a_repeated_field_wins(self):
        request = parse(b"9300CNvendor|CNother|")
        assert isinstance(request, Request)
        assert request.fields["CN"] == "vendor"

    def test_a_line_too_short_for_its_fixed_fields_is_malformed(self):
        assert isinstance(parse(b"63eng2026"), Malformed)

    def test_a_line_not_in_utf8_is_malformed(self):
        assert isinstance(parse(b"9300CN\xff|"), Malformed)

    def test_a_line_shorter_than_a_command_is_malformed(self):
        assert isinstance(parse(b"9"), Malformed)

    def test_a_line_feed_left_by_a_crlf_client_is_dropped(self):
        assert parse(b"\n" + LOGIN) == parse(LOGIN)

    @pytest.mark.parametrize("command", ["11", "09", "29", "37", "15", "17"])
    def test_a_circulation_command_is_unsupported(self, command):
        assert parse(f"{command}NN{DATE}{DATE}AOlib|".encode()) == Unsupported(command)

    def test_a_request_repr_holds_neither_the_pin_nor_the_secret(self):
        text = repr(parse(f"63001{DATE}{' ' * 10}AAC1|ADpin4711|COsecret0815|".encode()))
        assert "pin4711" not in text
        assert "secret0815" not in text


class TestTheBounds:
    def test_a_line_at_the_bound_parses(self):
        line = LOGIN + b"CP" + b"x" * (sip2.MAX_LINE - len(LOGIN) - 2)
        assert isinstance(parse(line), Request)

    def test_a_line_past_the_bound_is_malformed(self):
        line = LOGIN + b"CP" + b"x" * (sip2.MAX_LINE - len(LOGIN) - 1)
        assert isinstance(parse(line), Malformed)

    @pytest.mark.parametrize(("code", "bound"), _BOUNDS)
    def test_a_field_at_its_bound_parses(self, code, bound):
        assert isinstance(parse(f"9300{code}{'x' * bound}|".encode()), Request)

    @pytest.mark.parametrize(("code", "bound"), _BOUNDS)
    def test_a_field_past_its_bound_is_malformed(self, code, bound):
        assert isinstance(parse(f"9300{code}{'x' * (bound + 1)}|".encode()), Malformed)


class TestLogin:
    def test_a_right_login_is_accepted(self):
        session = Session(FakeDoor())
        assert session.answer(LOGIN, NOW) == sip2.Reply(b"941\r")

    def test_a_wrong_login_is_refused_and_closes(self):
        reply = Session(FakeDoor()).answer(b"9300CNvendor|COwrong|", NOW)
        assert reply == sip2.Reply(b"940\r", close=True)

    def test_a_login_while_the_door_is_shut_is_refused_and_closes(self):
        reply = Session(FakeDoor(is_open=False)).answer(LOGIN, NOW)
        assert reply == sip2.Reply(b"940\r", close=True)

    def test_a_checked_login_is_answered_with_its_sequence_and_checksum(self):
        reply = Session(FakeDoor()).answer(checked("9300CNvendor|COs3cret|"), NOW)
        assert reply.data == b"941AY1AZ" + checksum(b"941AY1AZ").encode() + b"\r"

    def test_any_message_before_a_login_closes(self):
        reply = Session(FakeDoor()).answer(f"23001{DATE}AOlib|AAC1|AD1234|".encode(), NOW)
        assert reply == sip2.Reply(None, close=True)

    def test_an_unreadable_line_before_a_login_closes_without_a_resend(self):
        assert Session(FakeDoor()).answer(b"23", NOW) == sip2.Reply(None, close=True)

    def test_a_patron_verdict_without_a_login_closes_rather_than_asking_the_door(self):
        session = Session(FakeDoor())
        request = parse(f"23001{DATE}AOlib|AAC1|AD1234|".encode())
        assert isinstance(request, Request)
        assert session._verdict(request, NOW) is Verdict.CLOSE

    def test_a_second_login_closes(self):
        assert logged_in().answer(LOGIN, NOW) == sip2.Reply(None, close=True)

    def test_a_crlf_client_is_answered_past_its_first_line(self):
        session = logged_in()
        reply = session.answer(b"\n" + _patron_message("23", "AAC1|AD1234|"), NOW).data
        assert reply is not None
        assert fields_of(reply)["BL"] == "Y"


class TestTheVerdict:
    @pytest.mark.parametrize("command", ["23", "63"])
    def test_a_right_card_and_pin_answer_valid_in_both_fields(self, command):
        reply = logged_in().answer(_patron_message(command, "AAC1|AD1234|"), NOW).data
        assert reply is not None
        assert (fields_of(reply)["BL"], fields_of(reply)["CQ"]) == ("Y", "Y")

    @pytest.mark.parametrize("command", ["23", "63"])
    def test_a_wrong_pin_answers_not_valid_in_both_fields(self, command):
        reply = logged_in().answer(_patron_message(command, "AAC1|AD9999|"), NOW).data
        assert reply is not None
        assert (fields_of(reply)["BL"], fields_of(reply)["CQ"]) == ("N", "N")

    def test_a_request_without_a_pin_is_not_valid_and_never_asks_the_door(self):
        door = FakeDoor()
        reply = logged_in(door).answer(_patron_message("23", "AAC1|"), NOW).data
        assert reply is not None
        assert fields_of(reply)["BL"] == "N"
        assert door.asked == []

    def test_the_door_is_asked_with_the_logged_in_caller(self):
        door = FakeDoor()
        logged_in(door).answer(_patron_message("63", "AAC1|AD1234|"), NOW)
        assert door.asked == [(VENDOR, "C1", "1234")]

    def test_the_personal_name_is_sent_empty(self):
        reply = logged_in().answer(_patron_message("63", "AAC1|AD1234|"), NOW).data
        assert reply is not None
        assert fields_of(reply)["AE"] == ""

    def test_a_valid_patron_status_answer_has_its_whole_fixed_layout(self):
        reply = logged_in().answer(_patron_message("23", "AAC1|AD1234|"), NOW).data
        assert reply == f"24{' ' * 14}001{DATE}AOlib|AAC1|AE|BLY|CQY|\r".encode()

    def test_a_patron_information_answer_carries_six_zero_counts(self):
        reply = logged_in().answer(_patron_message("63", "AAC1|AD9999|"), NOW).data
        assert reply == f"64YYYY{' ' * 10}001{DATE}{'0000' * 6}AOlib|AAC1|AE|BLN|CQN|\r".encode()

    @pytest.mark.parametrize("language", ["eng", "0\n1", "0|1", "0١1"])
    def test_a_language_not_three_ascii_digits_is_answered_unknown(self, language):
        line = f"23{language}{DATE}AOlib|AAC1|AD1234|".encode()
        assert logged_in().answer(line, NOW).data == f"24{' ' * 14}000{DATE}AOlib|AAC1|AE|BLY|CQY|\r".encode()

    @pytest.mark.parametrize("command", ["23", "63"])
    def test_a_patron_message_after_the_door_shuts_closes(self, command):
        door = FakeDoor()
        session = logged_in(door)
        door.is_open = False
        assert session.answer(_patron_message(command, "AAC1|AD1234|"), NOW) == sip2.Reply(None, close=True)

    def test_a_caller_withdrawn_after_its_login_loses_its_connection(self):
        door = FakeDoor()
        session = logged_in(door)
        door.withdrawn = True
        assert session.answer(_patron_message("23", "AAC1|AD1234|"), NOW) == sip2.Reply(None, close=True)


class TestTheCallersWindow:
    def test_one_pin_tried_across_many_cards_and_connections_is_stopped(self):
        door = FakeDoor()
        sessions = [logged_in(door), logged_in(door)]
        limit = PATRON_VALIDATION_LIMIT.max_attempts
        replies = [
            sessions[card % 2].answer(_patron_message("23", f"AAcard{card}|AD1234|"), NOW)
            for card in range(limit + 1)
        ]
        assert [reply.close for reply in replies] == [False] * limit + [True]
        assert len(door.asked) == limit

    def test_a_new_connection_does_not_refill_the_window(self):
        door = FakeDoor()
        for card in range(PATRON_VALIDATION_LIMIT.max_attempts):
            logged_in(door).answer(_patron_message("23", f"AAcard{card}|AD1234|"), NOW)
        assert logged_in(door).answer(_patron_message("23", "AAC1|AD1234|"), NOW).close is True

    def test_checks_through_the_http_door_spend_the_same_window(self):
        for _ in range(PATRON_VALIDATION_LIMIT.max_attempts):
            patron_validation_limiter.check(validation_caller_key(7))
        door = FakeDoor()
        assert logged_in(door).answer(_patron_message("23", "AAC1|AD1234|"), NOW).close is True
        assert door.asked == []


class TestTheOtherMessages:
    def test_sc_status_answers_online_with_the_subset_listed(self):
        reply = logged_in().answer(b"9900802.00", NOW).data
        assert reply == f"98YNNNNN030003{DATE}2.00AO|BXYNNNYYYYYNNNNNNN|\r".encode()

    def test_sc_status_echoes_no_institution(self):
        reply = logged_in().answer(b"9900802.00AOtheirs|", NOW).data
        assert reply == f"98YNNNNN030003{DATE}2.00AO|BXYNNNYYYYYNNNNNNN|\r".encode()

    def test_sc_status_after_the_door_shuts_closes(self):
        door = FakeDoor()
        session = logged_in(door)
        door.is_open = False
        assert session.answer(b"9900802.00", NOW) == sip2.Reply(None, close=True)

    def test_end_patron_session_answers_ended(self):
        reply = logged_in().answer(f"35{DATE}AOlib|AAC1|".encode(), NOW).data
        assert reply == f"36Y{DATE}AOlib|AAC1|\r".encode()

    def test_a_resend_request_repeats_the_last_reply(self):
        session = logged_in()
        last = session.answer(f"35{DATE}AOlib|AAC1|".encode(), NOW).data
        assert session.answer(b"97", NOW).data == last

    def test_a_circulation_message_after_login_closes(self):
        reply = logged_in().answer(f"11YN{DATE}{DATE}AOlib|AAC1|ABitem|".encode(), NOW)
        assert reply == sip2.Reply(None, close=True)

    def test_an_echoed_value_carries_no_line_feed_into_the_reply(self):
        reply = logged_in().answer(f"35{DATE}AOlib|AAC1\nBLY|".encode(), NOW).data
        assert reply == f"36Y{DATE}AOlib|AAC1BLY|\r".encode()


class TestUnreadableLines:
    def test_an_unreadable_line_asks_for_a_resend(self):
        assert logged_in().answer(b"23", NOW) == sip2.Reply(sip2.RESEND)

    def test_unreadable_lines_past_the_bound_close(self):
        session = logged_in()
        replies = [session.answer(b"23", NOW) for _ in range(sip2.MAX_RESENDS + 1)]
        assert [reply.close for reply in replies] == [False] * sip2.MAX_RESENDS + [True]

    def test_a_readable_line_resets_the_count(self):
        session = logged_in()
        for _ in range(sip2.MAX_RESENDS):
            session.answer(b"23", NOW)
        session.answer(b"9900802.00", NOW)
        assert session.answer(b"23", NOW).close is False


# ── Generated lines ───────────────────────────────────────────────────────────
#
# Drawn as a spec and built, since raw bytes rarely get past the command code.
# The secrets are lower case letters no echoed value carries and no reply writes,
# since every code and checksum digit a reply writes is upper case: a secret letter
# found in a reply came from the secret.

_SECRET_LETTERS = "qjxkvw"
_SECRET = st.text(_SECRET_LETTERS, min_size=6, max_size=12)
#: Line ends drawn as atoms of their own: as one character among every UTF-8
#: one they are too rare for the one line property to see an echo carry them.
_ECHO = st.lists(
    st.one_of(
        st.characters(codec="utf-8", exclude_characters=_SECRET_LETTERS), st.sampled_from(["\r", "\n"])
    ),
    max_size=12,
).map("".join)
_CODES = ("93", "99", "23", "63", "35", "97", "11", "9", "")


@st.composite
def _lines(draw: st.DrawFn, secret: str = "") -> bytes:
    """One request line: a command, fixed text, fields, perhaps a trailer and a leading LF."""
    command = draw(st.sampled_from(_CODES))
    fixed = draw(st.sampled_from(["00", f"001{DATE}", f"001{DATE}{' ' * 10}", "0802.00", DATE, ""]))
    fields = draw(st.lists(st.tuples(st.sampled_from(["AA", "AO", "AD", "CN", "CO", "CP", "AY"]), _ECHO)))
    body = command + fixed + "".join(f"{code}{value}|" for code, value in fields)
    body += f"ADC1{secret}|CO{secret}|" if secret else ""
    line = draw(st.sampled_from([body.encode(), checked(body)]))
    return draw(st.sampled_from([b"", b"\n"])) + line + draw(st.sampled_from([b"", b"\xff", b"AZ0000"]))


_ANY_LINE = st.one_of(_lines(), st.binary(max_size=40))
_SECRET_LINE = st.one_of(_lines(), _SECRET.flatmap(_lines))


def _is_a_checked_patron_request(line: bytes) -> bool:
    request = parse(line)
    return isinstance(request, Request) and request.command in {"23", "63"} and request.checked


def _carries_a_secret_pin(line: bytes) -> bool:
    request = parse(line)
    patron = isinstance(request, Request) and request.command in {"23", "63"}
    pin = request.fields.get("AD", "") if patron and isinstance(request, Request) else ""
    return bool(set(pin) & set(_SECRET_LETTERS))


_CONVERSATION = st.tuples(st.booleans(), st.booleans(), st.lists(_ANY_LINE, max_size=6))


def _replies(logs_in: bool, door_open: bool, lines: list[bytes]) -> list[sip2.Reply]:
    door = FakeDoor(is_open=door_open)
    session = Session(door)
    return [session.answer(line, NOW) for line in ([LOGIN] if logs_in else []) + lines]


def _echoes_a_line_end(conversation: tuple[bool, bool, list[bytes]]) -> bool:
    """Whether a line of the conversation was answered and an echoed field of it holds a CR or a LF."""
    logs_in, door_open, lines = conversation
    asked = ([LOGIN] if logs_in else []) + lines
    replies = _replies(logs_in, door_open, lines)
    return any(
        reply.data is not None and _echoed_line_end(line) for line, reply in zip(asked, replies, strict=True)
    )


def _echoed_line_end(line: bytes) -> bool:
    request = parse(line)
    if not isinstance(request, Request) or request.command not in {"23", "63", "35"}:
        return False
    return any(end in request.fields.get(code, "") for code in ("AO", "AA") for end in "\r\n")


@pytest.mark.property
class TestAnyLine:
    @given(line=_ANY_LINE)
    def test_parsing_any_line_is_a_request_a_malformed_line_or_an_unsupported_one(self, line):
        answer_of(parse, line, answers=(Request, Malformed, Unsupported), refuses=None)

    def test_the_lines_reach_a_checked_patron_request(self):
        witness(_ANY_LINE, _is_a_checked_patron_request, reaches="a checked patron request")

    @given(conversation=_CONVERSATION)
    def test_every_reply_is_one_line_ending_in_one_carriage_return(self, conversation):
        for reply in _replies(*conversation):
            if reply.data is not None:
                assert reply.data.endswith(b"\r")
                assert b"\r" not in reply.data[:-1]
                assert b"\n" not in reply.data

    def test_the_conversations_reach_a_reply_to_a_line_echoing_a_line_end(self):
        witness(
            _CONVERSATION, _echoes_a_line_end, reaches="a reply to a line whose echoed field holds a line end"
        )

    @given(lines=st.lists(_SECRET_LINE, max_size=6))
    def test_no_pin_or_secret_sent_is_ever_in_a_reply(self, lines):
        for reply in _replies(True, True, lines):
            assert reply.data is None or not set(reply.data.decode()) & set(_SECRET_LETTERS)

    def test_the_secret_lines_reach_a_patron_request_carrying_a_pin(self):
        witness(_SECRET_LINE, _carries_a_secret_pin, reaches="a patron request whose AD is a drawn secret")

    @given(conversation=_CONVERSATION)
    def test_a_checked_reply_passes_the_parsers_own_checksum(self, conversation):
        for reply in _replies(*conversation):
            if reply.data is not None and b"AZ" in reply.data:
                assert not isinstance(parse(reply.data[:-1]), Malformed)


def _patron_message(command: str, patron_fields: str) -> bytes:
    summary = " " * 10 if command == "63" else ""
    return f"{command}001{DATE}{summary}AOlib|{patron_fields}".encode()
