"""The catalogue targets: what a row may say, and what the seeded nine do say."""

import ast
import dataclasses
import math
import pathlib
import re

import pytest
from sqlalchemy import CheckConstraint

import decoders
import fetch
import models
import registry
import sources
import targets
import z3950
from database import Base
from enums import Capability, CatalogueSource, CredentialKind, RecordCharset, RegisteredCatalogue
from tests.helpers import z3950_row


def _seeded(**overrides: object) -> targets.Target:
    """A valid SRU row, so a test can change one field and see what happens."""
    fields: dict[str, object] = {
        "source": CatalogueSource.K10PLUS,
        "rank": 1,
        "transport": targets.Transport.SRU,
        "base_url": "https://sru.k10plus.de/opac-de-627",
        "reader": targets.Reader.MARC_PLAIN,
        "answers_lookup": True,
        "answers_search": True,
        "metered": False,
        "needs_key": False,
        "serves_groups": frozenset(),
        "sru_version": "1.1",
        "query_parameter": "query",
        "query_language": targets.QueryLanguage.CQL,
        "record_schema": "marcxml",
        "isbn_index": "pica.isb",
        "title_index": "pica.all",
        "title_query_shape": targets.TitleQuery.ANDED_TERMS,
        "lookup_records": 5,
        "search_multiplier": 3,
        "search_cap": 50,
    }
    fields.update(overrides)
    return targets.Target(**fields)  # type: ignore[arg-type]


class TestAZ3950RowCarriesWhatTheDoorNeeds:
    """What a Z39.50 row must carry, and what it may not."""

    def test_a_complete_row_names_where_the_door_connects(self):
        assert z3950_row().z3950_target == z3950.Target(
            host="catalogue.example",
            port=2100,
            database="nopac",
            syntax=z3950.Syntax.MARC21,
            charset=RecordCharset.UTF8,
        )

    def test_both_queries_are_the_seams_pqf(self):
        row = z3950_row()
        assert row.isbn_query("9788804668237") == z3950.isbn_query("9788804668237")
        assert row.title_query(["il", "nome", "della", "rosa"]) == z3950.title_query("il nome della rosa")

    def test_an_sru_row_has_no_z3950_address(self):
        with pytest.raises(ValueError, match=r"not a Z39\.50 row"):
            _ = _seeded().z3950_target

    @pytest.mark.parametrize(
        "base_url",
        [
            "https://catalogue.example:2100/nopac",
            "z3950://catalogue.example/nopac",
            "z3950://user@catalogue.example:2100/nopac",
            "z3950://Catalogue.example:2100/nopac",
            "z3950://catalogue.example:0/nopac",
            "z3950://catalogue.example:65536/nopac",
            "z3950://catalogue.example:0210/nopac",
            "z3950://catalogue.example:2100/nopac?x=1",
            "z3950://catalogue.example:2100/",
        ],
    )
    def test_an_address_outside_the_grammar_is_refused(self, base_url):
        with pytest.raises(ValueError, match="z3950://host:port/database"):
            z3950_row(base_url=base_url)

    @pytest.mark.parametrize(
        ("overrides", "message"),
        [
            ({"record_schema": z3950.Syntax.OTHER.value}, "cannot read record syntax"),
            ({"record_schema": "marcxml"}, "cannot read record syntax"),
            ({"reader": targets.Reader.MODS}, "cannot read record syntax"),
            ({"record_charset": None}, "character set"),
            ({"record_charset": "utf8"}, "character set"),
            ({"query_language": targets.QueryLanguage.CQL}, "asked in PQF"),
            ({"isbn_index": "dc.isbn"}, "no SRU fields"),
            ({"sru_version": "1.1"}, "no SRU fields"),
            ({"title_query_shape": targets.TitleQuery.QUOTED_ALL}, "one shape"),
            ({"needs_key": True}, "carries no credential"),
            ({"isbn_attribute": None}, "not a PQF use attribute"),
            ({"lookup_records": z3950.MAX_RECORDS + 1}, "1 to"),
            ({"lookup_records": 0}, "1 to"),
            ({"search_cap": z3950.MAX_RECORDS + 1}, "1 to"),
            ({"search_multiplier": 0}, "1 to"),
        ],
    )
    def test_a_row_the_door_could_not_serve_is_refused(self, overrides, message):
        with pytest.raises(ValueError, match=message):
            z3950_row(**overrides)

    def test_a_unimarc_row_is_read_by_the_unimarc_reader(self):
        row = z3950_row(
            record_schema=z3950.Syntax.UNIMARC.value,
            record_charset=RecordCharset.ISO5426,
            reader=targets.Reader.UNIMARC,
        )
        assert row.z3950_target.syntax is z3950.Syntax.UNIMARC

    def test_a_unimarc_row_is_refused_a_marc21_reader(self):
        with pytest.raises(ValueError, match="cannot read record syntax"):
            z3950_row(record_schema=z3950.Syntax.UNIMARC.value, reader=targets.Reader.MARC_PLAIN)

    def test_a_row_answering_no_search_needs_no_search_counts(self):
        assert not z3950_row(answers_search=False, search_multiplier=0, search_cap=0).answers_search

    def test_only_a_z3950_row_names_a_character_set(self):
        with pytest.raises(ValueError, match=r"only a Z39\.50 row"):
            _seeded(record_charset=RecordCharset.UTF8)

    def test_a_transport_that_is_not_a_member_is_refused(self):
        """A bare string would match the dispatch by equality and skip the type."""
        with pytest.raises(ValueError, match="is not a Transport"):
            z3950_row(transport="z3950")


class TestTheSeededRosterSaysWhatTheRulesSay:
    """The nine rows, against the constants derived from them and beside them."""

    def test_the_roster_is_the_whole_closed_enum(self):
        assert sorted(targets.SEEDED) == sorted(CatalogueSource)

    def test_each_row_names_itself(self):
        """A row filed under the wrong key would label every record it parses."""
        for source, target in targets.SEEDED.items():
            assert target.source is source

    def test_rank_is_the_default_order(self):
        """`rank` is a copy of `sources.DEFAULT_ORDER` and nothing reads it.

        Pinned for exactly that reason: a copy nothing reads is a copy nothing
        notices going stale, and #130 is where it starts being read.
        """
        assert [target.source for target in sorted(targets.SEEDED.values(), key=lambda t: t.rank)] == list(
            sources.DEFAULT_ORDER
        )

    def test_only_the_dnb_waives_the_isbn_claim(self):
        """Everywhere else that check is the identity test, and at the ÖNB it is
        the whole defence against a mistyped index answering with the catalogue.

        A set equality rather than a spot check, so widening it costs an argument
        rather than passing quietly.
        """
        assert {target.source for target in targets.SEEDED.values() if not target.requires_isbn_claim} == {
            CatalogueSource.DNB
        }

    def test_only_the_dnb_is_read_for_author_identifiers(self):
        """The ÖNB's and the NLG's `100 $0` are withheld rather than unmapped.

        Same shape as the ISBN claim pin, and for the same reason: a decision
        somebody took on a measurement should not be reversible by a default.
        """
        assert {target.source for target in targets.SEEDED.values() if target.reads_author_identifiers} == {
            CatalogueSource.DNB
        }

    def test_every_seeded_bound_is_whole_seconds(self):
        """YAZ is handed whole seconds, so a fraction in a seed is a wait nobody gets.

        `Target.timeout_seconds` says why a Z39.50 seed carries a second more.
        """
        bounds = [target.timeout_seconds for target in targets.SEEDED.values()]
        assert all(bound is None or bound == int(bound) for bound in bounds)

    @pytest.mark.parametrize(
        "seconds", [0.0, -1.0, math.nan, math.inf, targets.TIMEOUT_CEILING_SECONDS + 0.5]
    )
    def test_a_bound_outside_one_requests_ceiling_is_refused(self, seconds):
        """NaN is the one an inverted comparison lets through: it fails every comparison."""
        with pytest.raises(ValueError, match="timeout_seconds"):
            z3950_row(timeout_seconds=seconds)

    def test_a_bound_at_one_requests_ceiling_is_accepted(self):
        ceiling = targets.TIMEOUT_CEILING_SECONDS
        assert z3950_row(timeout_seconds=ceiling).timeout_seconds == ceiling

    def test_the_ceiling_is_the_lower_of_the_two_transports(self):
        """An SRU row is bounded by `fetch`'s wait, so the Z39.50 figure alone could widen it."""
        assert min(fetch.TIMEOUT_SECONDS, z3950.TIMEOUT_SECONDS) == targets.TIMEOUT_CEILING_SECONDS

    @pytest.mark.parametrize(
        ("table", "constraint"),
        [
            (models.CatalogueTarget.__tablename__, "ck_catalogue_targets_timeout"),
            (models.CatalogueTargetFork.__tablename__, "ck_catalogue_target_forks_timeout"),
        ],
    )
    def test_the_database_rule_is_the_same_ceiling(self, table, constraint):
        """Each timeout rule carries the figure as a literal, as a revision must:
        the seeded row's and the fork overlay's, which edits the same bound."""
        check = next(
            one
            for one in Base.metadata.tables[table].constraints
            if isinstance(one, CheckConstraint) and one.name == constraint
        )
        assert f"timeout_seconds <= {targets.TIMEOUT_CEILING_SECONDS}" in str(check.sqltext)

    def test_every_row_is_seeded_with_an_origin_its_transport_speaks(self):
        """Every address parses to an origin, and none carries a credential."""
        for target in targets.SEEDED.values():
            origin = targets.origin(target.base_url)
            assert origin in targets.SEEDED_ORIGINS
            assert "@" not in origin
            schemes = (
                ("z3950://",) if target.transport is targets.Transport.Z3950 else ("http://", "https://")
            )
            assert origin.startswith(schemes), target.source

    def test_the_origins_are_one_per_host_and_carry_the_scheme(self):
        """Scheme and port, not a bare host: nine targets speak no TLS and a
        hostname allowlist would let the HTTPS ones join them.

        **Counted rather than listed**, and the count is the thing: two of the
        nine authenticate, so a plaintext origin is no longer only a question
        of what an eavesdropper reads.
        `tests/test_metadata.py::TestThePlaintextSourcesAreCounted` names them
        and checks the two documents that state the number.
        """
        assert {
            targets.origin(target.base_url) for target in targets.SEEDED.values()
        } == targets.SEEDED_ORIGINS
        plaintext = {o for o in targets.SEEDED_ORIGINS if not o.startswith("https://")}
        assert len(plaintext) == 9


class TestARowCannotCarryQueryStructure:
    """`__post_init__` is where an invariant that ties two fields together lives."""

    @pytest.mark.parametrize(
        "index",
        ["num=1 or num", "alma isbn", 'dc."isbn"', "dc.isbn\n", "(num)", "", "1num"],
    )
    def test_an_index_that_is_not_a_name_is_refused(self, index):
        with pytest.raises(ValueError, match="not an index name"):
            _seeded(isbn_index=index)

    @pytest.mark.parametrize("index", ["num", "WOE", "pica.isb", "alma.isbn", "dc.t_x"])
    def test_an_index_name_is_accepted(self, index):
        assert _seeded(isbn_index=index).isbn_index == index

    @pytest.mark.parametrize(
        "parameter",
        [
            "version",
            "operation",
            "maximumRecords",
            "recordSchema",
            # Case folded, and this arm is the one that was open. A dict key
            # collides only on an exact match, so this displaces nothing in the
            # request we build; a target that reads parameter names case
            # insensitively sees two `recordSchema` values and picks one.
            "RECORDSCHEMA",
            "Version",
        ],
    )
    def test_a_query_parameter_may_not_displace_an_sru_parameter(self, parameter):
        """Otherwise the query replaces the version and no query is sent."""
        with pytest.raises(ValueError, match="is an SRU parameter already"):
            _seeded(query_parameter=parameter)

    def test_the_parameter_the_roster_uses_is_still_accepted(self):
        """The other half of the diagonal: it must not refuse everything."""
        assert _seeded(query_parameter="query").query_parameter == "query"

    def test_a_float_use_attribute_is_refused(self):
        """`7.0 in {7}` is True, and `z3950.query` refuses a float.

        So membership alone built a row whose query could not be sent, which is
        one rule enforced in two places and disagreeing about it.
        """
        with pytest.raises(ValueError, match=r"not a PQF use attribute: 7\.0"):
            _seeded(
                query_language=targets.QueryLanguage.PQF,
                isbn_index="",
                answers_search=False,
                title_index="",
                title_query_shape=None,
                isbn_attribute=7.0,
            )

    def test_only_the_dnb_may_waive_the_isbn_claim_at_construction(self):
        """The CHECK constraint refuses this and `__post_init__` did not.

        Three statements of one rule, and they have to agree: the dataclass, the
        constraint a restore writes through, and the roster pin above.
        """
        with pytest.raises(ValueError, match="only the DNB may waive the ISBN identity check"):
            _seeded(requires_isbn_claim=False)
        waived = dataclasses.replace(targets.SEEDED[CatalogueSource.DNB], requires_isbn_claim=False)
        assert not waived.requires_isbn_claim

    def test_a_use_attribute_this_application_does_not_know_is_refused(self):
        """The column is an integer and SQLite's affinity is a preference."""
        with pytest.raises(ValueError, match="not a PQF use attribute"):
            _seeded(
                query_language=targets.QueryLanguage.PQF,
                isbn_index="",
                answers_search=False,
                title_index="",
                title_query_shape=None,
                isbn_attribute="7 @and @attr 1=4 anything",
            )

    def test_the_seeded_use_attribute_is_accepted(self):
        target = _seeded(
            query_language=targets.QueryLanguage.PQF,
            isbn_index="",
            answers_search=False,
            title_index="",
            title_query_shape=None,
            isbn_attribute=z3950.USE_ISBN,
        )
        assert target.isbn_query("9783319522678") == '@attr 1=7 "9783319522678"'

    def test_a_pqf_target_may_not_answer_a_title_search(self):
        """This is what makes `_sru_search` catching only `targets.BadQuery`
        correct: a PQF query cannot be built on the search path at all."""
        with pytest.raises(ValueError, match="only a CQL target can answer a search"):
            _seeded(query_language=targets.QueryLanguage.PQF, isbn_attribute=7)

    def test_a_catalogue_row_may_not_name_the_other_familys_reader(self):
        """The one rule `enums.SourceFamily` exists for, at the one place a row
        could break it.

        `metadata.resolve` catches this only for a row that also declares a
        capability, so a row naming an import family reader and answering
        nothing would otherwise construct and sit in the roster, where every
        door onto a member's ISBN lookup is keyed.
        """
        for reader in decoders.IMPORT_READERS:
            with pytest.raises(ValueError, match="import family"):
                _seeded(reader=reader)

    def test_that_refusal_is_derived_from_the_set_rather_than_naming_a_reader(self):
        """The control: the arm above passes vacuously against an empty set, and
        an empty set is what a future edit would leave behind."""
        assert decoders.IMPORT_READERS
        assert not decoders.IMPORT_READERS & {target.reader for target in targets.SEEDED.values()}

    def test_a_bespoke_row_carries_no_query_grammar(self):
        """An index sitting unused on a row is a row somebody reads as the one
        being asked."""
        with pytest.raises(ValueError, match="a bespoke target carries no SRU fields"):
            targets.Target(
                source=CatalogueSource.OPEN_LIBRARY,
                rank=2,
                transport=targets.Transport.BESPOKE,
                base_url="https://openlibrary.org",
                reader=targets.Reader.OPEN_LIBRARY,
                answers_lookup=True,
                answers_search=True,
                metered=False,
                needs_key=False,
                serves_groups=frozenset(),
                isbn_index="dc.isbn",
            )

    def test_a_marc_knob_on_a_reader_that_reads_no_marc_is_refused(self):
        with pytest.raises(ValueError, match="a MARC21 knob on a reader that is not a MARC21 reader"):
            _seeded(
                reader=targets.Reader.MODS,
                answers_lookup=False,
                isbn_index="",
                refuses_component_parts=True,
            )

    def test_a_lookup_that_asks_for_no_records_is_refused(self):
        with pytest.raises(ValueError, match="answers a lookup and asks for no records"):
            _seeded(lookup_records=0)


class TestAnSruRowNamesEverythingARequestNeeds:
    @pytest.mark.parametrize("missing", ["sru_version", "query_parameter"])
    def test_a_row_with_no_version_or_no_query_parameter_is_refused(self, missing):
        with pytest.raises(ValueError, match="needs a version and a parameter"):
            _seeded(**{missing: ""})

    def test_a_row_with_no_query_language_is_refused(self):
        with pytest.raises(ValueError, match="needs a query language"):
            _seeded(query_language=None)

    def test_a_title_index_that_is_not_a_name_is_refused(self):
        with pytest.raises(ValueError, match="not an index name"):
            _seeded(title_index="pica.all=x or pica.all")

    def test_a_row_that_searches_with_no_query_shape_is_refused(self):
        with pytest.raises(ValueError, match="answers a search and names no query shape"):
            _seeded(title_query_shape=None)

    @pytest.mark.parametrize("field", ["search_multiplier", "search_cap"])
    def test_a_row_that_searches_for_no_records_is_refused(self, field):
        with pytest.raises(ValueError, match="answers a search and asks for no records"):
            _seeded(**{field: 0})

    def test_a_row_that_answers_no_search_builds_no_title_query(self):
        target = _seeded(answers_search=False, title_index="", title_query_shape=None)
        with pytest.raises(targets.BadQuery):
            target.title_query(["dune"])


class TestABespokeRowCarriesNoQueryShape:
    def test_a_use_attribute_on_a_bespoke_row_is_refused(self):
        with pytest.raises(ValueError, match="a bespoke target carries no query shape"):
            targets.Target(
                source=CatalogueSource.OPEN_LIBRARY,
                rank=2,
                transport=targets.Transport.BESPOKE,
                base_url="https://openlibrary.org",
                reader=targets.Reader.OPEN_LIBRARY,
                answers_lookup=True,
                answers_search=True,
                metered=False,
                needs_key=False,
                serves_groups=frozenset(),
                isbn_attribute=7,
            )


class TestTheIsbn10RetryIsARowsAndOnlyWhereTheQueryIsOurs:
    def test_a_retrying_row_asks_the_ten_digit_form_second(self):
        assert z3950_row(retries_as_isbn10=True).isbn_forms("9780743273565") == (
            "9780743273565",
            "0743273567",
        )

    def test_a_979_isbn_has_no_ten_digit_form_to_ask(self):
        assert z3950_row(retries_as_isbn10=True).isbn_forms("9791259690760") == ("9791259690760",)

    def test_a_bespoke_row_may_not_retry(self):
        """Its adapter builds its own request, so a retry asks the same thing twice."""
        row = targets.SEEDED[CatalogueSource.OPEN_LIBRARY]
        with pytest.raises(ValueError, match="retries as an ISBN-10"):
            dataclasses.replace(row, retries_as_isbn10=True)


class TestTheQueryIsBuiltHereAndNowhereElse:
    """`cql_term` and `z3950.pqf_term` are the only two doors a value goes through."""

    @pytest.mark.parametrize(
        "value",
        ['a"b', "a=b", "a<b", "a(b", "a)b", "a/b", "a\\b", "a b", "a\x00b", "", "a\nb"],
    )
    def test_a_value_that_is_not_a_term_is_refused(self, value):
        with pytest.raises(targets.BadQuery):
            targets.cql_term(value)

    @pytest.mark.parametrize("value", ["a*b", "a?b", "a^b", "*", "??"])
    def test_cqls_masking_characters_are_refused(self, value):
        """`*` and `?` mask and `^` anchors, inside a quoted phrase as well, so a
        term carrying one is a wildcard rather than a word."""
        with pytest.raises(targets.BadQuery):
            targets.cql_term(value)

    def test_a_phrase_refuses_a_term_before_the_quotes_are_added(self):
        with pytest.raises(targets.BadQuery):
            targets.cql_phrase(["moby", 'dick"'])

    def test_the_seeded_lookup_queries_are_what_the_adapters_built(self):
        """Byte for byte, and the first five are the constants #127 deleted.

        **The count in that sentence is the history and not the dict below**,
        which has grown since and will again. The BNE was the sixth, the BNA the
        seventh and the BNU the eighth, and none was ever an adapter: they are
        the lookup targets that arrived as a row alone.
        """
        isbn = "9783825354077"
        assert {
            source.value: targets.SEEDED[source].isbn_query(isbn)
            for source in targets.SEEDED
            if targets.SEEDED[source].transport is targets.Transport.SRU
            and targets.SEEDED[source].answers_lookup
        } == {
            "dnb": f"num={isbn}",
            "k10plus": f"pica.isb={isbn}",
            "oenb": f"alma.isbn={isbn}",
            "nlg": f"dc.isbn={isbn}",
            "nkp": f'@attr 1=7 "{isbn}"',
            "bne": f"alma.isbn={isbn}",
            "bn_pl": f"alma.isbn={isbn}",
            "libris": f"bath.isbn={isbn}",
            "kb_dk": f"alma.isbn={isbn}",
            "bibsys": f"alma.isbn={isbn}",
            "melinda": f"bath.isbn={isbn}",
            "bna": f'@attr 1=7 "{isbn}"',
            "bnu": f'@attr 1=7 "{isbn}"',
        }

    def test_the_seeded_record_schemas_are_what_each_catalogue_answers(self):
        """Melinda answers a schema it does not know with `numberOfRecords 1`, no
        record and no diagnostic, so a wrong value there turns every lookup into a
        quiet miss. `test_schema` compares the migration with these rows, so a value
        wrong in both is caught here. An empty one sends none."""
        assert {
            source.value: targets.SEEDED[source].sru_params("x", 1).get("recordSchema", "")
            for source in targets.SEEDED
            if targets.SEEDED[source].transport is targets.Transport.SRU
        } == {
            "dnb": "MARC21-xml",
            "k10plus": "marcxml",
            "oenb": "marcxml",
            "nlg": "marcxml",
            "nkp": "",
            "bne": "marcxml",
            "bn_pl": "marcxml",
            "libris": "marcxml",
            "kb_dk": "marcxml",
            "bibsys": "marcxml",
            "melinda": "marcxml",
            "bna": "",
            "bnu": "",
            "bnf": "dublincore",
            "loc": "mods",
        }

    def test_the_seeded_search_queries_are_what_the_adapters_built(self):
        terms = ["wien", "geschichte"]
        assert {
            source.value: targets.SEEDED[source].title_query(terms)
            for source in targets.SEEDED
            if targets.SEEDED[source].transport is targets.Transport.SRU
            and targets.SEEDED[source].answers_search
        } == {
            "dnb": "WOE=wien geschichte",
            "k10plus": "pica.all=wien and pica.all=geschichte",
            "oenb": "alma.title=wien and alma.title=geschichte",
            "nlg": "dc.title=wien and dc.title=geschichte",
            "bnf": 'bib.anywhere all "wien geschichte"',
            "loc": 'dc.title="wien geschichte"',
        }

    def test_the_request_parameters_are_what_the_adapters_built(self):
        """The whole dict, not only the query: a version or a record schema is as
        able to be wrong as an index."""
        dnb = targets.SEEDED[CatalogueSource.DNB]
        assert dnb.sru_params(dnb.isbn_query("9783825354077"), dnb.lookup_records) == {
            "version": "1.1",
            "operation": "searchRetrieve",
            "query": "num=9783825354077",
            "recordSchema": "MARC21-xml",
            "maximumRecords": "5",
        }
        nkp = targets.SEEDED[CatalogueSource.NKP]
        assert nkp.sru_params(nkp.isbn_query("9783319522678"), nkp.lookup_records) == {
            "version": "1.1",
            "operation": "searchRetrieve",
            "x-pquery": '@attr 1=7 "9783319522678"',
            "maximumRecords": "1",
        }

    def test_a_target_that_takes_no_record_schema_sends_none(self):
        """The NKP answers with its own Dublin Core whatever is asked for."""
        nkp = targets.SEEDED[CatalogueSource.NKP]
        assert "recordSchema" not in nkp.sru_params("x", 1)

    def test_the_search_page_size_is_the_multiplier_under_the_cap(self):
        assert targets.SEEDED[CatalogueSource.DNB].search_records(10) == 30
        assert targets.SEEDED[CatalogueSource.DNB].search_records(100) == 50
        assert targets.SEEDED[CatalogueSource.BNF].search_records(10) == 20


class TestAnAddressThatWillNotParseFailsClosed:
    def test_an_unterminated_ipv6_literal_is_an_empty_origin(self):
        """`urlsplit` raises on it, which is neither `BadQuery` nor an
        `httpx.HTTPError`, so it would escape both of the SRU door's handlers."""
        assert targets.origin("http://[::1/x") == ""
        assert "" not in targets.SEEDED_ORIGINS

    def test_a_credential_in_an_address_is_a_different_origin(self):
        """`netloc` and not `hostname`, which is what refuses this by comparison
        alone: the host a person reads is not the host a client connects to."""
        assert targets.origin("https://services.dnb.de@evil.test/sru/dnb") not in targets.SEEDED_ORIGINS


class TestTheIndexPatternIsExact:
    def test_it_is_anchored_at_both_ends_without_a_trailing_newline(self):
        """`$` matches before a trailing newline, so this is `fullmatch`."""
        assert targets._INDEX.fullmatch("alma.isbn")
        assert not targets._INDEX.fullmatch("alma.isbn\n")

    def test_the_pattern_source_names_no_dollar(self):
        """A `$` back in the pattern would restore the newline hole under
        `fullmatch` for a caller that later switched back to `match`."""
        assert "$" not in targets._INDEX.pattern

    def test_every_seeded_index_matches_it(self):
        for target in targets.SEEDED.values():
            for index in (target.isbn_index, target.title_index):
                if index:
                    assert re.fullmatch(targets._INDEX.pattern, index)


class TestARowDeclaresWhatItCanBeAskedForInOneStatement:
    """`Target.capabilities`, and the columns under it are storage.

    The values the roster declares are pinned once, in
    `test_house_rules.py::test_the_derived_sets_are_the_rows`. These are about
    the declaration rather than about the roster: that the vocabulary is whole,
    and that every member of it means something on this roster.
    """

    def test_the_projection_has_an_arm_for_every_capability(self):
        """A member with no arm is a capability that reads False everywhere and
        says nothing about it.

        **Derived from the enum and read off the source**, so a member added
        later is covered by being added rather than by being remembered. Read
        with `ast` off `Target.capabilities` alone, because a name that appears
        anywhere else in the module would satisfy a text search on a property
        that never mentions it.
        """
        module = ast.parse(pathlib.Path(targets.__file__).read_text(encoding="utf-8"))
        [row] = [
            node
            for node in ast.walk(module)
            if isinstance(node, ast.FunctionDef) and node.name == "capabilities"
        ]
        named = {
            node.attr
            for node in ast.walk(row)
            if isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "Capability"
        }

        assert named == {member.name for member in Capability}

    @pytest.mark.parametrize("capability", list(Capability))
    def test_every_capability_is_declared_by_some_row(self, capability):
        """A member no catalogue holds is a vocabulary word for nothing here.

        **Only one direction is asserted.** A capability every catalogue holds
        is still worth having, because the vocabulary is shared with the other
        source family and an importer may be the one that lacks it. A capability
        **no** row holds is the one that cannot be right, since nothing on
        either side has yet been measured against it.
        """
        assert [target for target in targets.SEEDED.values() if target.can(capability)], capability

    def test_a_row_can_lack_one(self):
        """The control: the row above would pass on a projection that answered
        True for everything."""
        assert not targets.SEEDED[CatalogueSource.NKP].can(Capability.ANSWERS_TITLE_SEARCH)


class TestARowNamesTheSecretItsOwnDoorTakes:
    """`Target.secret`, and the two disagreements a row can hold on its own.

    **The column exists because a reader is coarser than the question.**
    `dublin_core_bare` serves the Czech National Library, which authenticates
    nothing, and the Argentine row, which needs a credential, so no table keyed
    on a reader can answer which secret a door is entitled to. `targets.Secret`
    says it about the row, and `metadata._lookup_one` reads it.

    **What these arms cannot see is the roster**, because the roster names one
    secret on one row. The dispatch side is
    `test_metadata.py::TestOnlyTheKeysOwnerIsHandedIt`, which constructs the
    rows this roster has not got.
    """

    def test_a_row_that_needs_no_credential_may_not_name_a_secret(self):
        """A key claimed by a row that pays for nothing is somebody else's key.

        This is the refusal that makes the enum worth more than a boolean: the
        member names an owner, so the row claiming it is claiming one named
        source's quota rather than "a credential".
        """
        with pytest.raises(ValueError, match="needs no credential"):
            _seeded(
                transport=targets.Transport.BESPOKE,
                base_url="https://www.googleapis.com/books/v1/volumes",
                reader=targets.Reader.GOOGLE_BOOKS,
                sru_version="",
                query_parameter="",
                query_language=None,
                record_schema="",
                isbn_index="",
                title_index="",
                title_query_shape=None,
                lookup_records=0,
                search_multiplier=0,
                search_cap=0,
                needs_key=False,
                secret=targets.Secret.GOOGLE_BOOKS_KEY,
            )

    def test_an_sru_row_may_not_name_a_secret(self):
        """An SRU login is sealed against an origin and goes out through
        `fetch`, so a secret on such a row is a value nothing would read."""
        with pytest.raises(ValueError, match="sealed"):
            _seeded(needs_key=True, secret=targets.Secret.GOOGLE_BOOKS_KEY)

    def test_no_other_seeded_row_names_a_secret(self):
        assert [
            source for source, row in targets.SEEDED.items() if row.secret is not targets.Secret.NONE
        ] == [CatalogueSource.GOOGLE_BOOKS]

    def test_a_bare_string_is_not_a_secret(self):
        """`Secret` is a `StrEnum`, so its member equals its own string.

        Three sites read this field and two of them compare with `is`, under
        which `"google_books_key"` is not the member, while `metadata._lookup_one`
        matches and `match` compares with `==`, under which it is. A bare string
        would therefore be refused a key by the arms above and handed one by the
        dispatch. Refused by type here, at the one site that writes the field, so
        the three agree because the value cannot exist rather than because three
        spellings were kept in step.

        **The path this is for is a row read back from its columns**, which does
        not go through `metadata.resolve`. A seeded row carrying one is refused
        at boot by that function instead.
        """
        with pytest.raises(ValueError, match="is not a Secret"):
            _seeded(
                transport=targets.Transport.BESPOKE,
                base_url="https://www.googleapis.com/books/v1/volumes",
                reader=targets.Reader.GOOGLE_BOOKS,
                sru_version="",
                query_parameter="",
                query_language=None,
                record_schema="",
                isbn_index="",
                title_index="",
                title_query_shape=None,
                lookup_records=0,
                search_multiplier=0,
                search_cap=0,
                needs_key=True,
                secret="google_books_key",
            )

    def test_omitting_it_answers_none(self):
        """The default is the value that fails loudly downstream rather than the
        one that is believed: a bespoke row needing a credential and naming no
        secret is refused by `metadata.resolve`."""
        assert _seeded().secret is targets.Secret.NONE

    @pytest.mark.parametrize(
        ("source", "kind"),
        [
            (CatalogueSource.BNE, CredentialKind.NONE),
            (CatalogueSource.GOOGLE_BOOKS, CredentialKind.API_KEY),
            (CatalogueSource.BNA, CredentialKind.LOGIN),
        ],
    )
    def test_the_store_a_credential_lives_in_is_read_off_the_row(self, source, kind):
        """One row of each kind, so a projection answering one value for all is red."""
        assert targets.SEEDED[source].credential_kind is kind


#: The readers a catalogue row may name, derived from the import registry rather
#: than listed, and the population the control arm below runs over.
#:
#: **Asserted non empty here rather than inside that arm**, for the reason
#: `test_decoders.py` states beside its own population: an empty parametrisation
#: is one skipped test, a skip is a pass, and an assertion in the body of an arm
#: that never runs cannot see the vacuity it is there to catch.
#:
#: **What it guards is the expression on the line below it, not a widened import
#: registry.** That registry cannot reach this: widening it to the whole enum
#: refuses every seeded row at `targets` import, which dies in the shared
#: fixtures before anything here is collected, at a different exit. So the
#: message says what an edit here would do, because a message naming a cause it
#: cannot fire on aims the next reader's repair at the wrong thing, and a wrong
#: diagnosis in a loud failure is worse than a vague one.
_READERS_A_ROW_MAY_NAME = sorted(set(targets.Reader) - decoders.IMPORT_READERS)
assert _READERS_A_ROW_MAY_NAME, "the subtraction above leaves no reader for the control arm"


class TestARowNamesAReaderAndNotItsSpelling:
    """`Target.reader`, refused by type at the one site the row writes it.

    **The field is read under two disciplines and `Reader` is a `StrEnum`**, so
    a member hashes as its own value: a bare `"marc_plain"` is in
    `decoders.MARC_READERS`, is a key of a reader table exactly where its member
    is, passes
    `metadata.resolve`, and is not the member where `metadata._marc_build` asks
    `is`. Such a row is parsed by `_dnb_record` having asked for
    `_k10plus_record`, and every record comes back read the other way round with
    no error anywhere.

    **What these arms check is the refusal, not the readers.** They fire at
    construction and say nothing about the six sites themselves; what makes the
    sites agree is that the value cannot exist, and the arms are what pins that.

    **What goes past them.** A row read back from its columns does not come
    through here at all, and **that is a policy the whole table is missing
    rather than a gap on this column**: of the five enum valued columns on
    `catalogue_targets`, `transport` is the only one whose value set a CHECK
    names, and `reader`, `query_language` and `title_query_shape` are in the
    same position, `source` being named only by the ISBN claim waiver. A
    constraint defends the Core write path, which is a different mechanism from
    a constructor refusal and not one a refusal can stand in for.
    `main.seed_catalogue_targets` writes the table and #130 is where a row is
    read back out of it. A decoding built from a file rather than from a row is
    the other side, refused in `decoders.Decoding` and pinned by
    `test_decoders.py::TestADecodingIsValidatedWhereverItIsBuilt`.

    **A partial widening of either registry shrinks a derived population without
    emptying it, and nothing here would see that.** The assertions beside the
    two populations catch only the empty case, and the arms that pin those
    registries name their own readers, so a registry widened by a reader they do
    not name leaves an arm covering one member fewer, silently. Nothing in
    either file compares a population's size against anything, deliberately:
    that is the enumeration one level up, and it is the shape this file's
    neighbours already refuse.

    **`test_classifications.py` restates the MARC pair rather than deriving
    it**, at three sites, as the written out `[Reader.MARC_GND,
    Reader.MARC_PLAIN]`. It agrees with `decoders.MARC_READERS` today, measured:
    the same two members and no others. It is a second spelling of the same
    fact, so a widening of the registry would leave it naming two where the
    registry names three, and it belongs to whoever widens that registry rather
    than here.
    """

    @pytest.mark.parametrize("reader", list(targets.Reader))
    def test_a_readers_own_string_is_not_that_reader(self, reader):
        """Every member, derived from the enum rather than listed, so a tenth
        reader is covered by existing.

        `reader.value` is exactly what `main.seed_catalogue_targets` writes into
        the column, which is the value a readback would hand back.
        """
        with pytest.raises(ValueError, match="is not a Reader"):
            _seeded(reader=reader.value)

    @pytest.mark.parametrize("reader", _READERS_A_ROW_MAY_NAME)
    def test_and_the_member_itself_is_carried(self, reader):
        """The control: the refusal is on the type and not on the reader.

        The import family is excluded because the row refuses it for its own
        reason, which the next arm is about.
        """
        assert _seeded(reader=reader).reader is reader

    def test_the_import_family_is_still_refused_by_its_own_rule(self):
        """The member spelling reaches the refusal below it and gets that
        message, rather than this one."""
        with pytest.raises(ValueError, match="belongs to the import family"):
            _seeded(reader=targets.Reader.OPDS_ATOM)

    def test_but_its_bare_spelling_is_refused_by_type_first(self):
        """**This arm is the placement**, and it is why the type test sits ahead
        of the two membership refusals rather than beside them.

        `"opds_atom"` is in `IMPORT_READERS`, so a refusal that reads the value
        reports it as an import reader and the row never learns its field is a
        string. A refusal that has read the value has already trusted it.
        """
        with pytest.raises(ValueError, match="is not a Reader"):
            _seeded(reader=targets.Reader.OPDS_ATOM.value)


class TestAnAddedCatalogueIsAKindOfItsOwn:
    """`targets.AddedCatalogue`: an admin typed key, never readable as a shipped one."""

    @pytest.mark.parametrize(
        "key",
        ["added_0123ABCD", "added_0123abc", "added_0123abcde", "added_0123abcd\n", "x_added_0123abcd", "dnb"],
    )
    def test_a_malformed_key_is_refused(self, key):
        with pytest.raises(ValueError, match="not an added catalogue key"):
            targets.AddedCatalogue(key)

    def test_a_key_reads_as_itself(self):
        key = targets.AddedCatalogue("added_0123abcd")
        assert (str(key), key.value) == ("added_0123abcd", "added_0123abcd")

    def test_no_shipped_key_could_be_read_as_an_added_one(self):
        shipped = [member.value for member in (*CatalogueSource, *RegisteredCatalogue)]
        assert [value for value in shipped if value.startswith("added_")] == []


class TestTheDoorIsReadOffTheIdentityType:
    """`Target.door`: typed for an `AddedCatalogue`, shipped for everything the build carries."""

    def test_an_added_catalogue_goes_through_the_typed_door(self):
        typed = dataclasses.replace(
            targets.SEEDED[CatalogueSource.K10PLUS],
            source=targets.AddedCatalogue("added_0123abcd"),
            answers_search=False,
        )
        assert typed.door is fetch.Door.TYPED

    def test_every_target_the_build_ships_goes_through_the_shipped_door(self):
        shipped = [*targets.SEEDED.values(), *(entry.target for entry in registry.ENTRIES.values())]
        assert {target.door for target in shipped} == {fetch.Door.SHIPPED}

    def test_a_fork_keeps_the_shipped_door(self):
        # A fork stores no address, so it keeps the door its seeded row has.
        fork = dataclasses.replace(targets.SEEDED[CatalogueSource.DNB], timeout_seconds=1.5)
        assert fork.door is fetch.Door.SHIPPED


class TestATypedRowCarriesNothingOnlyTheBuildMayVouchFor:
    """`Target._check_typed`: what a shipped row may carry and a typed one may not."""

    SHIPPED = dataclasses.replace(targets.SEEDED[CatalogueSource.K10PLUS], answers_search=False)

    @pytest.mark.parametrize(
        "change",
        [
            {"metered": True},
            {"needs_key": True},
            {"answers_search": True},
            {"answers_lookup": False},
            {"reads_author_identifiers": True},
            {"timeout_seconds": None},
        ],
        ids=lambda change: next(iter(change)),
    )
    def test_a_field_a_shipped_row_may_carry_is_refused_on_a_typed_one(self, change):
        dataclasses.replace(self.SHIPPED, **change)  # the control: a shipped row takes it
        with pytest.raises(ValueError, match="refused on a typed catalogue"):
            dataclasses.replace(self.SHIPPED, source=targets.AddedCatalogue("added_0123abcd"), **change)

    def test_a_typed_row_carrying_none_of_them_is_built(self):
        typed = dataclasses.replace(self.SHIPPED, source=targets.AddedCatalogue("added_0123abcd"))
        assert typed.door is fetch.Door.TYPED
