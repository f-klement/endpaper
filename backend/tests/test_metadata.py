"""Tests for backend/metadata.py.

Four things are worth pinning here and none of them is the happy path.

The **source order** is what makes a shelf catalogueable at all. The two
catalogues that measured fastest also measured most complete, so both are asked
together on every lookup and the broad, slow, metered ones only answer when
neither knows the book. A test that only checks "a lookup returns a book" would
pass with that reversed, and the reader would wait three seconds for a thinner
record.

The **merge** is where record quality comes from. Nothing is overwritten, only
filled in, so a page count from one catalogue and a subject heading from the
other end up on the same book.

The **identity checks** are what stop a wrong book being catalogued. Both
remaining SRU sources match an ISBN mentioned anywhere in a record, including
cross references to other editions, and both were observed returning a
different book because of it.

The **outcome** is what stops the reader being lied to. A throttled source and
a genuinely uncatalogued book both used to be "not found", which sends someone
to type in a record that was going to resolve by itself.

Every HTTP call is intercepted with respx, so nothing here reaches a real
catalogue.
"""

import ast
import asyncio
import dataclasses
import inspect
import itertools
import logging
import math
import random
import re
import sys
from base64 import b64encode
from dataclasses import dataclass, field
from pathlib import Path
from threading import Event
from typing import Any, Final, Literal
from unittest import mock
from xml.etree import ElementTree

import httpx
import pytest
import respx
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.strategies import SearchStrategy

import bibliographic
import covers
import credentials
import deadline
import decoders
import fetch
import google_books
import logs
import marc_fields
import metadata
import registry
import sources
import targets
import xml_parse
import z3950
from catalogue import AuthorityAssertion, Heading, Record, Subject, uncontrolled
from enums import (
    AuthorityScheme,
    Capability,
    CatalogueSource,
    ClassificationScheme,
    Disposition,
    HeadingKind,
    LogFormat,
    RegisteredCatalogue,
)
from isbn import registration_group
from marc_fields import Fields
from metadata import (
    Outcome,
    _loc_record,
    _loc_subjects,
    _parsed,
)
from schemas import MAX_CLASSIFICATIONS_PER_BOOK
from schemas.book import BookLookup
from tests.corpus import application_modules
from tests.helpers import (
    VirtualClock,
    silence_catalogues,
    silence_covers,
    silence_open_library,
    silence_other_lookup_catalogues,
    silence_sru_catalogues,
    sru_response,
    z3950_row,
)
from tests.strategies import (
    Answered,
    Node,
    answer_of,
    charsets,
    depths,
    encoded,
    marc_records,
    text_around,
    widths,
    witness,
    xml_characters,
    xml_of,
)
from tests.test_z3950 import FakeClient, FakeSession

TREE_GUARDS = {
    "TestTheCarrierTestIsTheOnlyWayIn": ("application_modules",),
}

#: The `backend/` directory, so a doc guard can reach the repository root.
BACKEND = Path(__file__).resolve().parent.parent

#: Every catalogue enabled, in the order a new install asks them.
#:
#: **These four wrappers exist so that `plan` can stay a required argument.**
#: `metadata.lookup` and its three siblings take it keyword only with no
#: default, so mypy refuses any production call site that forgets to apply the
#: library's provider list. That is the property worth having and it is worth
#: more than the convenience of a default, so the convenience lives here
#: instead, in the one file that does not care which sources are on.
#:
#: What this file tests is what the catalogues answer and how their records are
#: parsed and merged. What the plan itself does belongs to `test_sources.py`,
#: and which module may hold a source order belongs to `test_house_rules.py`.
#: A test here that wanted a narrower plan passes `plan=` and this gets out of
#: the way.
ALL_SOURCES = sources.DEFAULT_PLAN


def patch_lookup_adapters(monkeypatch: pytest.MonkeyPatch, table: dict[CatalogueSource, Any]) -> None:
    """Stand a `{source: adapter}` table in front of the one SRU door.

    The adapters were a dispatch table keyed on a source and are one function
    driven by a row. A test that wants to answer for one source therefore
    replaces the door and dispatches on `target.source`, which is the same
    question the old `monkeypatch.setattr(metadata, "_SOURCES", ...)` asked.

    **`KeyError` rather than a default**, deliberately: a test whose table misses
    a source the plan asks about should fail loudly rather than record a miss.
    """

    async def door(target: Any, isbn: str, api_key: str, *, credential: Any = None) -> metadata.Lookup:
        return await table[target.source](isbn, api_key)

    monkeypatch.setattr(metadata, "_lookup_one", door)


def _nlg_search(query: str, limit: int):
    """The NLG's title search, which is now the shared SRU door plus a row."""
    return metadata._search_one(targets.SEEDED[CatalogueSource.NLG], query, limit, "", credential=None)


def _nkp_query(value: str) -> str:
    """The NKP's PQF lookup query, built from its row's use attribute."""
    return targets.SEEDED[CatalogueSource.NKP].isbn_query(value)


def access(
    plan: sources.Plan = ALL_SOURCES,
    api_key: str = "",
    logins: metadata.Logins | None = None,
) -> metadata.Access:
    """One `metadata.Access`, with the roster defaulted the way `ALL_SOURCES` is.

    **`logins` has no module level default any more, so this helper supplies the
    empty mapping rather than omitting the argument.** The default was what let a
    hand assembled access type check and send nothing, which is the hole the
    router walk existed to report; `metadata.Access` now refuses the omission at
    the call site. An empty mapping here is a test saying "this library holds no
    credential", which is a claim rather than a silence.
    """
    return metadata.Access(plan=plan, api_key=api_key, logins=logins or {})


async def lookup(
    isbn: str,
    api_key: str = "",
    *,
    plan: sources.Plan = ALL_SOURCES,
    logins: metadata.Logins | None = None,
):
    return await metadata.lookup(isbn, access=access(plan, api_key, logins))


async def search(
    query: str,
    api_key: str = "",
    limit: int = 10,
    prefer_language: str | None = None,
    *,
    plan: sources.Plan = ALL_SOURCES,
    logins: metadata.Logins | None = None,
    harder: bool = False,
):
    return await metadata.search(
        query,
        limit,
        prefer_language,
        access=access(plan, api_key, logins),
        harder=harder,
    )


async def editions(*args: Any, plan: sources.Plan = ALL_SOURCES, **kwargs: Any):
    return await metadata.editions(*args, plan=plan, **kwargs)


async def candidates(
    query: str,
    api_key: str = "",
    isbn: str | None = None,
    limit: int = 10,
    prefer_language: str | None = None,
    *,
    plan: sources.Plan = ALL_SOURCES,
    logins: metadata.Logins | None = None,
):
    return await metadata.candidates(
        query,
        isbn,
        limit,
        prefer_language,
        access=access(plan, api_key, logins),
    )


async def lookup_volume(*args: Any, plan: sources.Plan = ALL_SOURCES, **kwargs: Any):
    return await metadata.lookup_volume(*args, plan=plan, **kwargs)


OPEN_LIBRARY = "https://openlibrary.org/"
GOOGLE_BOOKS = "https://www.googleapis.com/books/v1/volumes"
DNB = "https://services.dnb.de/sru/dnb"
K10PLUS = "https://sru.k10plus.de/opac-de-627"

GERMAN_ISBN = "9783960092353"
ENGLISH_ISBN = "9780743273565"
#: A real Greek registration group, 978-960. Named because
#: `sources.SERVES_GROUPS` makes a lookup's chain depend on the group, so a test
#: that wants the NLG asked has to hand it a book the NLG could hold.
GREEK_ISBN = "9789602118962"
#: A real Uruguayan registration group, 978-9974, for the reason above: the
#: BNU's remit is that group alone.
URUGUAYAN_ISBN = "9789974713390"
#: A real Polish registration group, 978-83, for the reason above: the BN_PL's
#: remit is that group alone. One of the ISBNs it answered on 2026-11-16.
POLISH_ISBN = "9788365621078"
#: A real Danish registration group, 978-87, for the reason above: the Royal
#: Danish Library's remit is that group alone. One of the ISBNs it answered on
#: 2026-11-16.
DANISH_ISBN = "9788702275551"
#: A real Italian registration group, 978-88, for the reason above. One of the
#: ISBNs the SBN answered on 2026-11-17.
ITALIAN_ISBN = "9788845906169"
#: A real Portuguese registration group, 978-972, for the reason above. One of
#: the ISBNs PORBASE answered on 2026-11-17.
PORTUGUESE_ISBN = "9789720042651"
#: A real Hungarian registration group, 978-963, for the reason above. One of
#: the ISBNs the OSZK answered on 2026-11-17.
HUNGARIAN_ISBN = "9789632765211"
#: A real Czech and Slovak registration group, 978-80, for the reason above. One
#: of the ISBNs the SNK answered on 2026-11-17, a Slovak novel.
SLOVAK_ISBN = "9788097393106"

#: One DNB MARC21 record, in the shape the live endpoint returns since the
#: switch away from Dublin Core. Copied from ISBN 9783446249974's real response
#: and re-labelled onto the book the rest of this file uses, so the subfields,
#: the repeated `$0`, the repeated `082 $a` and the non-sorting delimiters are
#: the catalogue's own and not a guess about them.
DNB_RECORD = """<?xml version="1.0" encoding="UTF-8"?>
<searchRetrieveResponse xmlns="http://www.loc.gov/zing/srw/">
 <records><record><recordData>
  <record xmlns="http://www.loc.gov/MARC21/slim" type="Bibliographic">
   <leader>00000nam a2200000uc 4500</leader>
   <datafield tag="020" ind1=" " ind2=" ">
    <subfield code="a">9783960092353</subfield>
   </datafield>
   <datafield tag="041" ind1=" " ind2=" ">
    <subfield code="a">ger</subfield>
   </datafield>
   <datafield tag="082" ind1="7" ind2="4">
    <subfield code="a">004</subfield>
    <subfield code="a">B</subfield>
    <subfield code="2">23sdnb</subfield>
   </datafield>
   <datafield tag="100" ind1="1" ind2=" ">
    <subfield code="0">(DE-588)1042243212</subfield>
    <subfield code="0">https://d-nb.info/gnd/1042243212</subfield>
    <subfield code="0">(DE-101)1042243212</subfield>
    <subfield code="a">Kane, Sean P.</subfield>
    <subfield code="e">Verfasser</subfield>
    <subfield code="4">aut</subfield>
   </datafield>
   <datafield tag="245" ind1="1" ind2="0">
    <subfield code="a">Praxiswissen Docker</subfield>
    <subfield code="b">Grundlagen und Best Practices</subfield>
    <subfield code="c">Sean P. Kane mit Karl Matthias</subfield>
   </datafield>
   <datafield tag="264" ind1=" " ind2="1">
    <subfield code="a">Heidelberg</subfield>
    <subfield code="b">O'Reilly</subfield>
    <subfield code="c">2024</subfield>
   </datafield>
   <datafield tag="300" ind1=" " ind2=" ">
    <subfield code="a">390 Seiten</subfield>
   </datafield>
   <datafield tag="650" ind1=" " ind2="7">
    <subfield code="0">(DE-588)4026894-9</subfield>
    <subfield code="0">https://d-nb.info/gnd/4026894-9</subfield>
    <subfield code="a">Informatik</subfield>
    <subfield code="2">gnd</subfield>
   </datafield>
   <datafield tag="689" ind1="0" ind2="0">
    <subfield code="0">(DE-588)4026894-9</subfield>
    <subfield code="D">s</subfield>
    <subfield code="a">Informatik</subfield>
   </datafield>
   <datafield tag="700" ind1="1" ind2=" ">
    <subfield code="a">Matthias, Karl</subfield>
    <subfield code="4">aut</subfield>
   </datafield>
   <datafield tag="700" ind1="1" ind2=" ">
    <subfield code="a">Demmig, Thomas</subfield>
    <subfield code="4">trl</subfield>
   </datafield>
  </record>
 </recordData></record></records>
</searchRetrieveResponse>
"""

DNB_EMPTY = """<?xml version="1.0" encoding="UTF-8"?>
<searchRetrieveResponse xmlns="http://www.loc.gov/zing/srw/">
 <numberOfRecords>0</numberOfRecords><records/>
</searchRetrieveResponse>
"""

OPEN_LIBRARY_RECORD = {
    "title": "The Great Gatsby",
    "publishers": ["Scribner"],
    "publish_date": "April 10, 1925",
    "subjects": ["Literary Fiction"],
}

GOOGLE_VOLUME = {
    "items": [
        {
            "id": "gbid-1",
            "volumeInfo": {
                "title": "Dune",
                "authors": ["Frank Herbert"],
                "publishedDate": "1965",
                "pageCount": 412,
                "language": "en",
                "industryIdentifiers": [{"type": "ISBN_13", "identifier": "9780441013593"}],
            },
        }
    ]
}


def _marc(*records: str) -> str:
    """An SRU envelope around zero or more MARCXML records."""
    body = "".join(f"<zs:record><zs:recordData>{record}</zs:recordData></zs:record>" for record in records)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<zs:searchRetrieveResponse xmlns:zs="http://www.loc.gov/zing/srw/">'
        f"<zs:records>{body}</zs:records></zs:searchRetrieveResponse>"
    )


def _marc_record(
    *,
    isbn: str = "9780743273565",
    isbn_qualifier: str = "",
    title: str = '<subfield code="a">The Great Gatsby</subfield>',
    extra: str = "",
) -> str:
    qualifier = f'<subfield code="q">{isbn_qualifier}</subfield>' if isbn_qualifier else ""
    return (
        '<record xmlns="http://www.loc.gov/MARC21/slim">'
        f'<datafield tag="020"><subfield code="a">{isbn}</subfield>{qualifier}</datafield>'
        f'<datafield tag="245">{title}</datafield>'
        '<datafield tag="100"><subfield code="a">Fitzgerald, F. Scott</subfield>'
        '<subfield code="4">aut</subfield></datafield>'
        '<datafield tag="264"><subfield code="b">Scribner</subfield>'
        '<subfield code="c">1925 (copyright)</subfield></datafield>'
        '<datafield tag="300"><subfield code="a">218 S.</subfield></datafield>'
        '<datafield tag="041"><subfield code="a">eng</subfield></datafield>'
        f"{extra}</record>"
    )


K10PLUS_RECORD = _marc(_marc_record())
K10PLUS_EMPTY = _marc()


def _oenb_envelope(*records: str) -> str:
    """An ÖNB SRU envelope around zero or more MARCXML records.

    Not `_marc`, and the difference is one the fixtures below would otherwise
    misrepresent: K10plus prefixes the SRU namespace `zs:` and ÖNB declares it
    as the default. Neither parser cares, because both iterate the MARC
    namespace and never name the envelope, but a fixture that says it was
    copied from a live response should look like one.
    """
    body = "".join(
        f"<record><recordSchema>marcxml</recordSchema><recordData>{record}</recordData></record>"
        for record in records
    )
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="no"?>'
        '<searchRetrieveResponse xmlns="http://www.loc.gov/zing/srw/">'
        "<version>1.2</version>"
        f"<numberOfRecords>{len(records)}</numberOfRecords>"
        f"<records>{body}</records></searchRetrieveResponse>"
    )


OENB = "https://obv-at-oenb.alma.exlibrisgroup.com/view/sru/43ACC_ONB"

#: The Spanish National Library. Alma's SRU on the OPAC hostname, which is the
#: whole of why this source exists: see `targets.SEEDED[CatalogueSource.BNE]`.
BNE = "https://catalogo.bne.es/view/sru/34BNE_INST"

#: The Polish National Library, the BNE's Alma profile at another tenant. See
#: `targets.SEEDED[CatalogueSource.BN_PL]`.
BN_PL = "https://bn-nl.alma.exlibrisgroup.com/view/sru/48OMNIS_NLOP"

#: LIBRIS, the Swedish union catalogue. See `targets.SEEDED[CatalogueSource.LIBRIS]`.
LIBRIS = "https://libris.kb.se/sru/libris"

#: The Royal Danish Library. See `targets.SEEDED[CatalogueSource.KB_DK]`.
KB_DK = "https://eu01.alma.exlibrisgroup.com/view/sru/45KBDK_KGL"

#: The BIBSYS network. See `targets.SEEDED[CatalogueSource.BIBSYS]`.
BIBSYS = "https://bibsys.alma.exlibrisgroup.com/view/sru/47BIBSYS_NETWORK"

#: Melinda, the Finnish union catalogue. See `targets.SEEDED[CatalogueSource.MELINDA]`.
MELINDA = "https://sru.api.melinda.kansalliskirjasto.fi/bib"

#: Every SRU lookup target's address, mapped to the name `lookup` reports it as.
#:
#: **Derived from the rows, because the two enumerations it replaces disagreed
#: with the roster the moment one grew.** `TestTheResponseSizeCap` listed the
#: hosts to silence in a tuple and the names to read back in a dict literal, and
#: a source absent from the first escapes as an unmocked request while a source
#: absent from the second is a `KeyError`. The constants above stay: a test that
#: wants one source to answer names it, and naming one is not the same as
#: claiming to know them all.
SRU_LOOKUP_HOSTS = {
    target.base_url: source.value
    for source, target in targets.SEEDED.items()
    if target.transport is targets.Transport.SRU and target.answers_lookup
}

#: The National Library of Greece. Plaintext HTTP on port 210, which is what
#: the catalogue offers: see `targets.SEEDED[CatalogueSource.NLG]`.
NLG = "http://catalogue.nlg.gr:210/biblios"

#: A real NLG record, trimmed to the fields this app reads.
#:
#: Captured live 2026-08-30 from `dc.title=ιστορία`, control number 434736.
#: **Its only 020 is qualified**, `$q (τ.1)`, which is the case the whole source
#: turns on: under the rule before `Fields._isbn_entries` this record answered
#: nothing.
#: Its `$0` values are `urn:nbn:gr:nlg:` rather than `(DE-588)`, which is why the
#: headings below are subjects and not GND rows.
NLG_RECORD = _marc(
    '<record xmlns="http://www.loc.gov/MARC21/slim">'
    "<leader>01665nam a2200385 a 4500</leader>"
    '<datafield tag="020" ind1=" " ind2=" ">'
    '<subfield code="a">9789602118962</subfield>'
    '<subfield code="q">(τ.1)</subfield></datafield>'
    '<datafield tag="041" ind1="1" ind2=" ">'
    '<subfield code="a">gre</subfield><subfield code="h">eng</subfield></datafield>'
    '<datafield tag="082" ind1="0" ind2="4">'
    '<subfield code="a">940</subfield><subfield code="2">21</subfield></datafield>'
    '<datafield tag="100" ind1="1" ind2=" ">'
    '<subfield code="a">Davies, Norman,</subfield>'
    '<subfield code="d">1939-</subfield>'
    '<subfield code="4">aut</subfield></datafield>'
    '<datafield tag="245" ind1="1" ind2="0">'
    '<subfield code="a">Ιστορία της Ευρώπης /</subfield>'
    '<subfield code="c">Norman Davies</subfield></datafield>'
    '<datafield tag="260" ind1=" " ind2=" ">'
    '<subfield code="a">Αθήνα :</subfield>'
    '<subfield code="b">Νεφέλη,</subfield>'
    '<subfield code="c">2009-</subfield></datafield>'
    '<datafield tag="300" ind1=" " ind2=" ">'
    '<subfield code="a">640 σ. ;</subfield>'
    '<subfield code="c">26εκ.</subfield></datafield>'
    '<datafield tag="651" ind1=" " ind2="7">'
    '<subfield code="a">Ευρώπη</subfield>'
    '<subfield code="0">urn:nbn:gr:nlg:01-A273635</subfield>'
    '<subfield code="2">nlgaf</subfield></datafield>'
    "</record>"
)

#: The same catalogue answering about a different book, which is what a wrong
#: index or a forged reply on a plaintext connection looks like from here.
NLG_WRONG_BOOK = _marc(
    '<record xmlns="http://www.loc.gov/MARC21/slim">'
    "<leader>01665nam a2200385 a 4500</leader>"
    '<datafield tag="020" ind1=" " ind2=" ">'
    '<subfield code="a">9789600426656</subfield></datafield>'
    '<datafield tag="245" ind1="1" ind2="0">'
    '<subfield code="a">Σημίνα, είσαι αστέρι</subfield></datafield>'
    '<datafield tag="300" ind1=" " ind2=" ">'
    '<subfield code="a">30 σ.</subfield></datafield>'
    "</record>"
)

NLG_EMPTY = _marc()


#: The Czech National Library. Plaintext HTTP on 9991, and the `/NKC` path is
#: part of the address: the host alone answers "database does not exist".
NKP = "http://aleph.nkp.cz:9991/NKC"


def _nkp_envelope(*records: str, empty_stubs: int = 0) -> str:
    """An NKP SRU envelope, including the empty stubs this target really sends.

    **`empty_stubs` is not a contrivance.** Measured 2026-08-31, this server
    renders exactly one populated record per response and pads the rest of the
    page with `zs:record` elements carrying a packing and a position and no
    `recordData` at all: 391 of 400 records over eight searches. A fixture
    without them would test a response shape this target does not produce.
    """
    stubs = "".join(
        f"<zs:record><zs:recordPacking>xml</zs:recordPacking>"
        f"<zs:recordPosition>{i + 1}</zs:recordPosition></zs:record>"
        for i in range(empty_stubs)
    )
    body = "".join(
        f"<zs:record><zs:recordPacking>xml</zs:recordPacking>"
        f"<zs:recordData><record-list>{record}</record-list></zs:recordData>"
        f"<zs:recordPosition>{empty_stubs + i + 1}</zs:recordPosition></zs:record>"
        for i, record in enumerate(records)
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<zs:searchRetrieveResponse xmlns:zs="http://www.loc.gov/zing/srw/">'
        "<zs:version>1.1</zs:version>"
        f"<zs:numberOfRecords>{len(records)}</zs:numberOfRecords>"
        f"<zs:records>{stubs}{body}</zs:records></zs:searchRetrieveResponse>"
    )


#: A real NKP record, trimmed to what this app reads.
#:
#: Captured live 2026-08-31. Its shape carries three of this source's four
#: surprises: the elements are **un-namespaced**, there is **no `creator`** and
#: the people are `contributor`, and the identifier is hyphenated as printed.
NKP_RECORD = (
    "<dc-record>"
    "<type>text</type>"
    "<language>cze</language>"
    "<identifier>978-80-257-1294-8</identifier>"
    "<contributor>Hrabal, Bohumil, 1914-1997</contributor>"
    "<contributor>Argo (firma)</contributor>"
    "<title>Ostře sledované vlaky /</title>"
    "<publisher>Argo,</publisher>"
    "<date>2018</date>"
    "<format>96 stran ;</format>"
    "<subject>česká próza</subject>"
    "</dc-record>"
)

NKP_EMPTY = _nkp_envelope()

#: The Biblioteca Nacional Argentina. Plaintext HTTP on 9991, a bare IP address
#: because the library publishes no hostname, and the `/BNA01` database path is
#: part of the address: see `targets.SEEDED[CatalogueSource.BNA]`.
BNA = "http://200.123.191.9:9991/BNA01"

#: The Biblioteca Nacional de Uruguay, the BNA's shape on port 9992: see
#: `targets.SEEDED[CatalogueSource.BNU]`.
BNU = "http://164.73.2.157:9992/BNU01"

#: A real BNA record, trimmed to what this app reads.
#:
#: Captured live 2026-09-07 on `@attr 1=7 "9789878539140"`. The envelope is
#: `_nkp_envelope`'s because the two targets answer the identical shape, which
#: is why this source needed no reader of its own. Two things in it are the
#: point:
#:
#: * the title carries a subtitle **and** a trailing ISBD slash with nothing
#:   after it, `main : sub /`, which is the form `bibliographic.split_title_statement` does not
#:   split. 3 of the 10 live records measured that day carry a subtitle and all
#:   3 end this way.
#: * the people are `contributor` and there is no `creator`, the NKP's habit at
#:   a second Aleph.
BNA_RECORD = (
    "<dc-record>"
    "<type>text</type>"
    "<language>spa</language>"
    "<identifier>978-987-85-3914-0</identifier>"
    "<contributor>Rubio Piñeiro, Gonzalo Javier</contributor>"
    "<title>El mundo gamer : del juego al reclutamiento /</title>"
    "<publisher>Dunken,</publisher>"
    "<date>2024.</date>"
    "<format>271 p. :</format>"
    "<subject>Videojuegos Historia</subject>"
    "<contributor>Rascov, Hugo Marcelo</contributor>"
    "</dc-record>"
)

#: What this target answers when the credential is missing, wrong or rotated.
#:
#: Captured live 2026-09-07 by asking unauthenticated. **HTTP 200 with a
#: diagnostic**, which is why `metadata._sru_refusal` exists: read as an empty
#: answer it says a library does not hold a book nobody asked about. The
#: `diag:details` element the live body carries is left out here, deliberately:
#: it quotes back the user name on the request, and a fixture is a published
#: file.
BNA_UNAUTHENTICATED = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<zs:searchRetrieveResponse xmlns:zs="http://www.loc.gov/zing/srw/">'
    "<zs:version>1.1</zs:version>"
    '<zs:diagnostics xmlns:diag="http://www.loc.gov/zing/srw/diagnostic/">'
    "<diag:diagnostic><diag:uri>info:srw/diagnostic/1/3</diag:uri>"
    "<diag:message>Authentication error</diag:message>"
    "</diag:diagnostic></zs:diagnostics></zs:searchRetrieveResponse>"
)

#: One live ÖNB record, ISBN 9783552058217, `Das angehaltene Leben`, Zsolnay.
#:
#: **Copied from the live response rather than written to suit the test**, so
#: every trap in it is the catalogue's own. Four are load bearing here.
#:
#: * `245 $a` is `<<Das>> angehaltene Leben`. ÖNB writes MARC's non-sorting
#:   delimiters as `<<` and `>>` where the DNB writes U+0098 and U+009C, and
#:   writes U+0098 nowhere: 21 of 150 live 245 `$a` values carry a bracketed
#:   run, measured 2026-08-27.
#: * `082` carries a real Dewey number, so the DDC path is exercised.
#: * `655` carries a `(DE-588)` heading and a second entry naming a different
#:   vocabulary with no `$0`, so the GND path is exercised on a record where
#:   only one of the two headings is identified.
#: * `700` is the translator, `$4 trl`. It is not an author relator, so it must
#:   not reach the author string. The live record is the reason to check: a
#:   translated Italian novel is exactly the shape a naive 700 reader spoils.
#:
#: `041` carries `$h ita`, the language translated from, beside `$a ger`.
OENB_RECORD = _oenb_envelope(
    '<record xmlns="http://www.loc.gov/MARC21/slim">'
    "<leader>01533nam a2200505 c 4500</leader>"
    '<datafield tag="020" ind1=" " ind2=" ">'
    '<subfield code="a">9783552058217</subfield>'
    '<subfield code="c">Festeinband : EUR 22,70</subfield></datafield>'
    '<datafield tag="041" ind1=" " ind2=" ">'
    '<subfield code="a">ger</subfield><subfield code="h">ita</subfield></datafield>'
    '<datafield tag="082" ind1="0" ind2="4">'
    '<subfield code="a">853.92</subfield><subfield code="2">22/ger</subfield></datafield>'
    '<datafield tag="084" ind1=" " ind2=" ">'
    '<subfield code="a">18.27</subfield><subfield code="2">bkl</subfield></datafield>'
    '<datafield tag="100" ind1="1" ind2=" ">'
    '<subfield code="a">Torchio, Maurizio</subfield>'
    '<subfield code="d">1970-</subfield>'
    '<subfield code="0">(DE-588)138150680</subfield>'
    '<subfield code="4">aut</subfield></datafield>'
    '<datafield tag="245" ind1="1" ind2="0">'
    '<subfield code="a">&lt;&lt;Das&gt;&gt; angehaltene Leben</subfield>'
    '<subfield code="b">Roman</subfield></datafield>'
    '<datafield tag="264" ind1=" " ind2="1">'
    '<subfield code="a">Wien</subfield>'
    '<subfield code="b">Paul Zsolnay Verlag</subfield>'
    '<subfield code="c">[2017]</subfield></datafield>'
    '<datafield tag="300" ind1=" " ind2=" ">'
    '<subfield code="a">237 Seiten</subfield>'
    '<subfield code="c">21 cm</subfield></datafield>'
    '<datafield tag="655" ind1=" " ind2="7">'
    '<subfield code="a">Fiktionale Darstellung</subfield>'
    '<subfield code="0">(DE-588)1071854844</subfield>'
    '<subfield code="2">gnd-content</subfield></datafield>'
    '<datafield tag="655" ind1=" " ind2="7">'
    '<subfield code="a">Roman</subfield>'
    '<subfield code="2">bellobv</subfield></datafield>'
    '<datafield tag="700" ind1="1" ind2=" ">'
    '<subfield code="a">Kopetzki, Annette</subfield>'
    '<subfield code="4">trl</subfield></datafield>'
    "</record>"
)

#: One live ÖNB record for an Austrian imprint that the DNB and K10plus both
#: miss, ISBN 9783700316206, Braumüller, Vienna 2007.
#:
#: **One of the three that the whole item turns on.** 50 ISBNs, five each from
#: ten Austrian presses, taken off live ÖNB records printed after 2005 and put
#: to all three catalogues on 2026-08-27: ÖNB held 50, the DNB 47, K10plus 39,
#: and 3 were held by ÖNB and by neither of the German pair. This is one of
#: those 3. That 6% is a floor rather than an estimate, because every ISBN in
#: the sample came off an ÖNB record that carried one, from ten well known
#: presses, which is the half of Austrian publishing the German catalogues are
#: likeliest to hold too.
OENB_AUSTRIAN_ONLY = _oenb_envelope(
    '<record xmlns="http://www.loc.gov/MARC21/slim">'
    "<leader>01201nam a2200349 cc4500</leader>"
    '<datafield tag="020" ind1=" " ind2=" ">'
    '<subfield code="a">9783700316206</subfield></datafield>'
    '<datafield tag="041" ind1=" " ind2=" ">'
    '<subfield code="a">ger</subfield></datafield>'
    '<datafield tag="245" ind1="1" ind2="0">'
    '<subfield code="a">?Kunst!</subfield></datafield>'
    '<datafield tag="264" ind1=" " ind2="1">'
    '<subfield code="a">Wien</subfield>'
    '<subfield code="b">Braumüller</subfield>'
    '<subfield code="c">2007</subfield></datafield>'
    '<datafield tag="300" ind1=" " ind2=" ">'
    '<subfield code="a">III, 272 S.</subfield></datafield>'
    "</record>"
)

#: One live ÖNB record that is a **journal article**, not a book: leader/07 is
#: `a`, a monographic component part, and the 773 names the volume it sits in.
#:
#: Copied whole from the first row of the live title search
#: `alma.title=klavierspielerin and alma.title=jelinek`, whose entire first page
#: of five records is articles like this one.
#:
#: **It has a title, an author and a year, and no 300 at all**, which is exactly
#: why the leader has to be read: `bibliographic.is_physical_book` tests the extent for an
#: online form and the title for a volume slot, and an absent extent passes
#: both. Measured over 8 live title searches, 155 of 280 records are this shape.
OENB_ARTICLE = (
    '<record xmlns="http://www.loc.gov/MARC21/slim">'
    "<leader>00733naa a2200229zc 4500</leader>"
    '<controlfield tag="001">990006303820603338</controlfield>'
    '<datafield tag="041" ind1=" " ind2=" ">'
    '<subfield code="a">eng</subfield></datafield>'
    '<datafield tag="100" ind1="1" ind2=" ">'
    '<subfield code="a">DeMeritt, Linda C.</subfield>'
    '<subfield code="4">aut</subfield></datafield>'
    '<datafield tag="245" ind1="1" ind2="0">'
    '<subfield code="a">&lt;&lt;A&gt;&gt; "healthier marriage"</subfield>'
    '<subfield code="b">Elfriede Jelinek\'s marxist feminism</subfield></datafield>'
    '<datafield tag="264" ind1=" " ind2="1">'
    '<subfield code="c">1994</subfield></datafield>'
    '<datafield tag="773" ind1="0" ind2="8">'
    '<subfield code="i">Enthalten in</subfield>'
    '<subfield code="t">Elfriede Jelinek</subfield></datafield>'
    "</record>"
)

#: A whole publication, leader/07 `m`, to sit beside the article above so a
#: search fixture can show which of the two survives.
#:
#: **The `100` carries its `(DE-588)` on purpose.** The live record does, 75.6%
#: of live ÖNB `100 $a` fields do, and without it the test asserting that a
#: search row carries no author identifier would pass whether the source is read
#: for them or not. A fixture that cannot fail is the shape a review caught in
#: this file once already.
OENB_MONOGRAPH = (
    '<record xmlns="http://www.loc.gov/MARC21/slim">'
    "<leader>01533nam a2200505 c 4500</leader>"
    '<datafield tag="020" ind1=" " ind2=" ">'
    '<subfield code="a">9783552058217</subfield></datafield>'
    '<datafield tag="245" ind1="1" ind2="0">'
    '<subfield code="a">&lt;&lt;Das&gt;&gt; angehaltene Leben</subfield></datafield>'
    '<datafield tag="100" ind1="1" ind2=" ">'
    '<subfield code="a">Torchio, Maurizio</subfield>'
    '<subfield code="0">(DE-588)138150680</subfield>'
    '<subfield code="4">aut</subfield></datafield>'
    '<datafield tag="264" ind1=" " ind2="1">'
    '<subfield code="c">2017</subfield></datafield>'
    '<datafield tag="300" ind1=" " ind2=" ">'
    '<subfield code="a">237 Seiten</subfield></datafield>'
    "</record>"
)

OENB_SEARCH = _oenb_envelope(OENB_ARTICLE, OENB_MONOGRAPH)

#: A whole publication by its leader, and an **online resource** by its extent.
#:
#: The leader test passes it, so this is the record that shows `bibliographic.is_physical_book`
#: is doing separate work from `marc_fields.is_component_part`. Deleting either
#: refusal
#: leaves the other in place and this row reaching the picker.
OENB_ONLINE = (
    '<record xmlns="http://www.loc.gov/MARC21/slim">'
    "<leader>01533nam a2200505 c 4500</leader>"
    '<datafield tag="245" ind1="1" ind2="0">'
    '<subfield code="a">Nur online</subfield></datafield>'
    '<datafield tag="264" ind1=" " ind2="1">'
    '<subfield code="c">2019</subfield></datafield>'
    '<datafield tag="300" ind1=" " ind2=" ">'
    '<subfield code="a">1 Online-Ressource (240 Seiten)</subfield></datafield>'
    "</record>"
)

OENB_SEARCH_WITH_ONLINE = _oenb_envelope(OENB_ONLINE, OENB_MONOGRAPH)


OENB_EMPTY = _oenb_envelope()

#: What the endpoint answers a query it will not run: **HTTP 200**, a well
#: formed envelope, a `diag:diagnostic`, and no records at all.
#:
#: Copied from the live answer to `alma.title=wien geschichte`, which is refused
#: because a bare multi-word term is not valid CQL there. Kept as a fixture
#: rather than as a code path, because the right handling is to have none: the
#: body parses, no record is found, and the source reports no results.
OENB_DIAGNOSTIC = """<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<searchRetrieveResponse xmlns="http://www.loc.gov/zing/srw/"
  xmlns:diag="http://www.loc.gov/zing/srw/diagnostic/">
  <version>1.2</version>
  <diagnostics>
    <diag:diagnostic>
      <diag:uri>200812</diag:uri>
      <diag:message>Invalid query</diag:message>
    </diag:diagnostic>
  </diagnostics>
</searchRetrieveResponse>
"""

#: What a **mistyped index name** answers, and the reason this source needs
#: `Fields.claims_isbn` more than any other here.
#:
#: Measured live 2026-08-27: `alma.isbn=9783825354077` returns 1 record and both
#: `alma.isbn13=9783825354077` and `zzz.qqq=9783825354077` return **7,793,152**,
#: the whole catalogue, HTTP 200, no diagnostic. So the failure mode of a wrong
#: index is not an empty result, it is arbitrary records that parse perfectly.
#: This stands in for that: a well formed record for a completely different book.
OENB_WRONG_BOOK = _oenb_envelope(
    '<record xmlns="http://www.loc.gov/MARC21/slim">'
    "<leader>00731nam a2200277 c 4500</leader>"
    '<datafield tag="020" ind1=" " ind2=" ">'
    '<subfield code="a">9783701716678</subfield></datafield>'
    '<datafield tag="245" ind1="1" ind2="0">'
    '<subfield code="a">Ein ganz anderes Buch</subfield></datafield>'
    '<datafield tag="264" ind1=" " ind2="1">'
    '<subfield code="c">1860</subfield></datafield>'
    "</record>"
)


def _marc_element(datafields: str) -> ElementTree.Element:
    """One MARC record element, built from the datafields a test cares about."""
    return ElementTree.fromstring(f'<record xmlns="http://www.loc.gov/MARC21/slim">{datafields}</record>')


def _xml(body: str) -> httpx.Response:
    return httpx.Response(200, text=body, headers={"content-type": "text/xml"})


@pytest.fixture(autouse=True)
def _clear_cache():
    """The cache is process-global, so one test's answer would serve the next."""
    metadata.clear_cache()
    yield
    metadata.clear_cache()


class TestTheSilencerNamesTheSourcesATestAnswers:
    """The exception list is checked against the rows, so a stale one is loud.

    **The failure it stops is silent.** A test names the base URLs it answers
    itself; a name that has drifted from the row is a source the helper then
    silences before the test registers its own route, and respx resolves in
    registration order, so the test passes on an empty answer from the catalogue
    it exists to watch. That is the shape the four per source silencers made
    impossible only by never being derived at all.
    """

    def test_a_url_that_is_not_a_lookup_row_is_refused(self):
        with (
            respx.mock(assert_all_called=False) as mock,
            pytest.raises(AssertionError, match="not the base URL of an SRU lookup target"),
        ):
            silence_other_lookup_catalogues(mock, "https://catalogue.bnf.fr")

    def test_every_lookup_row_but_the_named_ones_is_answered(self):
        """The other half: it silences what it was not told to leave alone.

        Answered rather than counted: a request per row is what says a route
        resolves, and reading the loop cannot see that respx resolves in
        registration order.
        """
        rows = [
            target.base_url
            for target in targets.SEEDED.values()
            if target.transport is targets.Transport.SRU and target.answers_lookup
        ]
        with respx.mock(assert_all_called=False) as mock:
            silence_other_lookup_catalogues(mock, DNB)
            with httpx.Client() as client:
                for base in rows:
                    if base == DNB:
                        with pytest.raises(respx.models.AllMockedAssertionError):
                            client.get(base)
                        continue
                    assert client.get(base).status_code == 200


class TestSourceOrder:
    @pytest.mark.asyncio
    async def test_a_german_isbn_asks_the_dnb_first(self):
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            silence_covers(mock)
            dnb = mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_RECORD))
            open_library = mock.get(url__startswith=OPEN_LIBRARY).mock(return_value=httpx.Response(404))
            result = await lookup(GERMAN_ISBN)

        assert result.source == "dnb"
        assert dnb.called
        # Reaching Open Library at all would mean the order is wrong, since the
        # fast pair already answered.
        assert not open_library.called

    @pytest.mark.asyncio
    async def test_a_non_german_isbn_also_starts_with_the_fast_pair(self):
        """Open Library used to be first here, and it is the wrong first.

        Measured over ten ISBNs it answered most often and answered worst: 2.7
        of 5 fields against K10plus's 3.5, at 1.64s against 0.36s. Leading with
        it cost a second of latency to get a thinner record.
        """
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_RECORD))
            open_library = mock.get(url__startswith=OPEN_LIBRARY).mock(
                return_value=httpx.Response(200, json=OPEN_LIBRARY_RECORD)
            )
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_EMPTY))
            result = await lookup(ENGLISH_ISBN)

        assert result.source == "k10plus"
        assert not open_library.called

    @pytest.mark.asyncio
    async def test_open_library_answers_when_the_fast_pair_misses(self):
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            silence_other_lookup_catalogues(mock, K10PLUS, DNB)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            silence_covers(mock)
            mock.get(url__startswith=OPEN_LIBRARY).mock(
                return_value=httpx.Response(200, json=OPEN_LIBRARY_RECORD)
            )
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_EMPTY))
            result = await lookup(ENGLISH_ISBN)

        assert result.source == "open_library"

    @pytest.mark.asyncio
    async def test_the_fast_pair_is_asked_together_not_in_turn(self):
        """Both are asked even when the first would have answered.

        That is the trade this makes: one extra free request per scan, for a
        merged record and a wall clock equal to the slower of the two rather
        than the sum of the chain.
        """
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            k10plus = mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            dnb = mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_RECORD))
            mock.get(url__startswith=OPEN_LIBRARY).mock(return_value=httpx.Response(404))
            await lookup(GERMAN_ISBN)

        assert dnb.called
        assert k10plus.called

    @pytest.mark.asyncio
    async def test_google_is_tried_after_open_library_misses(self):
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            silence_other_lookup_catalogues(mock, K10PLUS, DNB)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            silence_covers(mock)
            mock.get(url__startswith=OPEN_LIBRARY).mock(return_value=httpx.Response(404))
            mock.get(url__startswith=GOOGLE_BOOKS).mock(return_value=httpx.Response(200, json=GOOGLE_VOLUME))
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_EMPTY))
            result = await lookup(ENGLISH_ISBN)

        assert result.source == "google_books"
        assert result.record is not None
        assert result.record.title == "Dune"

    @pytest.mark.asyncio
    async def test_the_google_fallback_keeps_the_page_count_and_the_language(self):
        """Both were dropped on the way out of this source until 2026-08-27.

        `google_books._volume_to_fields` has read `pageCount` and `language`
        all along; the dictionary this adapter built out of them named neither,
        so a Google fallback answered without two of the seven fields
        `Record.completeness` scores, and a refresh of a Google-only book left
        its page count empty. The same omission was found and fixed for Open
        Library on 2026-08-24. `google_books_id` was dropped the same way and is
        the one field only this source has.
        """
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            silence_other_lookup_catalogues(mock, K10PLUS, DNB)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_EMPTY))
            mock.get(url__startswith=OPEN_LIBRARY).mock(return_value=httpx.Response(404))
            mock.get(url__startswith=GOOGLE_BOOKS).mock(return_value=httpx.Response(200, json=GOOGLE_VOLUME))
            result = await lookup(ENGLISH_ISBN)

        assert result.record is not None
        assert result.record.page_count == 412
        assert result.record.language == "en"
        assert result.record.google_books_id == "gbid-1"

    @pytest.mark.asyncio
    async def test_the_google_request_carries_the_api_key(self):
        """The bug this module replaced: a second hand-rolled request without it.

        Every fallback lookup went to the unauthenticated endpoint, which is
        throttled per source address, so a library behind one address got a
        429 and a "book not found" for every scan.
        """
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            silence_other_lookup_catalogues(mock, K10PLUS, DNB)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            silence_covers(mock)
            mock.get(url__startswith=OPEN_LIBRARY).mock(return_value=httpx.Response(404))
            google = mock.get(url__startswith=GOOGLE_BOOKS).mock(
                return_value=httpx.Response(200, json=GOOGLE_VOLUME)
            )
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_EMPTY))
            await lookup(ENGLISH_ISBN, "secret-key")

        assert google.calls.last.request.url.params["key"] == "secret-key"


class TestOutcome:
    @pytest.mark.asyncio
    async def test_a_throttled_source_is_reported_as_rate_limited(self):
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            silence_other_lookup_catalogues(mock, K10PLUS, DNB)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            silence_covers(mock)
            mock.get(url__startswith=OPEN_LIBRARY).mock(return_value=httpx.Response(404))
            mock.get(url__startswith=GOOGLE_BOOKS).mock(return_value=httpx.Response(429))
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_EMPTY))
            result = await lookup(ENGLISH_ISBN)

        assert result.outcome is Outcome.RATE_LIMITED

    @pytest.mark.asyncio
    async def test_being_throttled_outranks_a_genuine_miss(self):
        """One source having no record does not make the answer "no such book".

        With two sources reporting nothing and one throttled, the useful advice
        is to try again, not to start typing.
        """
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            silence_other_lookup_catalogues(mock, K10PLUS, DNB)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            silence_covers(mock)
            mock.get(url__startswith=OPEN_LIBRARY).mock(return_value=httpx.Response(429))
            mock.get(url__startswith=GOOGLE_BOOKS).mock(return_value=httpx.Response(200, json={"items": []}))
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_EMPTY))
            result = await lookup(ENGLISH_ISBN)

        assert result.outcome is Outcome.RATE_LIMITED

    @pytest.mark.asyncio
    async def test_every_source_answering_nothing_is_not_found(self):
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            silence_other_lookup_catalogues(mock, K10PLUS, DNB)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            silence_covers(mock)
            mock.get(url__startswith=OPEN_LIBRARY).mock(return_value=httpx.Response(404))
            mock.get(url__startswith=GOOGLE_BOOKS).mock(return_value=httpx.Response(200, json={"items": []}))
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_EMPTY))
            result = await lookup(ENGLISH_ISBN)

        assert result.outcome is Outcome.NOT_FOUND

    @pytest.mark.asyncio
    async def test_a_network_failure_is_unavailable_not_missing(self):
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            silence_other_lookup_catalogues(mock, K10PLUS, DNB)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            silence_covers(mock)
            mock.get(url__startswith=OPEN_LIBRARY).mock(side_effect=httpx.ConnectError("no route"))
            mock.get(url__startswith=GOOGLE_BOOKS).mock(side_effect=httpx.ConnectError("no route"))
            mock.get(url__startswith=DNB).mock(side_effect=httpx.ConnectError("no route"))
            result = await lookup(ENGLISH_ISBN)

        assert result.outcome is Outcome.UNAVAILABLE

    @pytest.mark.asyncio
    async def test_a_catalogue_that_cannot_be_reached_logs_the_failure_as_an_event(self, caplog):
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            silence_other_lookup_catalogues(mock, K10PLUS, DNB)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            mock.get(url__startswith=OPEN_LIBRARY).mock(return_value=httpx.Response(404))
            mock.get(url__startswith=GOOGLE_BOOKS).mock(return_value=httpx.Response(200, json={"items": []}))
            mock.get(url__startswith=DNB).mock(side_effect=httpx.ConnectError("no route"))
            await lookup(ENGLISH_ISBN)

        failed = [
            record.fields
            for record in caplog.records
            if getattr(record, "event", None) == "catalogue.lookup_failed"
        ]
        assert failed == [{"source": "dnb", "isbn": ENGLISH_ISBN, "protocol": "sru", "replied": False}]

    @pytest.mark.asyncio
    async def test_a_string_that_is_not_an_isbn_costs_no_request(self):
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            silence_covers(mock)
            any_call = mock.get(url__regex=r".*").mock(return_value=httpx.Response(200, json={}))
            result = await lookup("not-an-isbn")

        assert result.outcome is Outcome.NOT_FOUND
        assert not any_call.called


class TestCache:
    @pytest.mark.asyncio
    async def test_a_repeat_lookup_reuses_the_record(self):
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            silence_covers(mock)
            route = mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_RECORD))
            await lookup(GERMAN_ISBN)
            await lookup(GERMAN_ISBN)

        assert route.call_count == 1

    @pytest.mark.asyncio
    async def test_the_hyphenated_form_hits_the_same_entry(self):
        """Canonicalising before the cache is what makes one book one entry."""
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            silence_covers(mock)
            route = mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_RECORD))
            await lookup(GERMAN_ISBN)
            await lookup("978-3-96009-235-3")

        assert route.call_count == 1

    @pytest.mark.asyncio
    async def test_clearing_the_cache_lets_a_source_answer_again(self):
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            silence_covers(mock)
            route = mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_RECORD))
            await lookup(GERMAN_ISBN)
            metadata.clear_cache()
            await lookup(GERMAN_ISBN)

        assert route.call_count == 2

    @pytest.mark.asyncio
    async def test_a_lookup_asking_a_different_chain_is_not_served_the_cached_record(self):
        """A narrowed lookup is its own question, so its own entry.

        Keyed on the ISBN alone, the second lookup below answered from the first one's
        record and asked the DNB nothing.
        """
        dnb_only = sources.in_force(ALL_SOURCES, frozenset({CatalogueSource.DNB}))
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            route = mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_RECORD))
            await lookup(GERMAN_ISBN)
            await lookup(GERMAN_ISBN, plan=dnb_only)

        assert route.call_count == 2

    async def test_a_cached_answer_is_the_first_answer_marked_as_asking_nobody(self):
        """Every field but `cached` carries over, so a field `as_cached` forgets goes red here."""
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_RECORD))
            first = await lookup(GERMAN_ISBN)
            again = await lookup(GERMAN_ISBN)

        def carried(answer: metadata.Lookup) -> dict[str, object]:
            return {f.name: getattr(answer, f.name) for f in dataclasses.fields(answer) if f.name != "cached"}

        assert (first.cached, again.cached) == (False, True)
        assert carried(again) == carried(first)

    def test_an_answer_past_its_lifetime_is_forgotten(self):
        key = (GERMAN_ISBN, ALL_SOURCES.lookup_chain)
        metadata._cache[key] = (-1.0, metadata.Lookup(Outcome.NOT_FOUND, source="dnb"))

        assert metadata._cached(key) is None
        assert key not in metadata._cache

    def test_a_full_cache_forgets_its_oldest_quarter_to_make_room(self):
        answer = metadata.Lookup(Outcome.NOT_FOUND, source="dnb")
        chain = ALL_SOURCES.lookup_chain
        for n in range(metadata._MAX_ENTRIES):
            metadata._cache[(f"older {n}", chain)] = (math.inf, answer)

        metadata._remember((GERMAN_ISBN, chain), answer)

        quarter = metadata._MAX_ENTRIES // 4
        assert ("older 0", chain) not in metadata._cache
        assert (f"older {quarter - 1}", chain) not in metadata._cache
        assert (f"older {quarter}", chain) in metadata._cache
        assert (GERMAN_ISBN, chain) in metadata._cache


class TestDnbRecord:
    """The DNB record, read as MARC21 since 2026-08-24.

    Dublin Core packed a whole catalogue statement into each field and carried
    no identifier at all. What is pinned here is that the fields that worked
    under it still work, and that the identifiers it never had now arrive.
    """

    @pytest.mark.asyncio
    async def test_maps_the_record_onto_book_fields(self):
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            silence_covers(mock)
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_RECORD))
            result = await lookup(GERMAN_ISBN)

        assert result.record is not None
        assert result.record.title == "Praxiswissen Docker"
        assert result.record.subtitle == "Grundlagen und Best Practices"
        assert result.record.publisher == "O'Reilly"
        assert result.record.year == 2024
        assert result.record.language == "de"
        assert result.record.page_count == 390

    @pytest.mark.asyncio
    async def test_keeps_the_authors_and_drops_the_translator(self):
        """A translator credited as the author is worse than no author at all."""
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            silence_covers(mock)
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_RECORD))
            result = await lookup(GERMAN_ISBN)

        assert result.record is not None
        assert result.record.author == "Sean P. Kane, Karl Matthias"

    @pytest.mark.asyncio
    async def test_the_subject_heading_is_the_caption_without_its_number(self):
        """A heading reaches `subjects` as words, so a tag name can match it."""
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            silence_covers(mock)
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_RECORD))
            result = await lookup(GERMAN_ISBN)

        assert result.record is not None
        assert result.record.subject_labels == ["Informatik"]

    @pytest.mark.asyncio
    async def test_the_same_heading_in_650_and_689_is_one_subject(self):
        """A record restates its 650 headings in the 689 chain."""
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            silence_covers(mock)
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_RECORD))
            result = await lookup(GERMAN_ISBN)

        assert result.record is not None
        assert len(result.record.headings) == 2

    @pytest.mark.asyncio
    async def test_the_subject_heading_arrives_with_its_gnd_number(self):
        """The identifier is the whole reason this source reads MARC."""
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            silence_covers(mock)
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_RECORD))
            result = await lookup(GERMAN_ISBN)

        assert result.record is not None
        assert Heading(ClassificationScheme.GND, "4026894-9", "Informatik") in result.record.headings

    @pytest.mark.asyncio
    async def test_the_dewey_number_comes_before_the_subject_headings(self):
        """`_headings` keeps the first eight, and the Dewey number is the one
        a tag suggestion is projected from."""
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            silence_covers(mock)
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_RECORD))
            result = await lookup(GERMAN_ISBN)

        assert result.record is not None
        assert result.record.headings[0] == Heading(ClassificationScheme.DDC, "004")

    @pytest.mark.asyncio
    async def test_the_sachgruppe_letter_does_not_hide_the_dewey_number(self):
        """082 carries `$a=004` and `$a=B` in one field, in that order.

        Reading a single `$a` per field would take whichever came second.
        """
        record = DNB_RECORD.replace(
            '<subfield code="a">004</subfield>\n    <subfield code="a">B</subfield>',
            '<subfield code="a">B</subfield>\n    <subfield code="a">004</subfield>',
        )
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            silence_covers(mock)
            mock.get(url__startswith=DNB).mock(return_value=_xml(record))
            result = await lookup(GERMAN_ISBN)

        assert result.record is not None
        assert [
            entry.number for entry in result.record.headings if entry.scheme is ClassificationScheme.DDC
        ] == ["004"]

    @pytest.mark.asyncio
    async def test_a_free_text_heading_starting_with_three_digits_is_not_dewey(self):
        """ "100 Jahre Bauhaus" is a subject heading, and `ddc.parse_heading`
        would read it as Dewey 100 with the caption "Jahre Bauhaus".

        The floor in `ddc` cannot tell the two apart, so the separation is
        structural: 082 is the only field handed to `ddc`, and a subject field
        never is. Remove that and this book is filed under Philosophy.
        """
        record = DNB_RECORD.replace(
            '<subfield code="a">Informatik</subfield>',
            '<subfield code="a">100 Jahre Bauhaus</subfield>',
        )
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            silence_covers(mock)
            mock.get(url__startswith=DNB).mock(return_value=_xml(record))
            result = await lookup(GERMAN_ISBN)

        assert result.record is not None
        assert [
            entry.number for entry in result.record.headings if entry.scheme is ClassificationScheme.DDC
        ] == ["004"]
        assert Heading(ClassificationScheme.GND, "4026894-9", "100 Jahre Bauhaus") in result.record.headings

    @staticmethod
    def _two_records(first: str, second: str) -> str:
        """One DNB answer holding two records, which `maximumRecords=5` allows.

        No fixture held more than one before, so the ranking in the DNB lookup was
        exercised by nothing.
        """
        head, _, tail = DNB_RECORD.partition("<records>")
        body = tail.replace("</records>\n</searchRetrieveResponse>\n", "")
        return (
            head
            + "<records>"
            + body.replace('<subfield code="a">390 Seiten</subfield>', first)
            + body.replace('<subfield code="a">390 Seiten</subfield>', second)
            + "</records>\n</searchRetrieveResponse>\n"
        )

    @pytest.mark.asyncio
    async def test_a_printed_edition_outranks_the_online_one(self):
        """`num=` matches the ebook record through its "also published as" note,
        and the DNB answers with it first. The extra four records are what let
        the printed edition win."""
        answer = self._two_records(
            '<subfield code="a">Online-Ressource</subfield>',
            '<subfield code="a">390 Seiten</subfield>',
        )
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            silence_covers(mock)
            mock.get(url__startswith=DNB).mock(return_value=_xml(answer))
            result = await lookup(GERMAN_ISBN)

        assert result.record is not None
        assert result.record.page_count == 390

    @pytest.mark.asyncio
    async def test_an_online_record_is_taken_rather_than_reporting_a_miss(self):
        """Dublin Core carried no `dc:format` on an online record, so every one
        of them was accepted. Refusing now would turn 21 of 74 live lookups into
        misses for records that name the scanned ISBN in their own 020."""
        answer = DNB_RECORD.replace(
            '<subfield code="a">390 Seiten</subfield>',
            '<subfield code="a">Online-Ressource</subfield>',
        )
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            silence_covers(mock)
            mock.get(url__startswith=DNB).mock(return_value=_xml(answer))
            result = await lookup(GERMAN_ISBN)

        assert result.outcome is Outcome.FOUND
        assert result.record is not None
        assert result.record.title == "Praxiswissen Docker"

    @pytest.mark.asyncio
    async def test_a_disc_is_refused_rather_than_ranked_down(self):
        """A DVD is a different object, not this book in another form, and the
        Dublin Core parser refused it whenever `dc:format` was present."""
        answer = DNB_RECORD.replace(
            '<subfield code="a">390 Seiten</subfield>',
            '<subfield code="a">1 DVD-Video</subfield>',
        )
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            silence_other_lookup_catalogues(mock, K10PLUS, DNB)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            silence_covers(mock)
            mock.get(url__startswith=DNB).mock(return_value=_xml(answer))
            mock.get(url__startswith=OPEN_LIBRARY).mock(return_value=httpx.Response(404))
            mock.get(url__startswith=GOOGLE_BOOKS).mock(return_value=httpx.Response(200, json={"items": []}))
            result = await lookup(GERMAN_ISBN)

        assert result.outcome is Outcome.NOT_FOUND

    @pytest.mark.asyncio
    async def test_the_author_identifier_reaches_the_record(self):
        """`100 $0` is carried now, where it used to be thrown away.

        This replaces `test_the_author_identifier_is_read_by_nothing`, which
        pinned the opposite and pinned it for a stated reason: there was nowhere
        correct to put a person. `author_identifiers` is that place, and it is a
        store keyed on a spelling rather than the person table §30g says to
        decide on first.
        """
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            silence_covers(mock)
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_RECORD))
            result = await lookup(GERMAN_ISBN)

        assert result.record is not None
        assert result.record.author_identifiers == (
            AuthorityAssertion("Sean P. Kane", AuthorityScheme.GND, "1042243212"),
        )

    @pytest.mark.asyncio
    async def test_the_author_identifier_is_not_in_the_draft_a_client_posts_back(self):
        """`BookLookup` is a draft a client sends straight back, so a value in
        it is a value a member could retype. The assertion reaches the store
        from the `Record` the server fetched instead, which is what makes
        `CATALOGUE` provenance mean anything."""
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            silence_covers(mock)
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_RECORD))
            result = await lookup(GERMAN_ISBN)

        assert result.record is not None
        assert "1042243212" not in str(result.record.as_lookup())
        assert "1042243212" not in str(result.record.as_match())

    @pytest.mark.asyncio
    async def test_an_empty_result_set_is_a_miss_not_an_outage(self):
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            silence_other_lookup_catalogues(mock, K10PLUS, DNB)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            silence_covers(mock)
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_EMPTY))
            mock.get(url__startswith=OPEN_LIBRARY).mock(return_value=httpx.Response(404))
            mock.get(url__startswith=GOOGLE_BOOKS).mock(return_value=httpx.Response(200, json={"items": []}))
            result = await lookup(GERMAN_ISBN)

        assert result.outcome is Outcome.NOT_FOUND


class TestSearchMatches:
    """`Record.match_headings` is what bounds a row before the picker sees it."""

    def test_a_match_carries_no_more_headings_than_the_schema_accepts(self):
        """`BookMatch` refuses a ninth entry and `main.py` catches no
        `ValidationError`, so an unbounded match is a 500 waiting for the next
        endpoint that builds one without a guard. That is not hypothetical: it
        is what `GET /{id}/enrich/candidates` did while the search endpoint was
        being fixed.

        The routers bound it again, which is deliberate rather than an
        oversight: this is the bound that travels with the record, and theirs is
        the one that also drops an entry the column cannot hold.
        """
        record = Record(
            source="dnb",
            title="Ein Buch",
            headings=tuple(Heading(ClassificationScheme.GND, f"{index}", "x") for index in range(12)),
        )

        assert len(record.match_headings()) == MAX_CLASSIFICATIONS_PER_BOOK


class TestCatalogueXml:
    """Every catalogue response goes through one reader."""

    #: A well formed document that declares an entity. It parses cleanly when
    #: nothing refuses it, which is what makes it a witness for the refusal.
    HOSTILE = (
        '<?xml version="1.0"?>'
        '<!DOCTYPE searchRetrieveResponse [<!ENTITY a "aaaaaaaaaa">]>'
        '<searchRetrieveResponse xmlns="http://www.loc.gov/zing/srw/">'
        "<records/></searchRetrieveResponse>"
    )

    def test_the_reader_refuses_a_doctype_before_parsing(self):
        """The refusal itself, which the arm below cannot see: its body holds
        no record, so a lookup that parsed it would find nothing either way,
        and deleting the refusal left that arm green, measured. Matched on the
        refusal's own message, since a parser error would also be a
        `ParseError`."""
        with pytest.raises(ElementTree.ParseError, match="carrying a doctype"):
            _parsed(self.HOSTILE)

    @pytest.mark.asyncio
    async def test_a_response_carrying_a_doctype_is_refused(self):
        """`xml.etree` expands internal entities, so a doctype is a body whose
        size says nothing about what it costs to parse: ten characters nested
        three deep expand to 1,000. It degrades to "unavailable", not a 500."""
        hostile = self.HOSTILE
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            silence_other_lookup_catalogues(mock, K10PLUS, DNB)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            silence_covers(mock)
            mock.get(url__startswith=DNB).mock(return_value=_xml(hostile))
            mock.get(url__startswith=OPEN_LIBRARY).mock(return_value=httpx.Response(404))
            mock.get(url__startswith=GOOGLE_BOOKS).mock(return_value=httpx.Response(200, json={"items": []}))
            result = await lookup(GERMAN_ISBN)

        assert result.outcome is not Outcome.FOUND

    def test_an_ordinary_response_still_parses(self):
        """225 live DNB and K10plus responses carry no doctype, so the refusal
        above costs nothing."""
        assert _parsed(DNB_RECORD).tag.endswith("searchRetrieveResponse")


class TestTheResponseSizeCap:
    """The other half of the doctype refusal, from the wire side.

    The doctype guard bounds what a body costs to parse. This bounds the body.
    Neither substitutes for the other, and until 2026-08-26 only the first
    existed: a catalogue answering with an endless stream filled a pod limited
    to 512Mi, where a 1.8 GB peak has already caused an OOMKill once.

    What these check is not that the cap works, which `tests/test_fetch.py`
    does. It is that going over lands in the handler a timeout already lands
    in, at the call sites, rather than escaping as a 500.
    """

    #: Small, because the cap is patched down rather than the body built up.
    #: `fetch.get` resolves `MAX_RESPONSE_BYTES` at call time for exactly this
    #: reason; while it was a default argument these tests each carried a 1.1 MB
    #: module level string to reach it.
    ENORMOUS = "<x>" + "y" * 4096 + "</x>"

    @pytest.fixture(autouse=True)
    def _tiny_cap(self, monkeypatch):
        monkeypatch.setattr(fetch, "MAX_RESPONSE_BYTES", 1024)

    # ── One boundary fixture per XML SRU caller ──────────────────────────────
    #
    # **Every body below would parse to a real record if the cap let it
    # through**, and that clause is the whole point of this block. The test
    # this replaces looked like the K10plus fixture and asserted `rows == []`
    # against a body of `<x>yyy</x>`, which yields no records whether the cap
    # holds or not: it passed with the cap defeated. Measured by raising each
    # caller's own `limit` to 200,000,000 and running the file, only the DNB
    # and ÖNB lookups noticed; six callers had no fixture that could fail.
    #
    # Each body is a valid record for that caller's own schema, padded past the
    # patched cap with a comment. If the cap stops working, the record arrives,
    # the assertion sees a row, and the test fails.

    #: Padding that survives the parser, so the body is over the cap without
    #: being malformed. A comment rather than junk text: `_parsed` would still
    #: parse trailing character data, but a comment cannot be mistaken for a
    #: record by anything downstream.
    @staticmethod
    def _padded(body: str, closing: str) -> str:
        filler = f"<!--{'p' * 4096}-->"
        return body.replace(closing, filler + closing)

    def _marc_over_cap(self) -> str:
        return self._padded(_marc(_marc_record()), "</zs:records>")

    def _oenb_over_cap(self) -> str:
        return self._padded(_oenb_envelope(OENB_MONOGRAPH), "</records>")

    def _nkp_over_cap(self) -> str:
        """The Czech envelope, which is neither `_marc` nor the BnF's."""
        return self._padded(
            _nkp_envelope(
                "<dc-record><type>text</type>"
                "<identifier>9780743273565</identifier>"
                "<title>The Great Gatsby</title>"
                "<date>1925</date>"
                "<format>218 p.</format></dc-record>"
            ),
            "</zs:records>",
        )

    def _dublincore_over_cap(self) -> str:
        return self._padded(
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<srw:searchRetrieveResponse xmlns:srw="http://www.loc.gov/zing/srw/"'
            ' xmlns:dc="http://purl.org/dc/elements/1.1/">'
            "<srw:records><srw:record><srw:recordData>"
            "<dc:dc>"
            "<dc:title>Le Comte de Monte-Cristo</dc:title>"
            "<dc:type>texte imprime</dc:type>"
            "<dc:publisher>Gallimard (Paris)</dc:publisher>"
            "<dc:date>1998</dc:date>"
            "<dc:format>500 p.</dc:format>"
            "</dc:dc>"
            "</srw:recordData></srw:record></srw:records>"
            "</srw:searchRetrieveResponse>",
            "</srw:records>",
        )

    def _mods_over_cap(self) -> str:
        return self._padded(
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<zs:searchRetrieveResponse xmlns:zs="http://www.loc.gov/zing/srw/">'
            "<zs:records><zs:record><zs:recordData>"
            '<mods xmlns="http://www.loc.gov/mods/v3">'
            "<typeOfResource>text</typeOfResource>"
            "<titleInfo><title>Cien anos de soledad</title></titleInfo>"
            "<physicalDescription><extent>417 p.</extent></physicalDescription>"
            "</mods>"
            "</zs:recordData></zs:record></zs:records>"
            "</zs:searchRetrieveResponse>",
            "</zs:records>",
        )

    def test_every_body_below_would_parse_if_the_cap_let_it_through(self):
        """The fixtures' own precondition, checked rather than asserted in prose.

        Without this, a typo in any body silently turns its cap test back into
        the vacuous shape this block exists to replace: the row would be absent
        because the record never parsed, not because the cap refused it.
        """
        # Bound and narrowed before the call: `find` answers `Element | None`,
        # and passing that straight in is a type error rather than a check.
        marc_record = _parsed(self._marc_over_cap()).find(f".//{marc_fields.RECORD_TAG}")
        assert marc_record is not None
        assert Fields(marc_record).get("245")
        assert _parsed(self._oenb_over_cap()).find(f".//{marc_fields.RECORD_TAG}") is not None
        assert _parsed(self._dublincore_over_cap()).find(f".//{metadata._DC}title") is not None
        assert _parsed(self._mods_over_cap()).find(f".//{metadata._MODS}mods") is not None
        assert _parsed(self._nkp_over_cap()).find(".//dc-record") is not None

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("host", "body", "isbn"),
        [
            (DNB, "_marc_over_cap", ENGLISH_ISBN),
            (K10PLUS, "_marc_over_cap", ENGLISH_ISBN),
            # **An ISBN each source is asked about, which is not one ISBN any
            # more.** `sources.SERVES_GROUPS` skips a national catalogue on the
            # lookup path for a registration group outside its remit, so the two
            # restricted sources are handed a book from their own group. With
            # `ENGLISH_ISBN` they are never asked, the cap is never reached, and
            # this test passes with the handler deleted.
            (OENB, "_oenb_over_cap", GERMAN_ISBN),
            (NLG, "_marc_over_cap", GREEK_ISBN),
            (NKP, "_nkp_over_cap", ENGLISH_ISBN),
            # The Alma envelope again, because this source shares the ÖNB's
            # profile. `ENGLISH_ISBN` and not a Spanish one, unlike the two
            # rows above: this source declares no `sources.SERVES_GROUPS` remit,
            # so it is asked about every registration group and the remit trap
            # those two rows record cannot arise here.
            (BNE, "_oenb_over_cap", ENGLISH_ISBN),
        ],
    )
    async def test_an_oversized_lookup_answer_costs_that_source(self, host, body, isbn):
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            for other in SRU_LOOKUP_HOSTS:
                mock.get(url__startswith=other).mock(
                    return_value=_xml(getattr(self, body)() if other == host else OENB_EMPTY)
                )
            mock.get(url__startswith=OPEN_LIBRARY).mock(return_value=httpx.Response(404))
            mock.get(url__startswith=GOOGLE_BOOKS).mock(return_value=httpx.Response(200, json={"items": []}))
            result = await lookup(isbn)

        name = SRU_LOOKUP_HOSTS[host]
        assert (name, Outcome.UNAVAILABLE) in result.attempts
        assert result.outcome is not Outcome.FOUND

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("host", "body"),
        [
            (DNB, "_marc_over_cap"),
            (K10PLUS, "_marc_over_cap"),
            (OENB, "_oenb_over_cap"),
            (NLG, "_marc_over_cap"),
            ("https://catalogue.bnf.fr", "_dublincore_over_cap"),
            ("http://lx2.loc.gov", "_mods_over_cap"),
        ],
    )
    async def test_an_oversized_search_answer_costs_that_source_its_rows(self, host, body):
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            for other, empty in (
                (DNB, DNB_EMPTY),
                (K10PLUS, K10PLUS_EMPTY),
                (OENB, OENB_EMPTY),
                (NLG, NLG_EMPTY),
                ("https://catalogue.bnf.fr", DNB_EMPTY),
                ("http://lx2.loc.gov", DNB_EMPTY),
            ):
                mock.get(url__startswith=other).mock(
                    return_value=_xml(getattr(self, body)() if other == host else empty)
                )
            mock.get(url__startswith=OPEN_LIBRARY).mock(return_value=httpx.Response(200, json={"docs": []}))
            rows = await search("clean code")

        assert rows == []

    @pytest.mark.asyncio
    async def test_an_enormous_catalogue_answer_is_unavailable_not_a_500(self):
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            silence_other_lookup_catalogues(mock, K10PLUS, DNB)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            mock.get(url__startswith=DNB).mock(return_value=_xml(self.ENORMOUS))
            mock.get(url__startswith=OPEN_LIBRARY).mock(return_value=httpx.Response(404))
            mock.get(url__startswith=GOOGLE_BOOKS).mock(return_value=httpx.Response(200, json={"items": []}))
            result = await lookup(GERMAN_ISBN)

        assert ("dnb", Outcome.UNAVAILABLE) in result.attempts

    @pytest.mark.asyncio
    async def test_one_enormous_source_does_not_cost_the_others(self):
        """The margin over the largest honest page is 1.52x, so a cap set a
        little low has to be survivable. It is: the other sources answer."""
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=DNB).mock(return_value=_xml(self.ENORMOUS))
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_RECORD))
            mock.get(url__startswith=OPEN_LIBRARY).mock(return_value=httpx.Response(404))
            result = await lookup(ENGLISH_ISBN)

        assert result.source == "k10plus"


class TestASubjectCarriesTheVocabularyTheRecordDeclared:
    """#134: the `$2` and the `$0`, which were both discarded before it.

    Everything here is a parser test on a field, because that is where the
    ticket's whole change is. Nothing is stored: a subject reaches
    `books.categories` as words and nothing else, and giving the vocabulary a
    column is #143. What these pin is that the stamp survives as far as the
    seam, and that nothing is invented on the way.
    """

    @staticmethod
    def _subjects(datafields: str) -> list[Subject]:
        subjects, _ = Fields(_marc_element(datafields)).controlled_subjects()
        return subjects

    def test_the_declared_vocabulary_and_the_identifier_are_both_kept(self):
        """The DNB's ordinary `650`: `$2 gnd` with a `(DE-588)` in `$0`."""
        assert self._subjects(
            '<datafield tag="650" ind1=" " ind2="7">'
            '<subfield code="0">(DE-588)4026894-9</subfield>'
            '<subfield code="a">Informatik</subfield>'
            '<subfield code="2">gnd</subfield></datafield>'
        ) == [Subject("Informatik", "gnd", "(DE-588)4026894-9")]

    def test_the_greek_authority_identifier_is_kept_whole(self):
        """The field the ticket was written around. `Subfields.gnd_identifier` drops
        this, and measured 2026-08-31 it drops **11 of 11** of the National
        Library of Greece's identifiers, because none is a `(DE-588)`."""
        assert self._subjects(
            '<datafield tag="651" ind1=" " ind2="7">'
            '<subfield code="a">Ευρώπη</subfield>'
            '<subfield code="0">urn:nbn:gr:nlg:01-A273635</subfield>'
            '<subfield code="2">nlgaf</subfield></datafield>'
        ) == [Subject("Ευρώπη", "nlgaf", "urn:nbn:gr:nlg:01-A273635")]

    def test_a_record_declaring_nothing_leaves_the_vocabulary_null(self):
        """Null and never guessed at, which is 199 of 199 live DNB `689`
        fields and 130 of 133 live K10plus `650` fields."""
        assert self._subjects(
            '<datafield tag="650" ind1=" " ind2=" "><subfield code="a">Kochbuch</subfield></datafield>'
        ) == [Subject("Kochbuch", None, None)]

    def test_an_identifier_with_no_vocabulary_beside_it_is_still_kept(self):
        """K10plus writes a ZBW house number, `655 $0 (DE-206)34`, with no
        `$2`, and that prefix names no vocabulary. The ticket asks for the
        identifier *whatever* the scheme, and a missing `$2` is not a reason
        to drop one."""
        assert self._subjects(
            '<datafield tag="655" ind1=" " ind2="4">'
            '<subfield code="0">(DE-206)34</subfield>'
            '<subfield code="a">Graue Literatur</subfield></datafield>'
        ) == [Subject("Graue Literatur", None, "(DE-206)34")]

    def test_an_identifier_naming_its_vocabulary_names_it_where_no_dollar_two_does(self):
        """K10plus writes `$0 (OCoLC)fst…` with no `$2` on 3 of 133 live `650`
        fields. The prefix decides on the catalogue path as on an upload
        (option AC, owner's ruling 2026-11-20), and the identifier is kept."""
        assert self._subjects(
            '<datafield tag="650" ind1=" " ind2=" ">'
            '<subfield code="a">Psychology</subfield>'
            '<subfield code="0">(OCoLC)fst01081447</subfield></datafield>'
        ) == [Subject("Psychology", "fast", "(OCoLC)fst01081447")]

    def test_a_vocabulary_with_no_identifier_beside_it_is_still_kept(self):
        """The OENB's `655 $2 bellobv`, which carries no `$0`."""
        assert self._subjects(
            '<datafield tag="655" ind1=" " ind2="7">'
            '<subfield code="a">Roman</subfield>'
            '<subfield code="2">bellobv</subfield></datafield>'
        ) == [Subject("Roman", "bellobv", None)]

    def test_the_vocabulary_code_is_lower_cased(self):
        """Two of the twelve codes measured are upper case, `VLK` on the OENB
        and `DLC` on K10plus. Unfolded, one vocabulary is two strings."""
        assert self._subjects(
            '<datafield tag="650" ind1=" " ind2="7">'
            '<subfield code="a">Drittes Reich</subfield>'
            '<subfield code="2">VLK</subfield></datafield>'
        ) == [Subject("Drittes Reich", "vlk", None)]

    def test_the_identifier_keeps_the_prefix_a_classification_drops(self):
        """`Classification.number` stores a GND number bare because the row has
        a scheme column. Here there is none, and `$2` does not supply one: this
        field names the DNB's genre list and the DNB's own authority file, which
        are two different answers."""
        assert self._subjects(
            '<datafield tag="655" ind1=" " ind2="7">'
            '<subfield code="a">Lyrik</subfield>'
            '<subfield code="0">(DE-101)1010836315</subfield>'
            '<subfield code="2">gatbeg</subfield></datafield>'
        ) == [Subject("Lyrik", "gatbeg", "(DE-101)1010836315")]

    def test_an_empty_leading_dollar_zero_does_not_lose_the_identifier(self):
        """The shape the live measurement could not see, because no catalogue
        writes it: `marc_fields` turns `<subfield code="0"/>` into `""`, so the
        first value is empty and the number sits behind it. 0 of the 718 live
        fields carry an empty `$0` anywhere, which is exactly why "the first
        `$0`" read as safe.

        **The two readers disagreeing is the defect, not the None.**
        `Subfields.gnd_identifier` scans every `$0`, so it found the number and wrote a
        classification row, while the subject beside it carried no identifier at
        all off the same field.
        """
        entry = Fields(
            _marc_element(
                '<datafield tag="650" ind1=" " ind2="7">'
                '<subfield code="a">Informatik</subfield>'
                '<subfield code="0"/>'
                '<subfield code="0">(DE-588)4026894-9</subfield>'
                '<subfield code="2">gnd</subfield></datafield>'
            )
        ).get("650")[0]

        assert entry.all("0") == ["", "(DE-588)4026894-9"]
        assert entry.subject_identifier() == "(DE-588)4026894-9"
        assert entry.gnd_identifier() == "4026894-9"

    def test_a_field_whose_only_identifier_is_empty_has_none(self):
        """The diagonal for the test above: skipping empties must not invent
        one. Without this, a reader returning the last value would pass the
        test above and fail here."""
        entry = Fields(
            _marc_element(
                '<datafield tag="650" ind1=" " ind2="7">'
                '<subfield code="a">Informatik</subfield>'
                '<subfield code="0"/></datafield>'
            )
        ).get("650")[0]

        assert entry.subject_identifier() is None

    def test_the_first_identifier_is_the_one_taken(self):
        """Where a live subject field carries a `(DE-588)` it is the first of
        its `$0` values, 691 of 691, and the `d-nb.info` URL and the `(DE-101)`
        house number follow. This is that order, and taking the last would file
        the DNB's own shelf number where the GND identifier is the point."""
        assert self._subjects(
            '<datafield tag="650" ind1=" " ind2="7">'
            '<subfield code="0">(DE-588)4026894-9</subfield>'
            '<subfield code="0">https://d-nb.info/gnd/4026894-9</subfield>'
            '<subfield code="0">(DE-101)4026894-9</subfield>'
            '<subfield code="a">Informatik</subfield>'
            '<subfield code="2">gnd</subfield></datafield>'
        ) == [Subject("Informatik", "gnd", "(DE-588)4026894-9")]

    def test_a_dewey_edition_number_is_never_read_as_a_vocabulary(self):
        """`$2` means something else on `082`: it is the Dewey **edition**, and
        the three fixtures in this file spell it `23sdnb`, `22/ger` and `21`.

        **This test used to assert the trap open.** It read
        a no argument `$2` read off `fields["082"][0]` and asserted `"21"`, to
        show the field really carries a readable `$2`. That was true and was also
        the call the docstring claimed was impossible. The reader takes the tag
        now and raises, and cannot be spelled without one, so the same
        demonstration is a `pytest.raises`, and the
        anti vacuity it was there for is unchanged: without it the two
        assertions below pass on a record with no subject field, which is every
        record.
        """
        fields = Fields(
            _marc_element(
                '<datafield tag="082" ind1="0" ind2="4">'
                '<subfield code="a">940</subfield>'
                '<subfield code="2">21</subfield></datafield>'
            )
        )
        subjects, headings = fields.controlled_subjects()

        with pytest.raises(ValueError, match="082"):
            fields.get("082")[0].subject_vocabulary("082")
        assert subjects == []
        assert headings == []
        assert [heading.number for heading in fields.ddc_headings()] == ["940"]

    def test_a_classification_row_is_still_written_for_the_gnd_alone(self):
        """The half that deliberately did not change. A `classifications` row
        names a scheme from a closed four member set, so the Greek authority
        file cannot be one however well the record declares it."""
        greek = (
            '<datafield tag="651" ind1=" " ind2="7">'
            '<subfield code="a">Ευρώπη</subfield>'
            '<subfield code="0">urn:nbn:gr:nlg:01-A273635</subfield>'
            '<subfield code="2">nlgaf</subfield></datafield>'
        )
        german = (
            '<datafield tag="650" ind1=" " ind2="7">'
            '<subfield code="0">(DE-588)4026894-9</subfield>'
            '<subfield code="a">Informatik</subfield>'
            '<subfield code="2">gnd</subfield></datafield>'
        )
        _, headings = Fields(_marc_element(greek + german)).controlled_subjects()

        assert headings == [Heading(ClassificationScheme.GND, "4026894-9", "Informatik")]

    def test_the_689_restatement_folds_into_the_field_that_declared(self):
        """A whole DNB record, through the parser and the seam. `650` declares
        `gnd` and `689` restates the same words declaring nothing, on 199 of 199
        live fields, and the record must carry the heading once."""
        node = next(_parsed(DNB_RECORD).iter(marc_fields.RECORD_TAG))
        record = metadata._dnb_record(Fields(node), "9783960092353")

        assert record is not None
        assert record.subjects == (Subject("Informatik", "gnd", "(DE-588)4026894-9"),)


class TestK10plusIdentity:
    """Matching an ISBN is not the same as being the book it belongs to."""

    @pytest.mark.asyncio
    async def test_a_qualified_isbn_beside_the_records_own_is_a_cross_reference(self):
        """`020 $q` beside an unqualified entry names another edition.

        Observed live: searching Dune's American ISBN returned a Ukrainian
        translation whose record carries `9780441013593 $q amerik. Original`.

        **The record carries its own ISBN too, and this fixture used to leave it
        out.** Re-read live on 2026-08-30, `pica.isb=9780441013593` returns two
        records: the translation, `9786171276895` with the American ISBN beside
        it as `$q amerik. Original`, and the American edition itself, both of
        whose entries read `$q : pbk.`. Both halves of `Fields._isbn_entries` are in
        that one answer, which is why the two tests here are its two arms: the
        translation is refused because it names its own ISBN plainly, and the
        edition below is taken because it names nothing else.
        """
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            silence_other_lookup_catalogues(mock, K10PLUS, DNB)
            mock.get(url__startswith=K10PLUS).mock(
                return_value=_xml(
                    _marc(
                        _marc_record(
                            isbn=ENGLISH_ISBN,
                            isbn_qualifier="amerik. Original",
                            title='<subfield code="a">Velykyj Hetsbi</subfield>',
                            extra=(
                                '<datafield tag="020"><subfield code="a">9786171276895</subfield></datafield>'
                            ),
                        )
                    )
                )
            )
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_EMPTY))
            mock.get(url__startswith=OPEN_LIBRARY).mock(return_value=httpx.Response(404))
            mock.get(url__startswith=GOOGLE_BOOKS).mock(return_value=httpx.Response(200, json={"items": []}))
            result = await lookup(ENGLISH_ISBN)

        assert result.outcome is Outcome.NOT_FOUND

    @pytest.mark.asyncio
    async def test_a_record_naming_the_isbn_only_as_cancelled_is_refused(self):
        """`020 $z` is an ISBN the catalogue says is **not** this book's.

        **The shape is the National Library of Greece's, measured**: asking it
        for `0000000000000` returns a record whose 020 reads
        `$a 9789602675441 $z 0000000000000`, so the index covers `$z` and the
        answer is a real book with an unrelated number recorded as cancelled.
        The Spanish National Library does the same thing on the same probe. A
        cancelled or invalid ISBN is exactly what a catalogue uses to record a
        number that was printed on a **different** book, so admitting one puts
        an unrelated record on a shelf from a barcode scan.

        **`$a` and `$z` in one entry, deliberately, and that is what makes this
        a guard rather than a restatement.** `Fields.claims_isbn` reading `$z`
        is a one expression change and this fails on it. The other shape, an
        020 carrying `$z` alone, is refused twice over, by the `020` filter
        dropping the entry and by `Fields.claims_isbn` reading `$a`, so no single
        expression change can reach it and the test below pins the behaviour
        without pinning either mechanism.
        """
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=K10PLUS).mock(
                return_value=_xml(
                    _marc(
                        # Built inline rather than through `_marc_record`,
                        # because the `$z` has to sit in the **same** 020 entry
                        # as the `$a`, which is the shape the catalogue writes
                        # and the only one a single expression change reaches.
                        '<record xmlns="http://www.loc.gov/MARC21/slim">'
                        "<leader>01533nam a2200505 c 4500</leader>"
                        '<datafield tag="020" ind1=" " ind2=" ">'
                        '<subfield code="a">9786171276895</subfield>'
                        f'<subfield code="z">{ENGLISH_ISBN}</subfield>'
                        "</datafield>"
                        '<datafield tag="245" ind1="1" ind2="0">'
                        '<subfield code="a">Another Book Entirely</subfield>'
                        "</datafield>"
                        '<datafield tag="300" ind1=" " ind2=" ">'
                        '<subfield code="a">218 S.</subfield></datafield>'
                        "</record>"
                    )
                )
            )
            # After the K10plus route, never before: routes resolve in
            # registration order and this one is a catch-all over every SRU
            # target. Registered first it answers for K10plus and this test
            # asserts NOT_FOUND against a source that was never asked.
            silence_sru_catalogues(mock)
            mock.get(url__startswith=OPEN_LIBRARY).mock(return_value=httpx.Response(404))
            mock.get(url__startswith=GOOGLE_BOOKS).mock(return_value=httpx.Response(200, json={"items": []}))
            result = await lookup(ENGLISH_ISBN)

        assert result.outcome is Outcome.NOT_FOUND

    @pytest.mark.asyncio
    async def test_a_record_whose_only_isbn_is_cancelled_is_refused(self):
        """The other `$z` shape: an 020 carrying no `$a` at all.

        Measured at the Spanish National Library on 2026-09-05:
        `alma.isbn=0000000000000` returns one record and its only 020 is
        `$z 00-00000-00-0`.

        **Behaviour, not mechanism.** Two things refuse this independently and
        neither can be removed alone to make this fail, which is stated rather
        than left for whoever tries: the `020` filter keeps only entries carrying
        `$a`, and `Fields.claims_isbn` reads `$a`. Measured by mutation on
        2026-09-05: widening either one on its own leaves the whole suite green.
        """
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=K10PLUS).mock(
                return_value=_xml(
                    _marc(
                        '<record xmlns="http://www.loc.gov/MARC21/slim">'
                        "<leader>01533nam a2200505 c 4500</leader>"
                        '<datafield tag="020" ind1=" " ind2=" ">'
                        f'<subfield code="z">{ENGLISH_ISBN}</subfield>'
                        "</datafield>"
                        '<datafield tag="245" ind1="1" ind2="0">'
                        '<subfield code="a">Another Book Entirely</subfield>'
                        "</datafield>"
                        '<datafield tag="300" ind1=" " ind2=" ">'
                        '<subfield code="a">218 S.</subfield></datafield>'
                        "</record>"
                    )
                )
            )
            # After the K10plus route, never before: routes resolve in
            # registration order and this one is a catch-all over every SRU
            # target. Registered first it answers for K10plus and this test
            # asserts NOT_FOUND against a source that was never asked.
            silence_sru_catalogues(mock)
            mock.get(url__startswith=OPEN_LIBRARY).mock(return_value=httpx.Response(404))
            mock.get(url__startswith=GOOGLE_BOOKS).mock(return_value=httpx.Response(200, json={"items": []}))
            result = await lookup(ENGLISH_ISBN)

        assert result.outcome is Outcome.NOT_FOUND

    @pytest.mark.asyncio
    async def test_a_record_whose_every_isbn_is_qualified_is_still_this_book(self):
        """A binding is not a cross reference, and refusing it lost the book.

        The qualifier here is what a Greek record writes on a fifth of the books
        it holds. Measured 2026-08-30 over 500 distinct NLG records drawn from
        ten title searches: 317 carry an 020 and **63 of those name their ISBN
        only in a qualified entry**. The K10plus figure from the same probe is
        159 of 231.
        """
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            silence_other_lookup_catalogues(mock, K10PLUS, DNB)
            mock.get(url__startswith=K10PLUS).mock(
                return_value=_xml(_marc(_marc_record(isbn=ENGLISH_ISBN, isbn_qualifier="χαρτόδετο")))
            )
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_EMPTY))
            result = await lookup(ENGLISH_ISBN)

        assert result.outcome is Outcome.FOUND
        assert result.source == "k10plus"

    @pytest.mark.asyncio
    async def test_matches_a_record_holding_the_isbn_10_form(self):
        """020 often holds the ISBN-10 even for a search by ISBN-13.

        Comparing the strings would miss the record, which is most of what a
        pre-2007 printing is catalogued under.
        """
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(_marc_record(isbn="0743273567")))
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_EMPTY))
            result = await lookup(ENGLISH_ISBN)

        assert result.source == "k10plus"
        assert result.record is not None
        assert result.record.title == "The Great Gatsby"

    @pytest.mark.asyncio
    async def test_prefers_the_fullest_of_several_printings(self):
        """One ISBN returns a handful of near-identical records."""
        sparse = _marc_record(title='<subfield code="a">The Great Gatsby</subfield>')
        full = _marc_record(
            title='<subfield code="a">The Great Gatsby</subfield>',
            extra='<datafield tag="520"><subfield code="a">Long Island, 1922.</subfield></datafield>',
        )
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(_marc(sparse, full)))
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_EMPTY))
            result = await lookup(ENGLISH_ISBN)

        assert result.record is not None
        assert result.record.description == "Long Island, 1922."


class TestK10plusRecord:
    """MARC packs the shape of a catalogue card, not the shape of a book."""

    async def _lookup(self, record: str, isbn: str = ENGLISH_ISBN):
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(_marc(record)))
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_EMPTY))
            result = await lookup(isbn)
        assert result.record is not None
        return result.record

    @pytest.mark.asyncio
    async def test_maps_the_record_onto_book_fields(self):
        data = await self._lookup(_marc_record())
        assert data.title == "The Great Gatsby"
        assert data.author == "F. Scott Fitzgerald"
        assert data.publisher == "Scribner"
        assert data.year == 1925
        assert data.page_count == 218
        assert data.language == "en"

    @pytest.mark.asyncio
    async def test_reads_the_year_out_of_a_free_text_date(self):
        """`$c` really does arrive as "1925 (copyright)"."""
        data = await self._lookup(_marc_record())
        assert data.year == 1925

    @pytest.mark.asyncio
    async def test_drops_the_punctuation_that_introduces_the_next_subfield(self):
        """A record ends `$a` with the separator for `$b`, so titles carry a colon."""
        data = await self._lookup(
            _marc_record(
                title=(
                    '<subfield code="a">The Great Gatsby :</subfield><subfield code="b">a novel</subfield>'
                )
            )
        )
        assert data.title == "The Great Gatsby"
        assert data.subtitle == "a novel"

    @pytest.mark.asyncio
    async def test_closes_the_filing_space_after_an_elided_article(self):
        """`L' etranger` is a sorting device, not how the title is printed."""
        data = await self._lookup(_marc_record(title='<subfield code="a">L\' etranger</subfield>'))
        assert data.title == "L'etranger"

    @pytest.mark.asyncio
    async def test_a_numbered_volume_becomes_a_title_and_a_series(self):
        """`$a` is the collective title and `$p` the book somebody is holding.

        Without this the whole series is catalogued seven times under one name.
        """
        data = await self._lookup(
            _marc_record(
                title=(
                    '<subfield code="a">Harry Potter</subfield>'
                    '<subfield code="n">[1]</subfield>'
                    '<subfield code="p">The philosopher\'s stone</subfield>'
                )
            )
        )
        assert data.title == "The philosopher's stone"
        assert data.series_name == "Harry Potter"
        assert data.series_index == 1

    @pytest.mark.asyncio
    async def test_keeps_the_author_and_drops_the_translator(self):
        """A translator arrives in the same field as an author, marked `$4`."""
        data = await self._lookup(
            _marc_record(
                extra=(
                    '<datafield tag="700"><subfield code="a">Robben, Bernhard</subfield>'
                    '<subfield code="4">trl</subfield></datafield>'
                )
            )
        )
        assert data.author == "F. Scott Fitzgerald"

    @pytest.mark.asyncio
    async def test_ignores_an_added_entry_for_the_original_work(self):
        """A 700 carrying `$t` links a title, and its name is already the author's."""
        data = await self._lookup(
            _marc_record(
                extra=(
                    '<datafield tag="700"><subfield code="a">Fitzgerald, F. Scott</subfield>'
                    '<subfield code="t">The Great Gatsby</subfield>'
                    '<subfield code="4">aut</subfield></datafield>'
                )
            )
        )
        assert data.author == "F. Scott Fitzgerald"

    @pytest.mark.asyncio
    async def test_leaves_a_corporate_name_in_catalogue_order(self):
        """Two commas is not "Surname, Forenames", and flipping it mangles it."""
        data = await self._lookup(
            '<record xmlns="http://www.loc.gov/MARC21/slim">'
            f'<datafield tag="020"><subfield code="a">{ENGLISH_ISBN}</subfield></datafield>'
            '<datafield tag="245"><subfield code="a">A report</subfield></datafield>'
            '<datafield tag="100">'
            '<subfield code="a">Springer, Berlin, Heidelberg</subfield>'
            '<subfield code="4">aut</subfield></datafield></record>'
        )
        assert data.author == "Springer, Berlin, Heidelberg"


class TestCrossReferenceGuard:
    """The DNB's identifier index matches a mention, not an identity."""

    @pytest.mark.asyncio
    async def test_a_placeholder_record_is_a_miss_so_another_source_can_answer(self):
        """Observed live: a French ISBN returned a German set titled `[Hauptbd.].`

        Accepting it poisons the catalogue entry for good, and the record it
        displaced was sitting in the other source all along.
        """
        placeholder = DNB_RECORD.replace(
            '<subfield code="a">Praxiswissen Docker</subfield>',
            '<subfield code="a">[Hauptbd.].</subfield>',
        )
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(_marc(_marc_record(isbn=GERMAN_ISBN))))
            mock.get(url__startswith=DNB).mock(return_value=_xml(placeholder))
            result = await lookup(GERMAN_ISBN)

        assert result.source == "k10plus"


class TestMerge:
    """Taking the first hit and stopping left fields empty that the other had."""

    @pytest.mark.asyncio
    async def test_fills_gaps_from_the_other_catalogue(self):
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=K10PLUS).mock(
                return_value=_xml(
                    _marc(
                        _marc_record(
                            isbn=GERMAN_ISBN,
                            extra=(
                                '<datafield tag="520">'
                                '<subfield code="a">Long Island, 1922.</subfield>'
                                "</datafield>"
                            ),
                        )
                    )
                )
            )
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_RECORD))
            result = await lookup(GERMAN_ISBN)

        assert result.record is not None
        # The DNB leads for a German ISBN and keeps its own title.
        assert result.record.title == "Praxiswissen Docker"
        # The blurb exists only on the K10plus record. A DNB record never
        # carries one, so this is the field that proves a merge happened.
        assert result.record.description == "Long Island, 1922."
        assert result.source == "dnb+k10plus"

    @pytest.mark.asyncio
    async def test_a_field_that_is_already_set_is_never_overwritten(self):
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=K10PLUS).mock(
                return_value=_xml(
                    _marc(
                        _marc_record(
                            isbn=GERMAN_ISBN,
                            title='<subfield code="a">Wrong title</subfield>',
                        )
                    )
                )
            )
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_RECORD))
            result = await lookup(GERMAN_ISBN)

        assert result.record is not None
        assert result.record.title == "Praxiswissen Docker"

    @pytest.mark.asyncio
    async def test_subjects_are_unioned_because_both_feed_the_tag_guess(self):
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=K10PLUS).mock(
                return_value=_xml(
                    _marc(
                        _marc_record(
                            isbn=GERMAN_ISBN,
                            extra=(
                                '<datafield tag="650"><subfield code="a">Science Fiction</subfield>'
                                "</datafield>"
                            ),
                        )
                    )
                )
            )
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_RECORD))
            result = await lookup(GERMAN_ISBN)

        assert result.record is not None
        assert set(result.record.subject_labels) == {"Informatik", "Science Fiction"}

    @pytest.mark.asyncio
    async def test_a_classification_is_kept_whole_and_its_caption_too(self):
        """Both halves, because they catch opposite records.

        The caption is what a substring match against an English tag name
        needs; the number is what a German record has instead. Dropping either
        narrows the suggestion rather than sharpening it.

        **What supplies which half moved on 2026-08-24.** Under Dublin Core the
        DNB captioned its Dewey number, `830 Deutsche Literatur`; MARC 082
        carries the number alone, and it is the GND subject heading that now
        arrives with words attached.
        """
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_RECORD))
            result = await lookup(GERMAN_ISBN)

        assert result.record is not None
        assert result.record.headings == (
            Heading(ClassificationScheme.DDC, "004"),
            Heading(ClassificationScheme.GND, "4026894-9", "Informatik"),
        )

    @pytest.mark.asyncio
    async def test_a_marc_dewey_number_arrives_with_no_caption(self):
        """082 carries the notation and the printed schedule carries the words,
        so a caption here would be ours rather than the catalogue's."""
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=K10PLUS).mock(
                return_value=_xml(
                    _marc(
                        _marc_record(
                            isbn=GERMAN_ISBN,
                            extra=('<datafield tag="082"><subfield code="a">005.133</subfield></datafield>'),
                        )
                    )
                )
            )
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_EMPTY))
            result = await lookup(GERMAN_ISBN)

        assert result.record is not None
        assert result.record.headings == (Heading(ClassificationScheme.DDC, "005.133"),)

    @pytest.mark.asyncio
    async def test_the_marc_segmentation_prime_is_stripped(self):
        """`005.13/3` is how K10plus spells what the DNB stores as `005.133`.
        Measured live 2026-08-23: 53 of 463 082 `$a` values carry the prime, so
        storing it raw makes two rows for one heading."""
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=K10PLUS).mock(
                return_value=_xml(
                    _marc(
                        _marc_record(
                            isbn=GERMAN_ISBN,
                            extra=('<datafield tag="082"><subfield code="a">005.13/3</subfield></datafield>'),
                        )
                    )
                )
            )
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_EMPTY))
            result = await lookup(GERMAN_ISBN)

        assert result.record is not None
        assert result.record.headings == (Heading(ClassificationScheme.DDC, "005.133"),)

    @pytest.mark.asyncio
    async def test_a_marc_field_that_is_not_a_dewey_number_is_dropped(self):
        """084 holds RVK and BK notations in the same shape. A number whose
        scheme nothing here reads cannot be sorted, matched or shown."""
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=K10PLUS).mock(
                return_value=_xml(
                    _marc(
                        _marc_record(
                            isbn=GERMAN_ISBN,
                            extra=('<datafield tag="082"><subfield code="a">ST 250</subfield></datafield>'),
                        )
                    )
                )
            )
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_EMPTY))
            result = await lookup(GERMAN_ISBN)

        assert result.record is not None
        assert result.record.headings == ()

    @pytest.mark.asyncio
    async def test_k10plus_leads_for_a_non_german_isbn(self):
        """The DNB holds foreign books mostly as cross references, not records."""
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(_marc(_marc_record(isbn=ENGLISH_ISBN))))
            mock.get(url__startswith=DNB).mock(
                return_value=_xml(DNB_RECORD.replace("Praxiswissen Docker", "Etwas anderes"))
            )
            result = await lookup(ENGLISH_ISBN)

        assert result.record is not None
        assert result.record.title == "The Great Gatsby"


class TestSearchTerms:
    """A typed query goes into a query language, so it has to be made safe."""

    def test_splits_on_whitespace(self):
        assert metadata._search_terms("moby dick melville") == [
            "moby",
            "dick",
            "melville",
        ]

    def test_strips_cql_metacharacters(self):
        """No book's title depends on an unbalanced quote."""
        assert '"' not in "".join(metadata._search_terms('moby "dick" =(x)'))

    def test_drops_boolean_keywords(self):
        """A search for "black and white" must not become an operator."""
        assert metadata._search_terms("black and white") == ["black", "white"]

    def test_drops_single_letters(self):
        """Initials and articles are noise in a catalogue index."""
        assert metadata._search_terms("j k rowling") == ["rowling"]

    def test_an_empty_query_yields_nothing(self):
        assert metadata._search_terms("   ") == []

    def test_a_word_carrying_a_control_character_is_dropped_rather_than_refused(self):
        # `str.split` does not split on one, so it survives into a term that
        # `targets.cql_term` refuses. The rest of the query is still asked.
        assert metadata._search_terms("moby di" + chr(1) + "ck melville") == ["moby", "melville"]


class TestAccentsAndNearSpellings:
    """Half the shelf is not English and phone keyboards have no umlauts."""

    def test_folds_accents(self):
        assert metadata._normalise_words("Schätzing") == {"schatzing"}

    def test_matches_an_unaccented_spelling(self):
        assert metadata._matches_any("schatzing", {"schatzing"})

    def test_matches_a_genitive(self):
        """`Manns` against `mann`, which an exact set membership missed."""
        assert metadata._matches_any("manns", {"mann"})

    def test_does_not_match_a_different_word(self):
        assert not metadata._matches_any("code", {"coder", "encode"})


class TestRanking:
    """The catalogues return catalogue order, so the ranking here is the ranking."""

    def match(self, **overrides: Any) -> Record:
        """One row, defaulting to a primary source so the penalty is opt in."""
        overrides.setdefault("source", "open_library")
        return Record(**overrides)

    def rank(self, matches, query, prefer_language=None):
        """Through `_ranked`, which is the ordering `search` ships.

        This used to be its own `sorted` over `_relevance`. That pinned the key
        and nothing about the ordering: `reverse=True` could be dropped from the
        real call and every arm below stayed green.
        """
        return metadata._ranked(matches, metadata._search_terms(query), prefer_language)

    def test_a_query_with_no_usable_word_leaves_catalogue_order_alone(self):
        thin = self.match(title="Dune")
        complete = self.match(
            title="Dune", author="Frank Herbert", year=2021, publisher="Ace", page_count=600
        )
        assert self.rank([thin, complete], "j k") == [thin, complete]

    def test_a_row_with_no_title_is_ranked_by_its_author(self):
        untitled = self.match(title="", author="Herman Melville")
        other = self.match(title="Typee", author="Somebody Else")
        assert self.rank([other, untitled], "melville")[0] is untitled

    def test_the_novel_outranks_a_book_about_it(self):
        """The study guide carries the author's name inside its own title.

        Weighting a title match above an author match let it win, which is why
        they are worth the same and why the precision term exists.
        """
        novel = self.match(title="Der Zauberberg", author="Thomas Mann")
        guide = self.match(
            title="Textanalyse und Interpretation zu Thomas Manns Der Zauberberg",
            author="Nadine Heckner",
        )
        assert self.rank([guide, novel], "der zauberberg thomas mann")[0] is novel

    def test_a_row_matching_both_title_and_author_wins(self):
        """How people search: the title, then who wrote it."""
        novel = self.match(title="L'etranger", author="Albert Camus")
        study = self.match(title="L'Etranger, Camus", author="Pierre Louis Rey")
        assert self.rank([study, novel], "l'etranger camus")[0] is novel

    def test_a_complete_row_never_outranks_a_matching_one(self):
        """ "Christmas at Hogwarts" came second for "harry potter" this way."""
        matching = self.match(title="Harry Potter and the Philosopher's Stone")
        unrelated = self.match(
            title="Christmas at Hogwarts",
            author="J. K. Rowling",
            year=2024,
            publisher="Bloomsbury",
            page_count=100,
            isbn="9780747532699",
            cover_url="https://example.test/cover.jpg",
        )
        ranked = self.rank([unrelated, matching], "harry potter philosopher stone")
        assert ranked[0] is matching

    def test_a_more_pickable_row_breaks_a_tie_between_equal_matches(self):
        sparse = self.match(title="Dune", author="Frank Herbert")
        full = self.match(
            title="Dune",
            author="Frank Herbert",
            year=1965,
            publisher="Chilton",
            page_count=412,
            isbn="9780441013593",
        )
        assert self.rank([sparse, full], "dune herbert")[0] is full

    def test_the_readers_language_breaks_a_tie(self):
        german = self.match(title="Der Schwarm", author="Frank Schätzing", language="de")
        english = self.match(title="Der Schwarm", author="Frank Schätzing", language="en")
        assert self.rank([english, german], "der schwarm schatzing", "de")[0] is german

    def test_the_readers_language_does_not_outrank_a_title_match(self):
        """A German library searching an English title still gets it."""
        wanted = self.match(title="Moby Dick", author="Herman Melville", language="en")
        other = self.match(title="Etwas anderes", author="Herman Melville", language="de")
        assert self.rank([other, wanted], "moby dick melville", "de")[0] is wanted

    def test_a_regional_only_row_ranks_below_an_equal_primary_one(self):
        primary = self.match(title="Dune", author="Frank Herbert", source="open_library")
        regional = self.match(title="Dune", author="Frank Herbert", source="loc")
        assert self.rank([regional, primary], "dune herbert")[0] is primary

    def test_a_regional_row_a_primary_also_found_is_not_penalised(self):
        """Being confirmed by a second catalogue is not a reason to demote."""
        confirmed = self.match(
            title="Der Schwarm",
            author="Frank Schätzing",
            source="bnf+k10plus",
            isbn="9783596164530",
        )
        thin = self.match(title="Der Schwarm", author="Frank Schätzing", source="k10plus")
        assert self.rank([thin, confirmed], "der schwarm schatzing")[0] is confirmed

    def test_a_subtitle_does_not_dilute_the_score(self):
        """It counts for matching and not for precision.

        Including it in the denominator put "Clean Code: A Handbook of Agile
        Software Craftsmanship" three points below a reprint with no subtitle.
        """
        with_subtitle = self.match(
            title="Clean Code",
            subtitle="A Handbook of Agile Software Craftsmanship",
            author="Robert C. Martin",
            year=2008,
            isbn="9780132350884",
            publisher="Prentice Hall",
            page_count=444,
        )
        without = self.match(title="Clean Code", author="Robert Martin", year=2025)
        assert self.rank([without, with_subtitle], "clean code robert martin")[0] is (with_subtitle)

    def test_a_row_matching_nothing_scores_zero(self):
        unrelated = self.match(title="Something else", author="Nobody")
        assert metadata._relevance(unrelated, ["dune"], None)[0] == 0


class TestPickabilityIsNotRecordCompleteness:
    """`_PICKABLE_FIELDS` and `Record.completeness` are two scores, not one.

    They share four field names and differ on five, and the standing proposal
    is to fold them. Each arm here holds one of the five differences by its own
    reason, so a fold in either direction goes red by name rather than by a
    count somebody has to interpret.

    **What these do not hold is the ordering of whole live result sets.** They
    are written over constructed rows, so they say which field moves which part
    of the tuple and nothing about how often it decides a real search.

    **Nor do they hold the arity of the key.** Shrinking `_relevance`'s tuple
    passes every arm here and is caught by mypy, at the annotated `return` in
    `metadata.py`, because the type is declared. Stated rather than armed: a
    second instrument already refuses it.
    """

    def match(self, **overrides: Any) -> Record:
        """One row, defaulting to a primary source so the penalty is opt in."""
        overrides.setdefault("source", "open_library")
        return Record(**overrides)

    def relevance(
        self, match: Record, query: str, prefer_language: str | None = None
    ) -> tuple[int, int, int]:
        return metadata._relevance(match, metadata._search_terms(query), prefer_language)

    def test_a_row_carrying_an_isbn_outranks_an_identical_row_without_one(self):
        """A title query supplies no ISBN, so carrying one is the row's own.

        **This row shape does not occur on the SRU search door.** An ISBN with
        no cover beside it is unreachable there, because each of those readers
        derives the cover from the ISBN it just read: see
        `TestASearchRowsCoverIsDerivedFromItsOwnIsbn`. What this arm holds is
        what the field is worth in the tuple, not what a live row looks like.
        """
        scannable = self.match(title="Dune", author="Frank Herbert", isbn="9780441013593")
        bare = self.match(title="Dune", author="Frank Herbert")
        assert self.relevance(scannable, "dune herbert")[1] > self.relevance(bare, "dune herbert")[1]

    def test_a_row_carrying_a_cover_outranks_an_identical_row_without_one(self):
        """The picker shows the cover, so a row without one is harder to pick.

        **The mirrored shape, and it is reachable on two doors only.** A cover
        with no ISBN beside it comes from Open Library's own cover id or
        Google's thumbnail; on the SRU door the pair moves together. Same
        reading as the arm above.
        """
        illustrated = self.match(
            title="Dune",
            author="Frank Herbert",
            cover_url="https://example.com/cover.jpg",
        )
        bare = self.match(title="Dune", author="Frank Herbert")
        assert self.relevance(illustrated, "dune herbert")[1] > self.relevance(bare, "dune herbert")[1]

    def test_a_blurb_does_not_lift_a_row_above_an_identical_one(self):
        """Which rows carry one is a fact about the catalogue, not the book.

        `_open_library_search` writes no description at all and the DNB carries
        a 520 on 1 of 85 live records, so scoring it ranks by source.
        """
        blurbed = self.match(title="Dune", author="Frank Herbert", description="A desert planet.")
        bare = self.match(title="Dune", author="Frank Herbert")
        assert self.relevance(blurbed, "dune herbert") == self.relevance(bare, "dune herbert")

    def test_subjects_do_not_lift_a_row_above_an_identical_one(self):
        """The same source signal: an Open Library search row carries none."""
        classified = self.match(
            title="Dune",
            author="Frank Herbert",
            subjects=uncontrolled(("Science fiction",)),
        )
        bare = self.match(title="Dune", author="Frank Herbert")
        assert self.relevance(classified, "dune herbert") == self.relevance(bare, "dune herbert")

    def test_a_series_name_is_worth_its_weight_once(self):
        """It is already scored in the matching term, which is the stronger one."""
        in_series = self.match(title="Dune", author="Frank Herbert", series_name="Dune Chronicles")
        bare = self.match(title="Dune", author="Frank Herbert")
        scored = self.relevance(in_series, "dune chronicles")
        unscored = self.relevance(bare, "dune chronicles")
        # **The inequality is not the equality restated.** The equality compares
        # `score += _SERIES_WEIGHT` against `_SERIES_WEIGHT` and so cannot fail
        # under any value of it: measured, `_SERIES_WEIGHT = 0` left this arm
        # green, and at zero the claim this arm exists for, that a series name is
        # already scored in the first element, is false.
        assert scored[0] > unscored[0]
        assert scored[0] - unscored[0] == metadata._SERIES_WEIGHT
        assert scored[1] == unscored[1]

    def test_the_readers_language_is_worth_its_weight_once(self):
        """Also already scored in the matching term, by `_LANGUAGE_WEIGHT`.

        **The row without a language declares none, rather than declaring a
        different one.** Two rows that both name a language move the pickability
        term together, so that pair cannot see `language` being added to
        `_PICKABLE_FIELDS`: measured, the mutation passed this arm before it was
        written this way.
        """
        wanted = self.match(title="Dune", author="Frank Herbert", language="de")
        silent = self.match(title="Dune", author="Frank Herbert")
        scored = self.relevance(wanted, "dune herbert", "de")
        unscored = self.relevance(silent, "dune herbert", "de")
        # The same floor, for the same reason, against `_LANGUAGE_WEIGHT`. See
        # the series arm above.
        assert scored[0] > unscored[0]
        assert scored[0] - unscored[0] == metadata._LANGUAGE_WEIGHT
        assert scored[1] == unscored[1]

    def test_every_pickable_name_is_readable_off_a_record(self):
        """A name left behind by a rename raises on a live search, not here.

        `hasattr` and not `dataclasses.fields`, for the reason
        `test_catalogue.py::TestHowCompleteARecordIs` states at its twin: the
        score reads with `getattr`, so a field test refuses a derived name that
        works.
        """
        record = Record()
        assert [name for name in metadata._PICKABLE_FIELDS if not hasattr(record, name)] == []


#: One record per SRU serialisation, with a slot for its identifier, beside the
#: element that fills the slot.
#:
#: **Each body carries more than the minimum, and that is the arm's reach.**
#: `TestASearchRowsCoverIsDerivedFromItsOwnIsbn` compares a record carrying an
#: identifier against the same record without one, so it can only observe a
#: cover keyed on an element the record carries: a cover built from a
#: description was measured passing a minimal body of this shape. Every field
#: in that class's `ALSO_READ` comes out of each of these, and is asserted, so
#: cutting a body back reddens an arm rather than narrowing it in silence.
#:
#: **The electronic location is here for the element a real cover would come
#: from, and it is the one worth not tidying away.** No reader reads `856 $u`
#: or a MODS `location/url` today, so a cover keyed on either passed the
#: enriched bodies before this line: closing the element a plant happened to
#: use and leaving the element an implementation would use is the same
#: mistake one level down. Carrying it costs nothing, measured: a record with
#: it still decodes on both readers and is not refused as an online resource,
#: which `marc_fields.Fields.describes_a_book` decides off the carrier codes
#: rather than off this field. Dublin Core has no standard equivalent and its
#: body is unchanged.
#:
#: **Keyed on the reader, because a body is a serialisation.** Which row runs
#: which body is the roster's business and is derived below.
SRU_PROBE_MARC = (
    '<record xmlns="http://www.loc.gov/MARC21/slim">'
    "<leader>01533nam a2200505 c 4500</leader>"
    "{identifier}"
    '<datafield tag="041" ind1=" " ind2=" ">'
    '<subfield code="a">ger</subfield></datafield>'
    '<datafield tag="100" ind1="1" ind2=" ">'
    '<subfield code="a">Muster, Anna</subfield>'
    '<subfield code="4">aut</subfield></datafield>'
    '<datafield tag="245" ind1="1" ind2="0">'
    '<subfield code="a">Ein Probeband</subfield></datafield>'
    '<datafield tag="264" ind1=" " ind2="1">'
    '<subfield code="b">Ein Verlag</subfield>'
    '<subfield code="c">2021</subfield></datafield>'
    '<datafield tag="300" ind1=" " ind2=" ">'
    '<subfield code="a">237 Seiten</subfield></datafield>'
    '<datafield tag="520" ind1=" " ind2=" ">'
    '<subfield code="a">Eine kurze Inhaltsangabe.</subfield></datafield>'
    '<datafield tag="650" ind1=" " ind2="7">'
    '<subfield code="a">Roman</subfield></datafield>'
    '<datafield tag="856" ind1="4" ind2="0">'
    '<subfield code="u">https://example.com/probe</subfield></datafield>'
    "</record>"
)
SRU_PROBE_MARC_IDENTIFIER = (
    '<datafield tag="020" ind1=" " ind2=" "><subfield code="a">9783161484100</subfield></datafield>'
)

#: The BnF's shape. `dc:type` and `dc:format` are its printed book gate.
SRU_PROBE_DUBLIN_CORE = (
    '<record xmlns:dc="http://purl.org/dc/elements/1.1/">'
    "<dc:title>Un livre</dc:title>"
    "<dc:creator>Muster, Anne</dc:creator>"
    "<dc:type>text</dc:type>"
    "<dc:format>200 p.</dc:format>"
    "<dc:publisher>Un editeur</dc:publisher>"
    "<dc:date>2021</dc:date>"
    "<dc:language>fre</dc:language>"
    '<dc:subject xml:lang="fre">Roman</dc:subject>'
    "{identifier}"
    "</record>"
)
SRU_PROBE_DUBLIN_CORE_IDENTIFIER = "<dc:identifier>ISBN 9783161484100</dc:identifier>"

#: The Library of Congress's shape. `typeOfResource` and the extent are its gate.
SRU_PROBE_MODS = (
    '<mods xmlns="http://www.loc.gov/mods/v3">'
    "<typeOfResource>text</typeOfResource>"
    "<titleInfo><title>A Probe</title></titleInfo>"
    "<name><namePart>Muster, Anna</namePart>"
    "<role><roleTerm>author</roleTerm></role></name>"
    "<originInfo><publisher>A Publisher</publisher>"
    "<dateIssued>2021</dateIssued></originInfo>"
    "<language><languageTerm>eng</languageTerm></language>"
    "<physicalDescription><extent>464 p.</extent></physicalDescription>"
    '<subject authority="lcsh"><topic>Fiction</topic></subject>'
    '<classification authority="ddc" edition="23">005.133</classification>'
    "<location><url>https://example.com/probe</url></location>"
    "{identifier}"
    "</mods>"
)
SRU_PROBE_MODS_IDENTIFIER = '<identifier type="isbn">9783161484100</identifier>'

#: PORBASE's shape, read through the crosswalk to MARC21.
SRU_PROBE_UNIMARC = (
    '<record xmlns="http://www.loc.gov/MARC21/slim">'
    "<leader>01533nam  2200505   4500</leader>"
    "{identifier}"
    '<datafield tag="101" ind1="0" ind2=" ">'
    '<subfield code="a">por</subfield></datafield>'
    '<datafield tag="200" ind1="1" ind2=" ">'
    '<subfield code="a">Um livro de prova</subfield></datafield>'
    '<datafield tag="210" ind1=" " ind2=" ">'
    '<subfield code="a">Lisboa</subfield>'
    '<subfield code="c">Uma editora</subfield>'
    '<subfield code="d">2021</subfield></datafield>'
    '<datafield tag="215" ind1=" " ind2=" ">'
    '<subfield code="a">237 p.</subfield></datafield>'
    '<datafield tag="700" ind1=" " ind2="1">'
    '<subfield code="a">Exemplo,</subfield>'
    '<subfield code="b">Ana</subfield></datafield>'
    "</record>"
)
SRU_PROBE_UNIMARC_IDENTIFIER = (
    '<datafield tag="010" ind1=" " ind2=" "><subfield code="a">978-3-16-148410-0</subfield></datafield>'
)

SRU_PROBE_BODIES = {
    decoders.Reader.MARC_GND: (SRU_PROBE_MARC, SRU_PROBE_MARC_IDENTIFIER),
    decoders.Reader.MARC_PLAIN: (SRU_PROBE_MARC, SRU_PROBE_MARC_IDENTIFIER),
    decoders.Reader.DUBLIN_CORE: (
        SRU_PROBE_DUBLIN_CORE,
        SRU_PROBE_DUBLIN_CORE_IDENTIFIER,
    ),
    decoders.Reader.MODS: (SRU_PROBE_MODS, SRU_PROBE_MODS_IDENTIFIER),
    decoders.Reader.UNIMARC: (SRU_PROBE_UNIMARC, SRU_PROBE_UNIMARC_IDENTIFIER),
}

#: Every seeded row that answers a title search.
#:
#: **The roster and the capability, rather than a set of dispatch table
#: names.** A table name set closes over the tables that exist today: the
#: Z39.50 transport is declared and ticketed, and the day its rows land they
#: carry a search capability and appear here, where an arm reading three named
#: tables would not see a fourth at all.
SEEDED_SEARCH_ROWS = tuple(
    target for target in targets.SEEDED.values() if target.can(Capability.ANSWERS_TITLE_SEARCH)
)

#: The seeded search rows whose answer is an element a reader here can drive.
SEEDED_ELEMENT_SEARCH_SOURCES = tuple(
    sorted((target.source for target in SEEDED_SEARCH_ROWS if target.reader in SRU_PROBE_BODIES), key=str)
)


class TestASearchRowsCoverIsDerivedFromItsOwnIsbn:
    """A reader that parses an identifier out of a record builds its cover from it.

    `metadata._PICKABLE_FIELDS` scores `isbn` and `cover_url` separately, so on
    a row one of these readers built, a single parse moves two of six terms.
    This class holds that derivation at the reader, where it is a property of
    the code rather than a sentence beside it.

    **Driven by the seeded row, not by the reader alone.** A `decoders.Decoding`
    carries three per source knobs beside the reader, and three seeded rows
    name `MARC_GND`: the OeNB and the NLG run it refusing component parts and
    reading no author identifiers, which is a configuration a decoding built
    from the reader alone never has. So each arm takes the row's own
    `Target.decoding` and asserts the row's own label came back out. Nothing in
    a cover expression reads a knob today, and that is measured here rather
    than assumed.

    **What goes past it.** An arm compares one record against the same record
    without its identifier, so it observes a cover keyed on an element those
    records carry and not one keyed on an element they do not: a cover built
    from a description was measured passing a minimal body. `SRU_PROBE_BODIES`
    therefore carries more than the minimum and `ALSO_READ` pins that. The
    residual blind spot is open by construction and **is not bounded here**,
    because an arm's job is to fail on a change rather than to quantify what it
    cannot see.

    **Asserting the cover equals the derivation of the identifier is refused**,
    and for a false refusal rather than for a miss: it would miss that same
    plant, and `covers.candidates` already builds a DNB cover URL from a German
    identifier, so an equality against one service's builder would redden a
    reader that legitimately derived through the other.

    **What this does not hold is the row that is actually scored.**
    `_merge_matches` runs before `_ranked` and Open Library leads
    `_MATCH_PRECEDENCE`, so a merged row can carry its identifier from one door
    and its cover from another and score both on two facts. The derivation here
    is the reader's. Whether the scored row double counts is a question about
    the merge, and the ordering it produces is observed by
    `TestARecordedSearchComesBackInItsPinnedOrder`, over one recorded search.
    """

    #: Fields every body above is read for, beside the identifier and the
    #: cover. Asserted on the bare row, so a body cut back to the minimum
    #: reddens an arm instead of shrinking what it can see.
    ALSO_READ = ("author", "publisher", "year", "language", "page_count")

    #: The two search doors that take no element, named because each has its
    #: own arm below rather than a record body.
    BESPOKE_SEARCH_SOURCES = frozenset({CatalogueSource.OPEN_LIBRARY, CatalogueSource.GOOGLE_BOOKS})

    GOOGLE_VOLUMES = targets.SEEDED[CatalogueSource.GOOGLE_BOOKS].base_url

    def _element_row(self, target: targets.Target, identifier: str) -> Record:
        """One row through `metadata.READERS`, the dispatch `_records` uses on
        the search path, driven by this row's own decoding."""
        body, _ = SRU_PROBE_BODIES[target.reader]
        record = metadata.READERS[target.reader](
            ElementTree.fromstring(body.format(identifier=identifier)),
            target.decoding,
        )
        assert record is not None, target.source
        return record

    async def _open_library_row(self, doc: dict[str, Any]) -> Record:
        """One row through the adapter `_FREE_SEARCHES` dispatches to, so a
        change to how it builds a cover is visible here."""
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith="https://openlibrary.org/search.json").mock(
                return_value=httpx.Response(200, json={"docs": [doc]})
            )
            rows = await metadata._open_library_search("a probe", 1)
        assert len(rows) == 1, rows
        return rows[0]

    async def _google_row(self, volume: dict[str, Any]) -> Record:
        """One row through the adapter `_METERED_SEARCHES` dispatches to.

        Through `_google_search` and not `_google_record`, so both bespoke arms
        drive the same layer as each other and as the door the dispatch names.
        """
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=self.GOOGLE_VOLUMES).mock(
                return_value=httpx.Response(200, json={"items": [{"volumeInfo": volume}]})
            )
            rows = await metadata._google_search("a probe", 1, "a-key")
        assert len(rows) == 1, rows
        return rows[0]

    def test_every_seeded_row_that_answers_a_search_is_graded_here(self):
        """A catalogue that answers a title search and is measured nowhere here.

        This is the door population. It is derived from the roster and the
        capability rather than from the dispatch tables, so a row arriving over
        a transport nothing here names still has to be placed.
        """
        graded = set(SEEDED_ELEMENT_SEARCH_SOURCES) | self.BESPOKE_SEARCH_SOURCES
        seeded = {target.source for target in SEEDED_SEARCH_ROWS}

        assert graded == seeded, sorted(graded ^ seeded, key=str)

    def test_the_three_search_dispatch_tables_hold_no_reader_this_ignores(self):
        """The reader half, because a reader can be in a table before a row names it.

        **It reads exactly `_SEARCH_READERS`, `_FREE_SEARCHES` and
        `_METERED_SEARCHES`, and it cannot see a fourth table.** That is what
        the roster arm above is for, and saying so here is what stops this one
        being read as covering every door.
        """
        dispatched = (
            set(metadata._SEARCH_READERS) | set(metadata._FREE_SEARCHES) | set(metadata._METERED_SEARCHES)
        )
        graded = set(SRU_PROBE_BODIES) | {
            decoders.Reader.OPEN_LIBRARY,
            decoders.Reader.GOOGLE_BOOKS,
        }

        assert dispatched == graded, sorted(dispatched ^ graded)

    @pytest.mark.parametrize("source", SEEDED_ELEMENT_SEARCH_SOURCES)
    def test_a_row_read_from_an_element_carries_a_cover_where_it_carries_an_isbn(
        self, source: CatalogueSource
    ):
        """One parse of the identifier moves both fields, on every row that
        reads an element."""
        target = targets.SEEDED[source]
        carried = self._element_row(target, SRU_PROBE_BODIES[target.reader][1])
        bare = self._element_row(target, "")

        # **The row's own decoding reached the reader**, rather than a default
        # built from the reader alone. The label is the one field of a
        # `Decoding` that comes back out on the record.
        assert carried.source == source.value
        assert bare.source == source.value
        # **Emptiness, and not `is None`.** `metadata.READERS` records
        # `DUBLIN_CORE_BARE` as the reader that would decode to `isbn=""`, so a
        # null check would report a promoted reader as carrying an identifier
        # it does not have.
        assert not bare.isbn, bare
        assert not bare.cover_url, bare
        assert carried.isbn
        assert carried.cover_url
        # **The body is not minimal, and the arm's reach is why.** See
        # `SRU_PROBE_BODIES`.
        assert [name for name in self.ALSO_READ if not getattr(bare, name)] == []

    @pytest.mark.asyncio
    async def test_an_open_library_row_carries_either_field_without_the_other(self):
        """Its search index answers with its own `cover_i`, which resolves for
        editions the cover service has no ISBN mapping for, so here the pair is
        two facts and the score counts nothing twice."""
        carried = await self._open_library_row({"title": "A Probe", "isbn": ["9783161484100"]})
        covered = await self._open_library_row({"title": "A Probe", "cover_i": 12345})

        assert carried.isbn
        assert not carried.cover_url
        assert covered.cover_url
        assert not covered.isbn

    @pytest.mark.asyncio
    async def test_a_google_row_carries_either_field_without_the_other(self):
        """Google supplies its own thumbnail, so the pair is two facts there too."""
        carried = await self._google_row(
            {
                "title": "A Probe",
                "industryIdentifiers": [{"type": "ISBN_13", "identifier": "9783161484100"}],
            }
        )
        covered = await self._google_row(
            {
                "title": "A Probe",
                "imageLinks": {"thumbnail": "https://books.google.com/probe.jpg"},
            }
        )

        assert carried.isbn
        assert not carried.cover_url
        assert covered.cover_url
        assert not covered.isbn


#: One title search recorded live on 2026-10-17 from every catalogue a keyless
#: install asks, at the route's default page size.
#:
#: **Each SRU envelope is cut to the records its reader turns into a row**, and
#: every kept record is the catalogue's bytes. The cut envelope was checked to
#: decode to the same rows, in the same order, as the whole one, so the cut
#: removed only records the search door refuses. Open Library's answer is whole.
SEARCH_RECORDING: Final = BACKEND / "tests" / "fixtures" / "search_zorba_the_greek_2026_10_17"


@dataclass(frozen=True)
class RecordedSearch:
    """What one `metadata.search` over `SEARCH_RECORDING` did."""

    #: What `search` returned.
    returned: list[Record]
    #: Every row `_ranked` ranked, past the cut included.
    ranked: list[Record]
    #: The merged rows `_ranked` was handed, in arrival order.
    merged: list[Record]
    #: Every source the fan out asked `_search_one` for, in call order.
    asked: tuple[CatalogueSource, ...]


class TestARecordedSearchComesBackInItsPinnedOrder:
    """The order of a whole result set, over rows the readers really produce.

    `TestRanking` compares constructed rows two at a time, and says nothing
    about what a list of real rows comes back as. The score decides membership
    as well as order: `title_search` truncates to `limit` after ranking, so a
    row demoted past the cut is absent with a 200 and no log line.

    **`ORDER` is a competition ranking, and a shared rank is a tie.** The arms
    derive each rank from `_relevance` over the rows as `_ranked` returned them
    (`_ranks`), so on a green run a rank holds exactly the rows whose
    `_relevance` is equal, and a literal declaring a tie too wide or too narrow
    is red. Inside a rank `ORDER` is in `_canonical` order, not arrival order:
    a reorder the ranking does not decide stays green, and one it does decide
    goes red.

    **Written from the implementation, so it pins what the ranking does and not
    what it should do.** A deliberate change to the ranking reddens the order
    arms, and the two that compare the whole of `ORDER` print its replacement
    body as their failure message, ready to paste. The diff of `ORDER` in that
    commit is then the measurement of what the change moved.

    **What goes past it**: a change that only reorders rows inside one rank; a
    change visible only on rows this one query does not produce; a reader that
    starts keeping records it refused, because the recording kept only the
    records that became rows that day, the ÖNB's aside (`REFUSED_WHOLE`); a
    source only the `harder` search asks, because `ORDER` is the default search
    and that search does not ask it; and Google Books, which has no recording.
    See `UNRECORDED`.
    """

    QUERY = "zorba the greek"
    #: The reader's language. The route passes the interface locale.
    LANGUAGE = "de"
    #: The route's default page size, and the one the recording asked for.
    LIMIT = 10
    #: How much of a title `ORDER` carries. Enough to tell every row in one
    #: rank from every row in another, which `test_each_label_belongs_to_one_rank`
    #: holds, because a label shared across two ranks would hide a swap of them.
    TITLE_WIDTH = 44

    #: Sources the fan out asks that have no recording, each with why.
    #:
    #: **An entry is asked and never called through**: `_search` answers it with
    #: no rows in place of `metadata._search_one`, so it sends nothing over any
    #: transport. That same answer would hide a source's rows from `ORDER`
    #: without a word, so the roster arm admits an entry only for a source a
    #: keyless install has no credential for, whatever its reason says.
    UNRECORDED: Final = {
        CatalogueSource.GOOGLE_BOOKS: (
            "needs a key and sends no request without one, so a keyless search "
            "gets no rows from it; a keyless request was refused with a 429 on "
            "the day of recording"
        ),
    }

    #: Recordings that answer no row, each with the leader/06 code a refusal
    #: of its records reads.
    #:
    #: **An entry is a refusal pinned, not a catalogue that answered nothing.**
    #: All 29 ÖNB records are film set photographs, which `marc_fields` refuses
    #: on `k` because a photograph is not a book (#593). The lift arm shows only
    #: that the recording answers rows again once these codes are allowed, not
    #: how many, so the recording is what keeps that refusal from
    #: being dropped quietly; deleting it would lose that, and the roster arm
    #: refuses to let a free source go unrecorded anyway.
    REFUSED_WHOLE: Final = {CatalogueSource.OENB: "k"}

    #: Recorded sources whose catalogue matched no record for `QUERY`, each with
    #: why. Empty today.
    #:
    #: **An entry is the catalogue's own zero, not a reader's refusal**: its
    #: recording is an SRU envelope whose `numberOfRecords` is 0, which
    #: `_the_catalogue_said_zero` reads from the bytes without a reader. A source
    #: whose records a reader refuses goes in `REFUSED_WHOLE`, and a free source
    #: cannot go in `UNRECORDED`, so without this a free source that answers
    #: nothing for this query had no passing path. A bespoke door has no such
    #: count and cannot use it.
    ANSWERED_NOTHING: Final[dict[CatalogueSource, str]] = {}

    #: The transports whose requests go through httpx, which is all `respx`
    #: serves. A recorded source on any other would open a real socket from the
    #: runner before anything here could go red. BESPOKE is here only because
    #: both bespoke doors use httpx today; a bespoke door on another client
    #: takes it out.
    MOCKED_TRANSPORTS: Final = frozenset({targets.Transport.SRU, targets.Transport.BESPOKE})

    #: `(rank, source, year, the first TITLE_WIDTH characters of the title)`,
    #: best first, as `title_search` ranked the recording. Inside a rank, in
    #: `_canonical` order.
    ORDER: Final[tuple[tuple[int, str, int | None, str], ...]] = (
        (1, "k10plus", 2023, "Zorba the Greek"),
        (2, "open_library", 1965, "Zorba the Greek"),
        (3, "open_library", 1964, "Zorba the Greek"),
        (4, "k10plus", 2019, "Zorba the Greek"),
        (5, "open_library", 1993, "Zorba the Greek"),
        (6, "open_library", 1969, "Zorba the Greek"),
        (7, "open_library+loc", 1952, "Zorba the Greek"),
        (8, "loc", 2014, "Zorba the Greek"),
        (9, "open_library", 2003, "Zorba the Greek / Grek Zorba"),
        (10, "loc", 1996, "Zorba the Greek"),
        (11, "nlg", 2016, "Zorba the Greek"),
        (12, "loc", 1953, "Zorba the Greek"),
        (13, "nlg", 1952, "Zorba the Greek"),
        (14, "k10plus", 2023, "Relay Effects"),
        (15, "k10plus", 2020, "Zorba Yunani"),
        (16, "k10plus", 2019, "Kazantzakis's Zorba the Greek"),
        (17, "open_library", 1953, "ZORBA THE GREEK. Translated by Carl Wildman."),
        (18, "dnb", 1996, "Zorbas"),
        (19, "open_library", 2015, "Zorba the Greek / Βίος Και Πολιτεία Του Αλέξ"),
        (20, "dnb", 2006, "Zorbas"),
        (21, "k10plus", 2019, "Xīlàrén zuǒ bā"),
        (22, "k10plus", 2017, "Zhorba da Greek"),
        (23, "loc+nlg", 2007, 'Apo to "Vios kai politeia tou Alexē Zormpa"'),
        (24, "nlg", 2007, "Zorba, teach me to dance"),
        (25, "nlg", 2016, "Mistress Troika, Zorba the Greek and a Molot"),
        (26, "loc", None, "Theme from Zorba the Greek and more Greek da"),
        (26, "loc", None, "Zorba the Greek and other Broadway and motio"),
        (28, "dnb", 1966, "Zorbas Tanz"),
        (29, "bnf", 1965, "Zorba le Grec [- Zorba the Greek]... . Parol"),
        (30, "k10plus", 2021, "Zorba"),
        (31, "open_library", 1964, "Zorba"),
        (32, "k10plus", 2019, "Zorba's dance"),
        (33, "dnb", 2009, "Zorba's dance"),
        (34, "loc", 1969, "Zorbá"),
        (35, "k10plus", 2022, "Zorba der Grieche"),
        (36, "k10plus", 2021, "Zūrbā-yi Yūnānī"),
        (37, "open_library", 1952, "Vios ke Politia tou Alexi Zorba"),
        (38, "k10plus", 2019, "Alexis Sorbas"),
        (39, "k10plus", 2019, "Pop for Violin - Best of"),
        (40, "dnb", 1966, "Die Strasse der hunderttausend Lichter ..."),
        (41, "dnb", 1965, "Das Leben geht weiter"),
        (41, "dnb", 1965, "Thema"),
        (43, "dnb", 1969, "Zorbaʹs Dance"),
        (44, "dnb", 1965, "(I canʹt get no) satisfaction [Satisfaction]"),
        (45, "bnf", 1965, "[Zorba le grec"),
        (46, "bnf", 1964, "Zorba le grec"),
        (47, "bnf", None, "[Zorba le Grec (Mikis Theodorakis)"),
        (48, "k10plus", 2022, "Cōrpā en̲r̲a Kirēkkan̲"),
        (49, "k10plus", 2016, "Hal Leonard mandolin fake book"),
    )

    def _recordings(self) -> dict[CatalogueSource, Path]:
        return {CatalogueSource(path.stem): path for path in SEARCH_RECORDING.iterdir()}

    def _label(self, row: Record) -> tuple[str, int | None, str]:
        return (row.source, row.year, (row.title or "")[: self.TITLE_WIDTH])

    @staticmethod
    def _canonical(entry: tuple[int, str, int | None, str]) -> tuple[int, str, int, str]:
        """The order of `ORDER` inside a rank. `-1` for a missing year because
        `None` does not compare with an int."""
        rank, source, year, title = entry
        return (rank, source, -1 if year is None else year, title)

    def _ranks(self, rows: list[Record]) -> tuple[tuple[int, str, int | None, str], ...]:
        """`rows`, in the order given, written as `ORDER` spells them.

        **Each rank is derived from `_relevance`, not read from `ORDER`**: a row
        takes the position of the first row in its run of equal `_relevance`.
        That is what holds the tie claim in the class docstring, and what makes
        the failure message a replacement literal rather than a list of
        positions to rebuild by hand.
        """
        terms = metadata._search_terms(self.QUERY)
        scores = [metadata._relevance(row, terms, self.LANGUAGE) for row in rows]
        entries = []
        rank = 0
        for position, (score, row) in enumerate(zip(scores, rows, strict=True)):
            if position == 0 or score != scores[position - 1]:
                rank = position + 1
            entries.append((rank, *self._label(row)))
        return tuple(sorted(entries, key=self._canonical))

    @staticmethod
    def _as_literal(entries: tuple[tuple[int, str, int | None, str], ...]) -> str:
        """The failure message: `entries` as the body of `ORDER`, to paste."""
        return "\n".join(["the ranking now gives ORDER as:", *(f"        {e!r}," for e in entries)])

    async def _search(self, monkeypatch: pytest.MonkeyPatch) -> RecordedSearch:
        """`metadata.search` over the recording.

        **Through `search` and not `_ranked` alone**, so the readers, the merge
        and the truncation that ship are the ones under test. `_ranked` is
        wrapped rather than replaced, which is how the rows past the cut are
        seen at all. `assert_all_called` because a recording nobody asks for
        would leave its rows out of the order without a word.

        **`_search_one` is wrapped too, and calls through only for a source
        with a recording.** That is the seam the fan out asks every source
        through, so an `UNRECORDED` source sends nothing, over any transport,
        and a recorded one whose door `respx` cannot serve fails before its
        door is called rather than after it has reached the network.
        """
        recordings = self._recordings()
        seen: dict[str, list[Record]] = {}
        asked: list[CatalogueSource] = []
        real_ranked = metadata._ranked
        real_search_one = metadata._search_one

        def ranked(matches: list[Record], terms: list[str], prefer_language: str | None) -> list[Record]:
            seen["merged"] = list(matches)
            seen["ranked"] = real_ranked(matches, terms, prefer_language)
            return seen["ranked"]

        async def search_one(
            target: targets.Target,
            query: str,
            limit: int,
            api_key: str,
            *,
            credential: fetch.Credential | None,
        ) -> list[Record]:
            # A search asks the seeded roster alone, so the cast is the roster's.
            asked.append(CatalogueSource(target.source.value))
            if target.source not in recordings:
                return []
            if target.transport not in self.MOCKED_TRANSPORTS:
                pytest.fail(
                    f"{target.source} is recorded, and its {target.transport} door "
                    "would reach the network: respx serves httpx only"
                )
            return await real_search_one(target, query, limit, api_key, credential=credential)

        monkeypatch.setattr(metadata, "_ranked", ranked)
        monkeypatch.setattr(metadata, "_search_one", search_one)
        with respx.mock(assert_all_called=True) as mock:
            for source, path in recordings.items():
                body = path.read_text(encoding="utf-8")
                kind = "text/xml" if path.suffix == ".xml" else "application/json"
                mock.get(url__startswith=targets.SEEDED[source].base_url).mock(
                    return_value=httpx.Response(200, text=body, headers={"content-type": kind})
                )
            returned = await search(self.QUERY, limit=self.LIMIT, prefer_language=self.LANGUAGE)
        return RecordedSearch(returned, seen["ranked"], seen["merged"], tuple(asked))

    def test_every_search_source_is_recorded_or_says_why_not(self):
        """Derived from `ALL_SOURCES.searched`, the roster the fan out iterates,
        so a source added to the search is red here until somebody records it
        or says why not.

        **The one reason an entry may give is that a keyless install has no
        credential to ask with**, which is `NEEDS_A_KEY - SHIPS_A_CREDENTIAL` on
        the rows. An entry is never called through, so without this a free
        source written into `UNRECORDED` with any reason has no rows in `ORDER`
        and every arm green, while a real search returns its rows.
        """
        recorded = set(self._recordings())
        searched = set(ALL_SOURCES.searched)
        keyless_cannot_ask = sources.NEEDS_A_KEY - sources.SHIPS_A_CREDENTIAL

        assert not recorded & set(self.UNRECORDED)
        assert recorded | set(self.UNRECORDED) == searched, sorted(
            (recorded | set(self.UNRECORDED)) ^ searched
        )
        assert sorted(set(self.UNRECORDED) - keyless_cannot_ask) == []

    async def test_only_a_recorded_source_is_called_through(self, monkeypatch: pytest.MonkeyPatch):
        """The fan out asks the whole roster once each, and the sources whose
        door really ran are exactly the recorded ones."""
        searched = await self._search(monkeypatch)
        recorded = set(self._recordings())

        assert sorted(searched.asked) == sorted(ALL_SOURCES.searched)
        assert {source for source in searched.asked if source in recorded} == recorded

    @staticmethod
    def _the_catalogue_said_zero(path: Path) -> bool:
        """Whether the recording at `path` is an SRU envelope counting no
        record and carrying no diagnostic. Read by local name, so SRU 1.x and
        2.0 both answer. Any diagnostic refuses, fatal or not: a fatal one
        usually comes with a zero count, and without the second check a source
        that errored would pass as one that matched nothing."""
        if path.suffix != ".xml":
            return False
        names = [
            (element.tag.rpartition("}")[2], element.text)
            for element in ElementTree.fromstring(path.read_bytes()).iter()
        ]
        counts = [text for name, text in names if name == "numberOfRecords"]
        return counts == ["0"] and all(name != "diagnostics" for name, _ in names)

    def test_every_recording_has_a_row_in_the_order(self):
        """A recording whose catalogue answers nothing pins nothing about it,
        unless `REFUSED_WHOLE` or `ANSWERED_NOTHING` names it, and then it must
        answer nothing."""
        answering = {part for entry in self.ORDER for part in entry[1].split("+")}

        assert not set(self.REFUSED_WHOLE) & set(self.ANSWERED_NOTHING)
        assert {source for source in self._recordings() if source.value not in answering} == set(
            self.REFUSED_WHOLE
        ) | set(self.ANSWERED_NOTHING)

    def test_a_source_that_answered_nothing_says_so_in_its_own_envelope(self):
        recordings = self._recordings()

        assert [s for s in self.ANSWERED_NOTHING if not self._the_catalogue_said_zero(recordings[s])] == []

    @pytest.mark.parametrize(
        ("body", "zero"),
        [
            (
                '<searchRetrieveResponse xmlns="http://www.loc.gov/zing/srw/"><numberOfRecords>0'
                "</numberOfRecords></searchRetrieveResponse>",
                True,
            ),
            ("<searchRetrieveResponse><numberOfRecords>0</numberOfRecords></searchRetrieveResponse>", True),
            ("<searchRetrieveResponse><numberOfRecords>3</numberOfRecords></searchRetrieveResponse>", False),
            ("<searchRetrieveResponse/>", False),
            (
                "<searchRetrieveResponse><numberOfRecords>0</numberOfRecords>"
                "<diagnostics><diagnostic/></diagnostics></searchRetrieveResponse>",
                False,
            ),
        ],
    )
    def test_only_an_envelope_counting_no_record_reads_as_zero(self, tmp_path: Path, body: str, zero: bool):
        """A recording refused by a reader still counts its records, so it
        cannot pass for a catalogue that matched nothing."""
        path = tmp_path / "source.xml"
        path.write_text(body, encoding="utf-8")

        assert self._the_catalogue_said_zero(path) is zero

    def test_a_recording_refused_whole_is_not_a_zero(self):
        recordings = self._recordings()

        assert [s for s in self.REFUSED_WHOLE if self._the_catalogue_said_zero(recordings[s])] == []

    async def test_a_recording_refused_whole_answers_once_its_code_is_lifted(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        """The entry's code is the reason it answers nothing. Without this a
        reader that stopped parsing the ÖNB would answer nothing too, and the
        entry would hide it."""
        lifted = set(self.REFUSED_WHOLE.values())
        monkeypatch.setattr(
            marc_fields,
            "_NOT_A_BOOK_RECORD_TYPES",
            marc_fields._NOT_A_BOOK_RECORD_TYPES - lifted,
        )
        merged = (await self._search(monkeypatch)).merged
        answering = {part for row in merged for part in row.source.split("+")}

        assert {source.value for source in self.REFUSED_WHOLE} - answering == set()

    def test_each_label_belongs_to_one_rank(self):
        ranks: dict[tuple[str, int | None, str], set[int]] = {}
        for rank, source, year, title in self.ORDER:
            ranks.setdefault((source, year, title), set()).add(rank)

        assert {label: found for label, found in ranks.items() if len(found) > 1} == {}

    async def test_a_recorded_search_ranks_every_row_into_its_pinned_rank(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        ranked = self._ranks((await self._search(monkeypatch)).ranked)

        assert ranked == self.ORDER, self._as_literal(ranked)

    async def test_the_order_is_the_rankings_and_not_the_order_rows_arrived_in(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        """The same rows handed over reversed land in the same ranks.

        **This is the arm that sees arrival order decide a rank.** A sort that
        stops honouring part of `_relevance` settles what it ignores by arrival
        order, which can happen to match `ORDER` in one direction and cannot in
        both.
        """
        merged = (await self._search(monkeypatch)).merged
        reversed_rows = self._ranks(
            metadata._ranked(merged[::-1], metadata._search_terms(self.QUERY), self.LANGUAGE)
        )

        assert reversed_rows == self.ORDER, self._as_literal(reversed_rows)

    async def test_a_search_returns_the_head_of_the_order(self, monkeypatch: pytest.MonkeyPatch):
        """The cut falls between two ranks, so which rows are returned is the
        ranking's decision and not the catalogues' order."""
        returned = (await self._search(monkeypatch)).returned

        assert self.ORDER[self.LIMIT][0] == self.LIMIT + 1
        assert self._ranks(returned) == self.ORDER[: self.LIMIT]


class TestAHostileSourceCostsItsOwnRows:
    """One source misbehaving must not take `GET /api/books/search` down.

    Seven are asked at once through `_within_deadline`, whose `task.result()`
    re-raises whatever a source raised. Eight of the thirteen `try` blocks that
    wrap a call into `fetch` catch `(httpx.HTTPError, ElementTree.ParseError)`
    and nothing else, so anything outside that pair becomes a 500 for the whole
    search rather than a missing tier.
    """

    #: An extent whose page count is too long for CPython to turn into an int.
    #:
    #: `int()` refuses a string of more than `sys.get_int_max_str_digits()`
    #: digits, 4,300 by default, and raises **`ValueError`**, which is neither
    #: `httpx.HTTPError` nor `ElementTree.ParseError`. Every MARC source runs its
    #: `300 $a` through `bibliographic.pages_from_extent`, so one poisoned record 500s the
    #: whole request for all of them.
    #:
    #: **The response cap cannot reach this.** The poisoned envelope is 4,870
    #: bytes without an ISBN and 4,964 with one, 0.23% of
    #: `fetch.MAX_RESPONSE_BYTES` either way. More usefully, it is **larger than
    #: the smallest honest response this source sends**, an ÖNB lookup floor of
    #: 4,585 bytes measured over 50 live lookups, so no cap that still admits a
    #: real lookup could refuse it. It is a parser bound, not a transport one.
    POISONED_EXTENT = "9" * 4301 + " Seiten"

    def _poisoned_marc(self, isbn: str = "") -> str:
        """One MARC record whose only fault is an unparsable extent.

        **`isbn` is not decoration.** The lookup path drops any record whose own
        020 does not carry the ISBN asked for, so a poisoned record without one
        never reaches the parser and a test using it passes for the wrong
        reason. This one did, on the first attempt.
        """
        isbn_field = (
            f'<datafield tag="020" ind1=" " ind2=" "><subfield code="a">{isbn}</subfield></datafield>'
            if isbn
            else ""
        )
        return _oenb_envelope(
            '<record xmlns="http://www.loc.gov/MARC21/slim">'
            "<leader>01533nam a2200505 c 4500</leader>"
            f"{isbn_field}"
            '<datafield tag="245" ind1="1" ind2="0">'
            '<subfield code="a">Poisoned</subfield></datafield>'
            '<datafield tag="300" ind1=" " ind2=" ">'
            f'<subfield code="a">{self.POISONED_EXTENT}</subfield></datafield>'
            "</record>"
        )

    @pytest.mark.asyncio
    async def test_an_unparsable_page_count_is_not_a_500(self):
        """A 4,870 byte record must cost its own row, not the whole search.

        The Library of Congress is reached over **plaintext HTTP**, so this
        needs no compromised catalogue: it is the same on-path attacker
        `fetch.RedirectedOffHost` exists for, and the same one the test above
        records. User story 6 asks for exactly this.
        """
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            silence_other_lookup_catalogues(mock, K10PLUS, DNB, OENB)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_EMPTY))
            mock.get(url__startswith="https://openlibrary.org/search.json").mock(
                return_value=httpx.Response(200, json={"docs": []})
            )
            mock.get(url__startswith="https://catalogue.bnf.fr").mock(return_value=httpx.Response(500))
            mock.get(url__startswith="http://lx2.loc.gov").mock(return_value=httpx.Response(500))
            oenb = mock.get(url__startswith=OENB).mock(return_value=_xml(self._poisoned_marc()))
            rows = await search("poisoned")

        assert oenb.called
        # **The row survives, and that is the right answer rather than a
        # concession.** Only the extent was unusable, so only the page count is
        # lost: the record still names a book somebody may want. Dropping the
        # row would let one bad subfield cost a real search result.
        assert [row.title for row in rows] == ["Poisoned"]
        assert rows[0].page_count is None

    @pytest.mark.asyncio
    async def test_an_unparsable_page_count_does_not_500_a_lookup(self):
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            silence_other_lookup_catalogues(mock, DNB, K10PLUS, OENB)
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_EMPTY))
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            mock.get(url__startswith=OENB).mock(return_value=_xml(self._poisoned_marc("9783700316206")))
            mock.get(url__startswith=OPEN_LIBRARY).mock(return_value=httpx.Response(404))
            mock.get(url__startswith=GOOGLE_BOOKS).mock(return_value=httpx.Response(200, json={"items": []}))
            result = await lookup("9783700316206")

        assert result.outcome is Outcome.FOUND
        assert result.record is not None
        assert result.record.page_count is None

    @pytest.mark.asyncio
    async def test_a_redirect_naming_an_unusable_host_is_not_a_500(self):
        """The one that got through, and it needed no compromised catalogue.

        httpx builds the redirect request inside `send()` even with
        `follow_redirects=False`, so `URL.host` calls `idna.decode` before the
        hop guard runs. `idna.IDNAError` is a `UnicodeError`, so
        `location: http://xn--a.gov/x` came out of the Library of Congress title search as a bare
        `ValueError`. Plain ASCII on the wire, and the Library of Congress is
        the one source reached over plaintext HTTP.
        """
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            silence_other_lookup_catalogues(mock, K10PLUS, DNB)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_EMPTY))
            mock.get(url__startswith="https://openlibrary.org/search.json").mock(
                return_value=httpx.Response(200, json={"docs": []})
            )
            mock.get(url__startswith="https://catalogue.bnf.fr").mock(return_value=httpx.Response(500))
            loc = mock.get(url__startswith="http://lx2.loc.gov").mock(
                return_value=httpx.Response(302, headers={"location": "http://xn--a.gov/x"})
            )
            rows = await search("anything at all")

        assert loc.called
        assert rows == []


class TestSearchDeadline:
    """Every search source is asked at once, so the slowest one sets the wall clock.

    The default fan out is the roster minus `sources.SLOW_SEARCHES`, so its width
    is read off those two sets and never stated here.
    """

    @pytest.mark.asyncio
    async def test_a_slow_catalogue_is_dropped_rather_than_waited_for(self):
        """The deadline is the argument, and this passes its own.

        It used to monkeypatch `metadata.SEARCH_DEADLINE_SECONDS` and call this
        with one argument, which pinned the constant rather than the mechanism.
        Now that there are two deadlines the mechanism is the thing worth
        pinning, and which constant a caller hands it belongs at the caller.
        """

        async def quick() -> list[Record]:
            return [Record(title="Fast")]

        # **0.5s and not 5s, and that is the difference between a test and a
        # decoration.** Against a `_within_deadline` that ignored its argument
        # and used the 4.0s constant, a 5s sleeper is still pending at 4.0s and
        # is cancelled, so the assertion below held, the bug passed, and the run
        # cost 4.0s. It was written that way and a critic caught it. Half a
        # second is past this call's own deadline and well inside any constant
        # the module carries, so only a call that honours the argument passes.
        async def slow() -> list[Record]:
            await asyncio.sleep(0.5)
            return [Record(title="Slow")]

        results = await metadata._within_deadline([quick(), slow()], 0.05)

        assert results == [[Record(title="Fast")]]

    def test_the_budget_reaches_the_wait_and_not_only_the_call(self, monkeypatch):
        """Every other arm reads the budget at the call boundary.

        `TestSearchingHarder` spies on `_within_deadline` itself, so it records
        the value handed in and any scaling applied inside the function is
        behind its instrument. Measured: a timeout divided by a hundred inside
        the fan out passes that class. So the value is read here at the only
        place that consumes it; the slow ÖNB test's virtual clock sees the
        same mutant as an early return.

        **It reads what reached the wait and never a literal**, which is the
        false refusal half: an arm written against the module constant would
        redden on every test that patches it, the slow ÖNB one included.

        **One source is still pending when the budget runs out, and without it
        this arm is blind.** The fan out reaches a second wait only inside its
        `if pending:` branch, so a roster that all answers at once leaves that
        branch unrun and the sequence compared below can never hold more than
        one element. Measured: a second wait on the pending set, which in
        production turns the 4.0s deadline into 8.0s, is green against a roster
        with nothing pending and red against this one.

        **Named and refused.** This cannot see a mutant that hands the wait a
        correct timeout and then defeats the deadline without calling the wait
        again: not cancelling what came back pending, or dropping the split.
        Those are other arms' subjects and nothing here reaches them.

        **The cost is that the deadline's mechanism is pinned**, so moving the
        fan out to a different timeout primitive reddens this while nothing is
        broken. That is acceptable because `_within_deadline`'s own docstring
        commits to this mechanism in writing, so the red reads as "update both"
        rather than as a false alarm. **The cleanup's primitive is not pinned
        and must not be**, which is why the spy below records only a wait
        carrying a timeout: see the comment there.

        **The residue that leaves.** A second wait added with **no** timeout is
        invisible here, because it never enters the sequence. What it costs is
        latency, which the virtual clock's reading in
        `TestTheAustrianNationalLibrarySearch` holds and this arm does not.
        """
        seen: list[object] = []
        real = asyncio.wait

        async def spy(tasks, **kwargs):
            # Only a wait that was handed a timeout, which is what this arm is
            # about. Recording every wait pins the **cleanup's** primitive as
            # well: with something pending, `asyncio.wait(pending)` in place of
            # the fan out's gather is a legitimate refactor and would redden
            # here, and nothing in the tree commits to a primitive for the
            # cleanup the way `_within_deadline`'s docstring does for the
            # deadline.
            if "timeout" in kwargs:
                seen.append(kwargs["timeout"])
            return await real(tasks, **kwargs)

        monkeypatch.setattr(asyncio, "wait", spy)

        budget = 0.25

        async def quick() -> list[Record]:
            return [Record(title="Fast")]

        async def pending_at_the_budget() -> list[Record]:
            # Still unanswered when the budget runs out, so the fan out has
            # something to cancel and every path after the wait runs. Delete it
            # and a wait added in that branch is invisible here.
            #
            # **Finite, and not an `Event` that never fires.** Under the mutant
            # this arm exists to catch, the budget dropped, a source that never
            # answers makes the fan out wait for ever: measured, that plant hung
            # the run and was killed with no test report, which is no verdict at
            # all. Four times the budget is past it by more than any scheduling
            # noise and still returns.
            await asyncio.sleep(budget * 4)
            return []

        # On `VirtualClock`, so the pending source is still pending at the budget however
        # loaded the node: on the wall clock a stalled loop could find both done at once.
        asyncio.run(
            metadata._within_deadline([quick(), pending_at_the_budget()], budget),
            loop_factory=VirtualClock().loop,
        )

        assert seen == [budget], (
            f"the wait was given {seen} against a budget of {budget}: a timeout "
            "scaled or dropped inside the fan out is invisible to a spy on the call"
        )

    @pytest.mark.asyncio
    async def test_everything_that_answers_in_time_is_kept_in_order(self):
        async def first() -> list[Record]:
            return [Record(title="One")]

        async def second() -> list[Record]:
            await asyncio.sleep(0.01)
            return [Record(title="Two")]

        # Order matters downstream: the merge reads source precedence from the
        # order rows arrive in, and `asyncio.wait` returns an unordered set.
        results = await metadata._within_deadline([first(), second()], metadata.SEARCH_DEADLINE_SECONDS)

        assert results == [[Record(title="One")], [Record(title="Two")]]


#: A Library of Congress title search as the catalogue answered it, twenty MODS
#: records, recorded 2026-10-10. The widest page `xml_parse.MAX_NAMES` is
#: measured against, because MODS does not repeat its names from record to
#: record as MARC does.
LOC_SEARCH_PAGE: Final = BACKEND / "tests" / "fixtures" / "loc_mods_search.xml"


class TestALibraryOfCongressSearchPageIsReadWhole:
    @pytest.mark.asyncio
    async def test_a_recorded_page_answers_every_row_an_unbounded_parse_does(self):
        """A bound on distinct names set under what this page uses refuses it,
        and the search door turns that refusal into no rows at all."""
        page = LOC_SEARCH_PAGE.read_text(encoding="utf-8")
        target = targets.SEEDED[CatalogueSource.LOC]
        limit = 20
        # `MAX_NAMES` is measured on this page, so it must be the page the door
        # asks for. Without this, raising the cap leaves the bound unmeasured.
        assert page.count("<mods ") == target.search_records(limit), (
            "LoC search_cap no longer matches the recorded page: record a page "
            "of the new size and count its names against xml_parse.MAX_NAMES"
        )
        unbounded = metadata._SEARCH_READERS[target.reader](ElementTree.fromstring(page), target.decoding)
        assert unbounded
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith="http://lx2.loc.gov").mock(return_value=_xml(page))
            rows = await metadata._search_one(target, "war and peace", limit, "", credential=None)

        assert [row.title for row in rows] == [row.title for row in unbounded]


class TestLibraryOfCongressClassifications:
    """The one source that returns two schemes for one book.

    `<classification authority="lcc">QA76.73.P98 V53 2021</classification>`
    beside `authority="ddc"`, measured against the live endpoint on 2026-08-23.
    That pair is why the store carries a scheme column rather than a Dewey
    column.
    """

    MODS = (
        '<mods xmlns="http://www.loc.gov/mods/v3">'
        "<typeOfResource>text</typeOfResource>"
        "<titleInfo><title>Clean Code</title></titleInfo>"
        "<physicalDescription><extent>464 p.</extent></physicalDescription>"
        '<classification authority="lcc">QA76.73.P98 V53 2021</classification>'
        '<classification authority="ddc" edition="23">005.133</classification>'
        '<classification authority="rvk">ST 250</classification>'
        "</mods>"
    )

    def _classifications(self, mods: str | None = None) -> tuple[Heading, ...]:
        parsed = _loc_record(ElementTree.fromstring(mods or self.MODS), source="loc")
        assert parsed is not None
        return parsed.headings

    def test_both_schemes_are_kept(self):
        assert self._classifications() == (
            Heading(ClassificationScheme.LCC, "QA76.73.P98 V53 2021"),
            Heading(ClassificationScheme.DDC, "005.133"),
        )

    def test_a_dewey_number_goes_through_the_same_normaliser(self):
        """MODS carries the prime too, so the LoC path must not be the one
        source that stores a spelling the others normalise away."""
        mods = self.MODS.replace(
            '<classification authority="ddc" edition="23">005.133</classification>',
            '<classification authority="ddc" edition="23">005.13/3</classification>',
        )
        parsed = _loc_record(ElementTree.fromstring(mods), source="loc")
        assert parsed is not None
        numbers = [entry.number for entry in parsed.headings if entry.scheme is ClassificationScheme.DDC]

        assert numbers == ["005.133"]

    def test_a_dewey_number_the_normaliser_refuses_is_dropped(self):
        mods = self.MODS.replace(">005.133<", ">[Fic]<")

        assert self._classifications(mods) == (Heading(ClassificationScheme.LCC, "QA76.73.P98 V53 2021"),)

    def test_an_authority_with_no_reading_here_is_dropped(self):
        """RVK is a German shelving scheme this app has no mapping for, and a
        number nothing can read is a string pretending to be a citation."""
        schemes = {entry.scheme for entry in self._classifications()}

        assert ClassificationScheme.DDC in schemes
        assert "rvk" not in schemes


class TestALibraryOfCongressRecordIsReadOrRefusedByItsOwnFields:
    MODS = (
        '<mods xmlns="http://www.loc.gov/mods/v3">'
        "<typeOfResource>text</typeOfResource>"
        "<titleInfo><title>Clean Code</title></titleInfo>"
        '<name type="personal"><namePart>Martin, Robert C.</namePart>'
        "<role><roleTerm>author</roleTerm></role></name>"
        "<physicalDescription><extent>464 p.</extent></physicalDescription>"
        "</mods>"
    )

    def _read(self, mods: str) -> Record | None:
        return _loc_record(ElementTree.fromstring(mods), source="loc")

    def test_an_online_extent_is_not_a_book(self):
        online = self.MODS.replace("464 p.", "1 online resource (464 pages)")
        assert self._read(online) is None

    def test_a_title_naming_a_volume_slot_is_no_title(self):
        assert self._read(self.MODS.replace("Clean Code", "Band 2")) is None

    def test_a_translator_credited_beside_the_author_changes_nothing(self):
        translated = self.MODS.replace(
            "<physicalDescription>",
            '<name type="personal"><namePart>Rodriguez, Ana</namePart>'
            "<role><roleTerm>translator</roleTerm></role></name><physicalDescription>",
        )
        alone = self._read(self.MODS)
        assert alone is not None
        assert alone.author
        with_translator = self._read(translated)
        assert with_translator is not None
        assert with_translator.author == alone.author

    def test_a_name_credited_as_creator_is_an_author(self):
        creator = self.MODS.replace("<roleTerm>author</roleTerm>", "<roleTerm>creator</roleTerm>")
        read = self._read(creator)
        assert read is not None
        assert read.author

    def test_an_elided_leading_article_joins_the_title_without_a_space(self):
        elided = self.MODS.replace(
            "<title>Clean Code</title>", "<nonSort>L'</nonSort><title>étranger</title>"
        )
        whole = self.MODS.replace("<title>Clean Code</title>", "<nonSort>The </nonSort><title>Hobbit</title>")
        read_elided, read_whole = self._read(elided), self._read(whole)
        assert read_elided is not None
        assert read_whole is not None
        assert (read_elided.title, read_whole.title) == ("L'étranger", "The Hobbit")

    def test_a_language_code_padded_with_whitespace_still_maps(self):
        padded = self.MODS.replace(
            "<physicalDescription>",
            "<language><languageTerm> fre </languageTerm></language><physicalDescription>",
        )
        read = self._read(padded)
        assert read is not None
        assert read.language == "fr"


class TestLibraryOfCongressSubjectHeadings:
    """LCSH out of the record the search path already fetches.

    A parser extension rather than a source: `<subject authority="lcsh">` sits
    beside the `<classification>` elements the class above reads, in the same
    MODS document, so it costs no request. Measured over 900 live records on
    2026-08-24: 769 of them carry at least one, 1,559 headings in all.
    """

    MODS = (
        '<mods xmlns="http://www.loc.gov/mods/v3">'
        "<typeOfResource>text</typeOfResource>"
        "<titleInfo><title>Clean Code</title></titleInfo>"
        "<physicalDescription><extent>464 p.</extent></physicalDescription>"
        '<classification authority="lcc">QA76.73.P98 V53 2021</classification>'
        '<classification authority="ddc" edition="23">005.133</classification>'
        '<subject authority="lcsh"><topic>Computer programming</topic></subject>'
        '<subject authority="lcsh"><topic>Computer software</topic>'
        "<topic>Development</topic></subject>"
        '<subject authority="rvm"><topic>Genie logiciel</topic></subject>'
        "</mods>"
    )

    def _classifications(self, mods: str | None = None) -> tuple[Heading, ...]:
        parsed = _loc_record(ElementTree.fromstring(mods or self.MODS), source="loc")
        assert parsed is not None
        return parsed.headings

    def _lcsh(self, mods: str | None = None) -> list[str]:
        return [
            str(entry.number)
            for entry in self._classifications(mods)
            if entry.scheme is ClassificationScheme.LCSH
        ]

    def test_a_heading_becomes_a_row_under_its_own_scheme(self):
        assert Heading(ClassificationScheme.LCSH, "Computer programming") in self._classifications()

    def test_a_subdivided_heading_is_one_row_and_not_two(self):
        """`Computer software` alone is a different heading with a different
        set of books under it, so the subdivisions belong in the string."""
        assert "Computer software -- Development" in self._lcsh()
        assert "Computer software" not in self._lcsh()

    def test_the_heading_is_the_number_and_no_caption_is_stored(self):
        """The record supplies no identifier, so the string is the access
        point. Writing it into `label` as well would store one fact twice."""
        rows = [entry for entry in self._classifications() if entry.scheme is ClassificationScheme.LCSH]

        assert rows
        assert all(entry.label is None for entry in rows)

    def test_a_vocabulary_this_app_has_no_reading_for_is_dropped(self):
        """The Library of Congress mixes 23 authority values into one record.
        `rvm` is the French one; `fast` and `lcshac` are separate authority
        files whose headings are not LCSH's, so folding them in would make the
        scheme name a lie."""
        crowded = self.MODS.replace(
            "</mods>",
            '<subject authority="fast"><topic>Software engineering</topic></subject>'
            '<subject authority="lcshac"><topic>Computers</topic></subject>'
            "</mods>",
        )

        assert self._lcsh(crowded) == self._lcsh()

    def test_a_subject_with_no_authority_at_all_is_dropped(self):
        """289 of 2,280 live `<subject>` elements name no authority. A heading
        whose vocabulary is unstated cannot be matched against another
        catalogue, which is the only thing this store is for."""
        anonymous = self.MODS.replace("</mods>", "<subject><topic>Uncontrolled</topic></subject></mods>")

        assert self._lcsh(anonymous) == self._lcsh()

    def test_a_work_named_as_a_subject_reads_its_nested_title(self):
        """`<titleInfo>` nests a `<title>` rather than carrying text, which is
        one of the two nested shapes. 21 of 1,559 live headings are it."""
        about_a_work = self.MODS.replace(
            "</mods>",
            '<subject authority="lcsh"><titleInfo>'
            "<title>Microsoft Windows (Computer file)</title>"
            "</titleInfo></subject></mods>",
        )

        assert "Microsoft Windows (Computer file)" in self._lcsh(about_a_work)

    def test_a_person_named_as_a_subject_keeps_their_name(self):
        """`<name>` nests one to four `<namePart>` elements, and reading it as
        empty does not drop the heading, it shortens it: `Catholic Church --
        History` would arrive as `History`, which asserts a different thing
        about the book. 116 of 1,559 live LCSH elements are that shape."""
        about_a_person = self.MODS.replace(
            "</mods>",
            '<subject authority="lcsh"><name type="personal">'
            "<namePart>S\u00fcssheim, Karl,</namePart>"
            '<namePart type="date">1878-1947</namePart></name>'
            "<topic>Sources</topic></subject></mods>",
        )

        assert "S\u00fcssheim, Karl, 1878-1947 -- Sources" in self._lcsh(about_a_person)

    def test_a_subject_element_with_no_text_yields_no_row(self):
        empty = self.MODS.replace("</mods>", '<subject authority="lcsh"><topic>  </topic></subject></mods>')

        assert self._lcsh(empty) == self._lcsh()

    def test_a_subject_heading_is_never_read_as_a_dewey_number(self):
        """`ddc.parse_heading` accepts any three digit token, so a heading that
        opens with one would be stored as a Dewey number and would suggest a
        curated tag from it. The guard is structural: `<classification>` is
        the only element handed to `ddc`, and this path does not import it."""
        numeric = self.MODS.replace(
            "<topic>Computer programming</topic>",
            "<topic>004 Jahre Bauhaus</topic>",
        )
        dewey = [
            entry.number
            for entry in self._classifications(numeric)
            if entry.scheme is ClassificationScheme.DDC
        ]

        assert dewey == ["005.133"]
        assert "004 Jahre Bauhaus" in self._lcsh(numeric)

    def test_the_shelf_classifications_come_before_the_subject_headings(self):
        """Which is load bearing rather than tidy. `Record.match_headings`
        slices this list to eight and `routers/books._headings` applies
        `_SCHEME_ORDER` only afterwards, so on the search path a record's own
        order is the only thing keeping its Dewey number. One live record
        carries 14 LCSH headings against at most two classifications."""
        crowded = self.MODS.replace(
            "</mods>",
            "".join(
                f'<subject authority="lcsh"><topic>Thema {index}</topic></subject>' for index in range(14)
            )
            + "</mods>",
        )
        record = Record(source="loc", title="x", headings=self._classifications(crowded))
        schemes = [entry.scheme for entry in record.match_headings()]

        assert schemes[:2] == [ClassificationScheme.LCC, ClassificationScheme.DDC]
        assert ClassificationScheme.LCSH in schemes


# ── Open Library, deepened ────────────────────────────────────────────────────
#
# Open Library is the only source here that clusters printings under a work,
# and the only one whose subjects are a folksonomy rather than a vocabulary.
# Both facts are load bearing and both are pinned below.

OL_ISBN = "https://openlibrary.org/isbn/"
OL_WORKS = "https://openlibrary.org/works/"
OL_AUTHORS = "https://openlibrary.org/authors/"

#: One edition record, in the shape the live endpoint returns.
OL_EDITION = {
    "title": "Introduction to Algorithms",
    "publishers": ["MIT Press"],
    "publish_date": "2009",
    "number_of_pages": 1292,
    "languages": [{"key": "/languages/eng"}],
    "works": [{"key": "/works/OL4781294W"}],
    "authors": [{"key": "/authors/OL23919A"}],
    "dewey_decimal_class": ["005.1"],
    # Four spellings of one call number, which is what a live record carries.
    "lc_classifications": [
        "QA76.6 .I5858 2009",
        "QA76.6.I5858 2009",
        "QA76.6 .C662 2009",
    ],
}

OL_WORK = {
    "title": "Introduction to Algorithms",
    "subjects": ["Computer algorithms", "Algorithms", "open_syllabus_project"],
    "authors": [{"author": {"key": "/authors/OL23919A"}}],
}


class TestWhatEachReaderCanSupply:
    """#134 is bounded by the formats, and the bound is worth pinning.

    Two of the six shapes carry no stamp at all and one carries only half, so a
    subject with a null vocabulary is the ordinary case rather than a gap in a
    parser. Measured 2026-08-31 against the live endpoints: the BnF's 153
    `dc:subject` elements in 200 records carry `xml:lang` and nothing else, the
    NKP's 17 in 5 carry no attribute at all, and MODS names an authority on 399
    of 432 while carrying `valueURI` on **0**.
    """

    def test_mods_supplies_the_vocabulary_and_never_an_identifier(self):
        mods = ElementTree.fromstring(
            '<mods xmlns="http://www.loc.gov/mods/v3">'
            '<subject authority="lcsh"><topic>Computer programming</topic></subject>'
            "</mods>"
        )

        assert _loc_subjects(mods) == (Subject("Computer programming", "lcsh"),)

    def test_an_authority_this_app_has_no_reading_for_is_still_a_subject(self):
        """`_loc_subject_headings` drops everything but `lcsh`, because a
        `classifications` row needs a scheme from a closed set. A subject has no
        such requirement, and dropping `fast` here would throw away a heading
        the record gave us for nothing."""
        mods = ElementTree.fromstring(
            '<mods xmlns="http://www.loc.gov/mods/v3">'
            '<subject authority="fast"><topic>Software engineering</topic></subject>'
            "</mods>"
        )

        assert _loc_subjects(mods) == (Subject("Software engineering", "fast"),)

    def test_a_mods_subject_naming_no_authority_leaves_the_vocabulary_null(self):
        """33 of 432 live elements, and null is the honest answer."""
        mods = ElementTree.fromstring(
            '<mods xmlns="http://www.loc.gov/mods/v3"><subject><topic>Uncontrolled</topic></subject></mods>'
        )

        assert _loc_subjects(mods) == (Subject("Uncontrolled", None),)

    def test_a_mods_authority_is_lower_cased(self):
        mods = ElementTree.fromstring(
            '<mods xmlns="http://www.loc.gov/mods/v3">'
            '<subject authority="LCSH"><topic>Programming</topic></subject></mods>'
        )

        assert _loc_subjects(mods) == (Subject("Programming", "lcsh"),)

    def test_an_empty_mods_topic_is_not_a_subject(self):
        mods = ElementTree.fromstring(
            '<mods xmlns="http://www.loc.gov/mods/v3">'
            '<subject authority="lcsh"><topic>  </topic></subject></mods>'
        )

        assert _loc_subjects(mods) == ()

    def test_the_subdivisions_stay_separate_words_here(self):
        """`_loc_subject_headings` joins them into the authorised heading,
        because that is what LCSH files a book under. A subject feeds a tag
        guess and a `categories` string, where the parts are the useful shape,
        and that is what this reader did before #134."""
        mods = ElementTree.fromstring(
            '<mods xmlns="http://www.loc.gov/mods/v3">'
            '<subject authority="lcsh"><topic>Computer software</topic>'
            "<topic>Development</topic></subject></mods>"
        )

        assert _loc_subjects(mods) == (
            Subject("Computer software", "lcsh"),
            Subject("Development", "lcsh"),
        )

    def test_dublin_core_supplies_neither_half(self):
        """Both dialects, in one test, because it is the format and not the
        catalogue: the BnF's is namespaced and the NKP's is not."""
        bnf = metadata._bnf_record(
            ElementTree.fromstring(
                '<record xmlns:dc="http://purl.org/dc/elements/1.1/">'
                "<dc:title>Un livre</dc:title>"
                "<dc:type>text</dc:type>"
                "<dc:format>200 p.</dc:format>"
                '<dc:subject xml:lang="fre">Roman francais</dc:subject>'
                "</record>"
            ),
            source="bnf",
        )

        nkp = metadata._nkp_record(
            ElementTree.fromstring(
                "<dc-record><title>Kniha</title><type>text</type>"
                "<format>200 s.</format><subject>Roman</subject></dc-record>"
            ),
            "9788072033034",
            source="nkp",
        )

        assert bnf is not None
        assert bnf.subjects == (Subject("Roman francais", None, None),)
        assert nkp is not None
        assert nkp.subjects == (Subject("Roman", None, None),)

    def test_k10plus_reads_the_same_two_subfields(self):
        """3 of 133 live `650` fields carry either, and both are read anyway:
        a reader that is correct only while a catalogue's habits hold is the
        thing #134 exists to stop."""
        record = metadata._k10plus_record(
            Fields(
                _marc_element(
                    '<datafield tag="650" ind1=" " ind2="7">'
                    '<subfield code="a">Psychology</subfield>'
                    '<subfield code="0">(OCoLC)fst01081447</subfield>'
                    '<subfield code="2">DLC</subfield></datafield>'
                )
            )
        )

        assert record.subjects == (Subject("Psychology", "dlc", "(OCoLC)fst01081447"),)

    def test_a_k10plus_subdivision_shares_the_fields_one_vocabulary(self):
        """`$x` subdivides the `$a` above it rather than being a heading of its
        own, so the joined string takes the field's one `$2`."""
        record = metadata._k10plus_record(
            Fields(
                _marc_element(
                    '<datafield tag="650" ind1=" " ind2="7">'
                    '<subfield code="a">Frankreich</subfield>'
                    '<subfield code="x">Geschichte</subfield>'
                    '<subfield code="2">gnd</subfield></datafield>'
                )
            )
        )

        assert record.subjects == (Subject("Frankreich Geschichte", "gnd", None),)


OL_AUTHOR = {"name": "Thomas H. Cormen"}


def _ol_edition(**overrides: object) -> dict[str, object]:
    return {**OL_EDITION, **overrides}


def _open_library_routes(mock: respx.Router, **parts: httpx.Response) -> None:
    """Register one route per Open Library path shape.

    One catch-all would answer the edition, the work and the author with the
    same body, which is exactly the confusion these tests exist to rule out.
    """
    mock.get(url__startswith=OL_ISBN).mock(return_value=parts.get("edition", httpx.Response(404)))
    mock.get(url__startswith=OL_AUTHORS).mock(return_value=parts.get("author", httpx.Response(404)))
    mock.get(url__startswith=OL_WORKS).mock(return_value=parts.get("work", httpx.Response(404)))


class TestMergingTwoSearchRows:
    """`_merge_matches` when one row has headings and the other does not."""

    def test_two_answers_differing_by_a_leading_article_are_one_row(self):
        """The picker got looser when it took `identity.printing_key`.

        Its former key stripped no article, so `The Hobbit` and `Hobbit` were two
        rows. Written down as an arm because the module that owns the key names
        this site as one where looser is the dangerous direction, and a
        loosening nothing asserts is one the next reader tightens back by
        accident. What bounds it is that the year still discriminates and that
        merging fills gaps rather than overwriting.
        """
        leading = Record(source="bnf", title="The Hobbit", author="Tolkien", year=1937)
        following = Record(source="loc", title="Hobbit", author="Tolkien", year=1937, publisher="Allen")

        merged = metadata._merge_matches([leading, following])

        assert len(merged) == 1
        assert merged[0].publisher == "Allen"

    def test_two_printings_of_one_work_stay_two_rows(self):
        """The bound on the arm above, so it cannot read as a general fold."""
        leading = Record(source="bnf", title="The Hobbit", author="Tolkien", year=1937)
        following = Record(source="loc", title="Hobbit", author="Tolkien", year=1966)

        assert len(metadata._merge_matches([leading, following])) == 2

    def test_a_populated_list_beats_an_empty_one(self):
        """The regression this was written for, measured live before fixing.

        Every scalar a catalogue omits arrives as None, so "fill where the value
        `is None`" was the whole rule until the classifications became the one
        list valued key a match carried. A source that found nothing wrote `[]`,
        which is not None, so it beat a populated list from the next source.
        Over 30 live title searches, 6 of the 10 merged rows whose Library of
        Congress half carried LCSH lost every heading, and in 6 of 6 the leading
        row's list was empty. `Record.filled_from` now tests the collections and
        the scalars separately, so the two cannot be confused again.
        """
        leading = Record(source="bnf", title="Les Miserables")
        following = Record(
            source="loc",
            title="Les Miserables",
            headings=(Heading(ClassificationScheme.LCSH, "France -- History"),),
        )

        merged = metadata._merge_matches([leading, following])

        assert len(merged) == 1
        assert merged[0].headings == (Heading(ClassificationScheme.LCSH, "France -- History"),)

    def test_a_zero_is_a_value_and_not_an_absence(self):
        """A scalar is tested with `is None`, pinned.

        Falsiness would reclassify a `series_index` of 0.0 and any empty string
        from present to absent, and the next source would overwrite them.

        This was asserted on a `page_count` of 0 until 2026-09-03, when
        `catalogue._NUMBER_RANGES` began clearing a number outside the range
        the request bodies already carry, which puts 0 and a `year` of 0 out of
        reach of this rule. `series_index` is bounded at 0 inclusive, so it is
        the scalar that still arrives here falsy.
        """
        leading = Record(source="bnf", title="A pamphlet", series_index=0.0)
        following = Record(source="loc", title="A pamphlet", series_index=4.0)

        merged = metadata._merge_matches([leading, following])

        assert merged[0].series_index == 0.0

    def test_a_populated_list_is_not_replaced_by_a_later_one(self):
        """Only absence is filled. Unioning two populated lists is the lookup
        path's rule and deliberately not this one: a search row is bounded at
        `MAX_CLASSIFICATIONS_PER_BOOK` before it becomes a `BookMatch`, so
        unioning two full rows would cost the row rather than the heading.
        """
        leading = Record(
            source="open_library",
            title="Les Miserables",
            headings=(Heading(ClassificationScheme.DDC, "843.7"),),
        )
        following = Record(
            source="loc",
            title="Les Miserables",
            headings=(Heading(ClassificationScheme.LCSH, "France -- History"),),
        )

        merged = metadata._merge_matches([leading, following])

        assert merged[0].headings == (Heading(ClassificationScheme.DDC, "843.7"),)


class TestTheOpenLibraryLookup:
    """What the edition record, the work record and the author call each add."""

    @staticmethod
    async def _lookup(mock: respx.Router) -> metadata.Lookup:
        return await metadata._open_library(ENGLISH_ISBN)

    @pytest.mark.asyncio
    async def test_an_edition_that_cannot_be_reached_logs_the_failure_as_an_event(self, caplog):
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=OL_ISBN).mock(side_effect=httpx.ConnectError("no route"))
            await self._lookup(mock)

        failed = [
            record.fields
            for record in caplog.records
            if getattr(record, "event", None) == "catalogue.lookup_failed"
        ]
        assert failed == [
            {"source": "open_library", "isbn": ENGLISH_ISBN, "protocol": "json", "replied": False}
        ]

    @pytest.mark.asyncio
    async def test_an_edition_refused_with_a_server_error_is_unavailable_rather_than_a_miss(self):
        with respx.mock(assert_all_called=False) as mock:
            _open_library_routes(mock, edition=httpx.Response(503))
            result = await self._lookup(mock)

        assert result.outcome is metadata.Outcome.UNAVAILABLE

    @pytest.mark.asyncio
    async def test_the_work_record_supplies_the_subjects_the_edition_lacks(self):
        """Measured over nine live editions: two carried subjects, seven did not
        while their work did. Reading only the edition is why Open Library used
        to contribute nothing to the tag suggestion."""
        with respx.mock(assert_all_called=False) as mock:
            _open_library_routes(
                mock,
                edition=httpx.Response(200, json=_ol_edition()),
                work=httpx.Response(200, json=OL_WORK),
                author=httpx.Response(200, json=OL_AUTHOR),
            )
            result = await self._lookup(mock)

        assert result.found
        assert result.record is not None
        assert result.record.subject_labels == [
            "Computer algorithms",
            "Algorithms",
            "open_syllabus_project",
        ]

    @pytest.mark.asyncio
    async def test_a_subject_list_is_bounded(self):
        """A live work carries up to 137 subjects, and every one of them is
        another chance to pre-select a tag nobody meant."""
        crowded = {"subjects": [f"subject {index}" for index in range(50)]}
        with respx.mock(assert_all_called=False) as mock:
            _open_library_routes(
                mock,
                edition=httpx.Response(200, json=_ol_edition()),
                work=httpx.Response(200, json=crowded),
                author=httpx.Response(200, json=OL_AUTHOR),
            )
            result = await self._lookup(mock)

        assert result.record is not None
        assert len(result.record.subjects) == metadata._OPEN_LIBRARY_MAX_SUBJECTS

    @pytest.mark.asyncio
    async def test_the_editions_own_subjects_come_first(self):
        """The printing's cataloguer beats the work's crowd where both spoke."""
        with respx.mock(assert_all_called=False) as mock:
            _open_library_routes(
                mock,
                edition=httpx.Response(200, json=_ol_edition(subjects=["Set theory"])),
                work=httpx.Response(200, json=OL_WORK),
                author=httpx.Response(200, json=OL_AUTHOR),
            )
            result = await self._lookup(mock)

        assert result.record is not None
        assert result.record.subject_labels[0] == "Set theory"

    @pytest.mark.asyncio
    async def test_a_subject_is_never_a_classification(self):
        """The decision this round turned on. Open Library subjects are
        uncontrolled strings (`open_syllabus_project`, `fiction classics`), and
        §30i's rule for the store is an assertion from a published scheme."""
        with respx.mock(assert_all_called=False) as mock:
            _open_library_routes(
                mock,
                edition=httpx.Response(
                    200,
                    json=_ol_edition(dewey_decimal_class=None, lc_classifications=None),
                ),
                work=httpx.Response(200, json=OL_WORK),
                author=httpx.Response(200, json=OL_AUTHOR),
            )
            result = await self._lookup(mock)

        assert result.record is not None
        assert result.record.subjects
        assert result.record.headings == ()

    @pytest.mark.asyncio
    async def test_a_dewey_number_and_one_call_number_become_classifications(self):
        """The controlled half, and only the first LC value: the repeats are one
        call number written several ways, not several assertions."""
        with respx.mock(assert_all_called=False) as mock:
            _open_library_routes(
                mock,
                edition=httpx.Response(200, json=_ol_edition()),
                work=httpx.Response(200, json=OL_WORK),
                author=httpx.Response(200, json=OL_AUTHOR),
            )
            result = await self._lookup(mock)

        assert result.record is not None
        assert result.record.headings == (
            Heading(ClassificationScheme.DDC, "005.1"),
            Heading(ClassificationScheme.LCC, "QA76.6 .I5858 2009"),
        )

    @pytest.mark.asyncio
    async def test_a_dewey_value_that_is_not_a_number_is_dropped(self):
        """Through `ddc.parse_heading` like every other source path."""
        with respx.mock(assert_all_called=False) as mock:
            _open_library_routes(
                mock,
                edition=httpx.Response(
                    200,
                    json=_ol_edition(dewey_decimal_class=["[Fic]"], lc_classifications=None),
                ),
                work=httpx.Response(200, json=OL_WORK),
                author=httpx.Response(200, json=OL_AUTHOR),
            )
            result = await self._lookup(mock)

        assert result.record is not None
        assert result.record.headings == ()

    @pytest.mark.asyncio
    async def test_the_work_supplies_the_author_the_edition_does_not_credit(self):
        """Measured over five live lookups: four credited nobody on the edition
        and every one of the four credited somebody on the work."""
        with respx.mock(assert_all_called=False) as mock:
            _open_library_routes(
                mock,
                edition=httpx.Response(200, json=_ol_edition(authors=None)),
                work=httpx.Response(200, json=OL_WORK),
                author=httpx.Response(200, json=OL_AUTHOR),
            )
            result = await self._lookup(mock)

        assert result.record is not None
        assert result.record.author == "Thomas H. Cormen"

    @pytest.mark.asyncio
    async def test_the_page_count_and_the_language_are_read(self):
        """Both were missing entirely until this round, so a fallback lookup
        answered without two of the seven fields `Record.completeness`
        scores."""
        with respx.mock(assert_all_called=False) as mock:
            _open_library_routes(
                mock,
                edition=httpx.Response(200, json=_ol_edition()),
                work=httpx.Response(200, json=OL_WORK),
                author=httpx.Response(200, json=OL_AUTHOR),
            )
            result = await self._lookup(mock)

        assert result.record is not None
        assert result.record.page_count == 1292
        assert result.record.language == "en"

    @pytest.mark.asyncio
    async def test_a_key_that_is_not_open_librarys_is_never_fetched(self):
        """A key out of a third party response goes into a URL, and
        `@example.com/` moves the host rather than the path. The request that
        would make is ours, from our network position.

        **The author key here is `/authors/OL1A@example.com/`, deliberately.** A
        bare `@example.com/` is refused by `match`, `search` and `fullmatch`
        alike, so a regression from `fullmatch` to one of the other two would
        reopen the hole with this test still green. Only `fullmatch` refuses a
        key that *starts* with a valid one.
        """
        with respx.mock(assert_all_called=False) as mock:
            _open_library_routes(
                mock,
                edition=httpx.Response(
                    200,
                    json=_ol_edition(
                        authors=[{"key": "/authors/OL1A@example.com/"}],
                        works=[{"key": "/works/OL1W/../../evil"}],
                    ),
                ),
            )
            elsewhere = mock.get(url__startswith="https://example.com").mock(
                return_value=httpx.Response(200, json={"name": "Nobody"})
            )
            result = await self._lookup(mock)

        assert result.record is not None
        assert result.record.author is None
        assert not elsewhere.called

    @pytest.mark.asyncio
    async def test_a_work_refusing_with_a_status_costs_the_subjects_only(self):
        """A failure in either extra call costs that field, not the record."""
        with respx.mock(assert_all_called=False) as mock:
            _open_library_routes(
                mock,
                edition=httpx.Response(200, json=_ol_edition()),
                work=httpx.Response(500),
                author=httpx.Response(200, json=OL_AUTHOR),
            )
            result = await self._lookup(mock)

        assert result.found
        assert result.record is not None
        assert result.record.title == "Introduction to Algorithms"
        assert result.record.subjects == ()

    @pytest.mark.asyncio
    async def test_a_work_timing_out_costs_the_subjects_only(self):
        """The half a 500 does not reach, and the one that mattered.

        All three requests used to share one `try`, so a timeout on the work
        fetch discarded an edition record that had already answered 200, and
        `_remember` cached that miss for `_MISS_TTL_SECONDS`: one blip made the
        ISBN uncatalogueable for five minutes. A stubbed 500 is the one failure
        the code always handled, so it passed while this did not.
        """
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=OL_ISBN).mock(return_value=httpx.Response(200, json=_ol_edition()))
            mock.get(url__startswith=OL_AUTHORS).mock(return_value=httpx.Response(200, json=OL_AUTHOR))
            mock.get(url__startswith=OL_WORKS).mock(side_effect=httpx.ReadTimeout("too slow"))
            result = await self._lookup(mock)

        assert result.found
        assert result.record is not None
        assert result.record.title == "Introduction to Algorithms"
        assert result.record.subjects == ()

    @pytest.mark.asyncio
    async def test_an_author_timing_out_costs_the_author_only(self):
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=OL_ISBN).mock(return_value=httpx.Response(200, json=_ol_edition()))
            mock.get(url__startswith=OL_WORKS).mock(return_value=httpx.Response(200, json=OL_WORK))
            mock.get(url__startswith=OL_AUTHORS).mock(side_effect=httpx.ReadTimeout("too slow"))
            result = await self._lookup(mock)

        assert result.found
        assert result.record is not None
        assert result.record.author is None
        assert result.record.subjects

    @pytest.mark.asyncio
    async def test_a_body_that_is_valid_json_but_not_an_object_is_not_a_500(self):
        """`[]` and `null` parse cleanly and then raise `AttributeError` on
        `.get`, which is a `ValueError` in no `except` clause on this path. A
        CDN error page served as `application/json` is enough to reach it."""
        with respx.mock(assert_all_called=False) as mock:
            _open_library_routes(
                mock,
                edition=httpx.Response(200, json=["not", "a", "record"]),
            )
            result = await self._lookup(mock)

        assert not result.found
        # `UNAVAILABLE`, not `NOT_FOUND`: a fault at the other end is not an
        # absence, and the two send the reader to different actions.
        assert result.outcome is Outcome.UNAVAILABLE

    @pytest.mark.asyncio
    async def test_a_work_body_that_is_not_an_object_costs_the_subjects_only(self):
        with respx.mock(assert_all_called=False) as mock:
            _open_library_routes(
                mock,
                edition=httpx.Response(200, json=_ol_edition()),
                work=httpx.Response(200, json=["nope"]),
                author=httpx.Response(200, json=OL_AUTHOR),
            )
            result = await self._lookup(mock)

        assert result.found
        assert result.record is not None
        assert result.record.subjects == ()

    @pytest.mark.asyncio
    async def test_a_page_count_no_book_could_have_is_dropped(self):
        """`BookLookup.page_count` is unbounded and `PUT /{id}/refresh` writes
        it straight onto a column with no CHECK: `10**19` raises
        `OverflowError` on the commit, and 100,001 upward stores silently past
        the app's own ceiling. Open Library is a wiki and this field is
        editable by any account."""
        with respx.mock(assert_all_called=False) as mock:
            _open_library_routes(
                mock,
                edition=httpx.Response(200, json=_ol_edition(number_of_pages=10**19)),
                work=httpx.Response(200, json=OL_WORK),
                author=httpx.Response(200, json=OL_AUTHOR),
            )
            result = await self._lookup(mock)

        assert result.record is not None
        assert result.record.page_count is None


class TestAMalformedOpenLibraryFieldCostsThatFieldAlone:
    """Open Library is a wiki, so any account can write any shape into a field."""

    @staticmethod
    async def _record(
        edition: dict[str, object] | None = None,
        work: object = OL_WORK,
        author: httpx.Response | None = None,
    ) -> Record:
        with respx.mock(assert_all_called=False) as mock:
            _open_library_routes(
                mock,
                edition=httpx.Response(200, json=_ol_edition(**(edition or {}))),
                work=httpx.Response(200, json=work),
                author=author or httpx.Response(200, json=OL_AUTHOR),
            )
            result = await metadata._open_library(ENGLISH_ISBN)
        assert result.record is not None
        return result.record

    @pytest.mark.asyncio
    async def test_a_subject_written_as_an_object_contributes_its_name(self):
        record = await self._record(
            work={"subjects": [{"name": "Algorithms"}, {"name": "  "}, {"key": "x"}, 5]}
        )
        assert record.subject_labels == ["Algorithms"]

    @pytest.mark.asyncio
    async def test_a_subject_field_written_as_one_string_contributes_nothing(self):
        record = await self._record(work={"subjects": "Algorithms"})
        assert record.subject_labels == []

    @pytest.mark.asyncio
    async def test_a_dewey_entry_that_is_not_text_is_skipped(self):
        record = await self._record({"dewey_decimal_class": [5, "005.1"], "lc_classifications": None})
        assert record.headings == (Heading(ClassificationScheme.DDC, "005.1"),)

    @pytest.mark.asyncio
    async def test_a_call_number_that_is_not_text_is_not_stored(self):
        record = await self._record({"dewey_decimal_class": None, "lc_classifications": [{"a": 1}]})
        assert record.headings == ()

    @pytest.mark.asyncio
    async def test_a_language_entry_with_no_key_is_no_language(self):
        record = await self._record({"languages": [{"code": "eng"}]})
        assert record.language is None

    @pytest.mark.asyncio
    async def test_an_author_record_refused_with_a_status_costs_the_author_only(self):
        record = await self._record(author=httpx.Response(503))
        assert record.author is None
        assert record.title == "Introduction to Algorithms"


#: An editions listing, in the shape `/works/{key}/editions.json` returns.
OL_EDITIONS = {
    "size": 3,
    "entries": [
        {
            "title": "Introduction to Algorithms",
            "publishers": ["MIT Press"],
            "publish_date": "2009",
            "number_of_pages": 1320,
            "languages": [{"key": "/languages/eng"}],
            "isbn_13": ["9780262270830"],
            "authors": [{"key": "/authors/OL23919A"}],
            "covers": [12345],
            "dewey_decimal_class": ["005.1"],
        },
        {
            "title": "Algorithmen: Eine Einfuehrung",
            "publishers": ["Oldenbourg"],
            "publish_date": "2010",
            "languages": [{"key": "/languages/ger"}],
            "isbn_13": ["9783486590029"],
        },
        {
            "title": "Introduction to Algorithms",
            "publish_date": "1990",
        },
    ],
}


class TestTheEditionCluster:
    """`thingISBN` clustering, without LibraryThing's terms attached."""

    @staticmethod
    def _routes(mock: respx.Router, listing: object = OL_EDITIONS) -> None:
        mock.get(url__startswith=OL_ISBN).mock(return_value=httpx.Response(200, json=_ol_edition()))
        mock.get(url__regex=r"https://openlibrary\.org/works/[^/]+/editions\.json.*").mock(
            return_value=httpx.Response(200, json=listing)
        )
        mock.get(url__startswith=OL_AUTHORS).mock(return_value=httpx.Response(200, json=OL_AUTHOR))

    @pytest.mark.asyncio
    async def test_the_cluster_answers_with_the_other_printings(self):
        with respx.mock(assert_all_called=False) as mock:
            self._routes(mock)
            rows = await editions(ENGLISH_ISBN, 5)

        assert [row.isbn for row in rows] == [
            "9780262270830",
            "9783486590029",
            None,
        ]

    @pytest.mark.asyncio
    async def test_the_most_complete_printing_leads(self):
        """`Record.completeness`, the same score `_merge` uses to choose
        between printings: a row with a publisher, a year and a page count is
        one somebody can recognise their copy from."""
        with respx.mock(assert_all_called=False) as mock:
            self._routes(mock)
            rows = await editions(ENGLISH_ISBN, 5)

        assert rows[0].page_count == 1320
        assert rows[-1].publisher is None

    @pytest.mark.asyncio
    async def test_a_printing_in_another_language_is_not_a_candidate(self):
        """A work spans translations. An English printing of a German book is
        the same work and cannot fill in that copy's publisher or page count."""
        with respx.mock(assert_all_called=False) as mock:
            self._routes(mock)
            rows = await editions(ENGLISH_ISBN, 5, prefer_language="de")

        assert [row.isbn for row in rows] == ["9783486590029", None]

    @pytest.mark.asyncio
    async def test_a_printing_declaring_the_wanted_language_leads(self):
        """The blocking defect of this round, and a filter alone did not fix it.

        22% to 33% of live entries declare no language, so a cluster whose
        foreign printings are unlabelled passed the filter whole and filled
        every row: King's *Es* (`9783453435773`) showed Turkish, Spanish,
        English and French, while the one printing declaring `ger` ranked fifth
        and was never shown. The language match is the first term of the sort,
        ahead of completeness, which is what puts it back on the page.
        """
        listing = {
            "size": 2,
            "entries": [
                # More complete, and unlabelled: it wins on completeness alone.
                {
                    "title": "Es, Turkish printing",
                    "publishers": ["Altin Kitaplar"],
                    "publish_date": "2019",
                    "number_of_pages": 900,
                    "isbn_13": ["9789751027788"],
                },
                {
                    "title": "Es",
                    "publish_date": "1988",
                    "languages": [{"key": "/languages/ger"}],
                },
            ],
        }
        with respx.mock(assert_all_called=False) as mock:
            self._routes(mock, listing)
            rows = await editions(ENGLISH_ISBN, 5, prefer_language="de")

        assert [row.title for row in rows] == ["Es", "Es, Turkish printing"]

    @pytest.mark.asyncio
    async def test_a_printing_declaring_no_language_survives_the_filter(self):
        """110 of 129 live entries declare one, and both German printings in
        the Der Zinker cluster are among the 19 that do not."""
        with respx.mock(assert_all_called=False) as mock:
            self._routes(mock)
            rows = await editions(ENGLISH_ISBN, 5, prefer_language="fr")

        assert [row.title for row in rows] == ["Introduction to Algorithms"]
        assert rows[0].language is None

    @pytest.mark.asyncio
    async def test_one_author_request_serves_every_row(self):
        """A cluster names its authors by key and the keys repeat, so resolving
        each row's own would be one request per row."""
        with respx.mock(assert_all_called=False) as mock:
            self._routes(mock)
            author = mock.get(url__startswith=OL_AUTHORS).mock(
                return_value=httpx.Response(200, json=OL_AUTHOR)
            )
            rows = await editions(ENGLISH_ISBN, 5)

        assert author.call_count == 1
        assert rows[0].author == "Thomas H. Cormen"

    @pytest.mark.asyncio
    async def test_a_repeated_author_key_spends_one_of_the_three_lookups(self):
        """The cap counts distinct keys, so a key named twice leaves room for a third author."""
        listing = {
            "size": 4,
            "entries": [
                {"title": title, "authors": [{"key": f"/authors/{key}"}]}
                for title, key in (
                    ("First", "OL1A"),
                    ("Second", "OL1A"),
                    ("Third", "OL2A"),
                    ("Fourth", "OL3A"),
                )
            ],
        }

        def _author(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200, json={"name": request.url.path.rsplit("/", 1)[-1].removesuffix(".json")}
            )

        with respx.mock(assert_all_called=False) as mock:
            self._routes(mock, listing)
            mock.get(url__startswith=OL_AUTHORS).mock(side_effect=_author)
            rows = await editions(ENGLISH_ISBN, 5)

        assert {row.title: row.author for row in rows} == {
            "First": "OL1A",
            "Second": "OL1A",
            "Third": "OL2A",
            "Fourth": "OL3A",
        }

    @pytest.mark.asyncio
    async def test_a_printing_with_a_cover_id_and_an_isbn_takes_the_cover_by_id(self):
        """The cover id resolves for printings whose ISBN the cover service does not know."""
        with respx.mock(assert_all_called=False) as mock:
            self._routes(mock)
            rows = await editions(ENGLISH_ISBN, 5)

        assert rows[0].isbn == "9780262270830"
        assert rows[0].cover_url == covers.open_library_id_url(12345)

    @pytest.mark.asyncio
    async def test_a_classification_on_a_sibling_printing_is_carried(self):
        """24 of 129 live entries carry a Dewey number, and a picked one is
        applied to the book by `POST /{id}/enrich/apply`."""
        with respx.mock(assert_all_called=False) as mock:
            self._routes(mock)
            rows = await editions(ENGLISH_ISBN, 5)

        assert rows[0].headings == (Heading(ClassificationScheme.DDC, "005.1"),)

    @pytest.mark.asyncio
    async def test_an_isbn_that_is_not_one_asks_nothing(self):
        with respx.mock(assert_all_called=False) as mock:
            edition = mock.get(url__startswith=OL_ISBN).mock(
                return_value=httpx.Response(200, json=_ol_edition())
            )
            rows = await editions("not-an-isbn", 5)

        assert rows == []
        assert not edition.called

    @pytest.mark.asyncio
    async def test_a_listing_that_is_not_an_object_costs_no_rows(self):
        """From `editions` an `AttributeError` escapes `_work_cluster`, which
        catches `TimeoutError` only, and then `candidates`' bare `gather`, so it
        answers 500 for the whole page rather than losing the cluster."""
        with respx.mock(assert_all_called=False) as mock:
            self._routes(mock, ["not", "a", "listing"])
            rows = await editions(ENGLISH_ISBN, 5)

        assert rows == []

    @pytest.mark.asyncio
    async def test_an_edition_body_that_is_not_an_object_costs_no_rows(self):
        with respx.mock(assert_all_called=False) as mock:
            self._routes(mock)
            mock.get(url__startswith=OL_ISBN).mock(return_value=httpx.Response(200, json="just a string"))
            rows = await editions(ENGLISH_ISBN, 5)

        assert rows == []

    @pytest.mark.asyncio
    async def test_a_book_open_library_does_not_hold_costs_no_rows(self):
        """Open Library returns 404 for a good deal of German publishing,
        including round 2's own reference record."""
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=OL_ISBN).mock(return_value=httpx.Response(404))
            rows = await editions(GERMAN_ISBN, 5)

        assert rows == []


class TestAFailingPartOfTheClusterCostsItsOwnRows:
    """Each request behind a cluster can fail on its own, and costs what it carried."""

    @pytest.mark.asyncio
    async def test_a_listing_refused_with_a_status_is_no_cluster(self):
        with respx.mock(assert_all_called=False) as mock:
            TestTheEditionCluster._routes(mock)
            mock.get(url__regex=r"https://openlibrary\.org/works/[^/]+/editions\.json.*").mock(
                return_value=httpx.Response(503)
            )
            assert await editions(ENGLISH_ISBN, 5) == []

    @pytest.mark.asyncio
    async def test_a_listing_that_cannot_be_reached_is_no_cluster(self):
        with respx.mock(assert_all_called=False) as mock:
            TestTheEditionCluster._routes(mock)
            mock.get(url__regex=r"https://openlibrary\.org/works/[^/]+/editions\.json.*").mock(
                side_effect=httpx.ConnectError("refused")
            )
            assert await editions(ENGLISH_ISBN, 5) == []

    @pytest.mark.asyncio
    async def test_an_entry_that_is_not_an_object_is_passed_over(self):
        entries = OL_EDITIONS["entries"]
        assert isinstance(entries, list)
        listing = {**OL_EDITIONS, "entries": ["nope", *entries]}
        with respx.mock(assert_all_called=False) as mock:
            TestTheEditionCluster._routes(mock, listing)
            rows = await editions(ENGLISH_ISBN, 5)

        assert [row.isbn for row in rows] == ["9780262270830", "9783486590029", None]

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "answer",
        [
            pytest.param(httpx.Response(503), id="a status"),
            pytest.param(httpx.ConnectError("refused"), id="no answer"),
            pytest.param(httpx.Response(200, json={}), id="no name"),
        ],
    )
    async def test_an_author_lookup_that_fails_costs_that_name_and_not_the_cluster(self, answer):
        with respx.mock(assert_all_called=False) as mock:
            TestTheEditionCluster._routes(mock)
            route = mock.get(url__startswith=OL_AUTHORS)
            if isinstance(answer, Exception):
                route.mock(side_effect=answer)
            else:
                route.mock(return_value=answer)
            rows = await editions(ENGLISH_ISBN, 5)

        assert [row.isbn for row in rows] == ["9780262270830", "9783486590029", None]
        assert rows[0].author is None


class TestTheCandidates:
    """The cluster and the search, and the rule between them."""

    @staticmethod
    def _routes(mock: respx.Router) -> None:
        TestTheEditionCluster._routes(mock)
        mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
        mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_EMPTY))
        mock.get(url__startswith="https://openlibrary.org/search.json").mock(
            return_value=httpx.Response(200, json={"docs": []})
        )
        mock.get(url__startswith="https://catalogue.bnf.fr").mock(return_value=httpx.Response(500))
        mock.get(url__startswith="http://lx2.loc.gov").mock(return_value=httpx.Response(500))
        silence_other_lookup_catalogues(mock, K10PLUS, DNB)

    @pytest.mark.asyncio
    async def test_the_cluster_leads(self):
        with respx.mock(assert_all_called=False) as mock:
            self._routes(mock)
            rows = await candidates("Introduction to Algorithms", isbn=ENGLISH_ISBN, limit=5)

        assert rows[0].isbn == "9780262270830"

    @pytest.mark.asyncio
    async def test_the_cluster_never_takes_the_whole_page(self):
        """A work merged wrongly must not be the entire answer: the search row
        underneath it is the way out."""
        crowded = {
            "size": 9,
            "entries": [
                {"title": f"Printing {index}", "publish_date": str(2000 + index)} for index in range(9)
            ],
        }
        with respx.mock(assert_all_called=False) as mock:
            self._routes(mock)
            mock.get(url__regex=r"https://openlibrary\.org/works/[^/]+/editions\.json.*").mock(
                return_value=httpx.Response(200, json=crowded)
            )
            rows = await candidates("Introduction to Algorithms", isbn=ENGLISH_ISBN, limit=5)

        assert len(rows) == 4

    @pytest.mark.asyncio
    async def test_a_search_row_sharing_a_title_and_an_author_is_still_a_row(self):
        """The bug a live run found. `identity.work_key` is title plus author,
        and every row on this page shares both by construction, so deduplicating
        on it collapsed a five row answer to one. Two printings of one book are
        exactly what this endpoint exists to show."""
        with respx.mock(assert_all_called=False) as mock:
            self._routes(mock)
            mock.get(url__startswith="https://openlibrary.org/search.json").mock(
                return_value=httpx.Response(
                    200,
                    json={
                        "docs": [
                            {
                                "title": "Introduction to Algorithms",
                                "author_name": ["Thomas H. Cormen"],
                                "isbn": ["9780262046305"],
                            }
                        ]
                    },
                )
            )
            rows = await candidates("Introduction to Algorithms", isbn=ENGLISH_ISBN, limit=5)

        assert rows[0].title == rows[-1].title
        assert "9780262046305" in [row.isbn for row in rows]

    @pytest.mark.asyncio
    async def test_a_search_row_repeating_a_cluster_isbn_is_dropped(self):
        with respx.mock(assert_all_called=False) as mock:
            self._routes(mock)
            mock.get(url__startswith="https://openlibrary.org/search.json").mock(
                return_value=httpx.Response(
                    200,
                    json={
                        "docs": [
                            {
                                "title": "Introduction to Algorithms",
                                "author_name": ["Thomas H. Cormen"],
                                "isbn": ["9780262270830"],
                            }
                        ]
                    },
                )
            )
            rows = await candidates("Introduction to Algorithms", isbn=ENGLISH_ISBN, limit=5)

        assert [row.isbn for row in rows].count("9780262270830") == 1

    @pytest.mark.asyncio
    async def test_a_search_row_with_no_isbn_is_always_kept(self):
        with respx.mock(assert_all_called=False) as mock:
            self._routes(mock)
            mock.get(url__startswith="https://openlibrary.org/search.json").mock(
                return_value=httpx.Response(
                    200,
                    json={
                        "docs": [{"title": "Introduction to Algorithms", "author_name": ["Thomas H. Cormen"]}]
                    },
                )
            )
            rows = await candidates("Introduction to Algorithms", isbn=ENGLISH_ISBN, limit=5)

        # One from the cluster, its 1990 printing, and one from the search.
        assert [row.isbn for row in rows].count(None) == 2

    @pytest.mark.asyncio
    async def test_a_book_with_no_isbn_still_gets_the_search(self):
        with respx.mock(assert_all_called=False) as mock:
            self._routes(mock)
            mock.get(url__startswith="https://openlibrary.org/search.json").mock(
                return_value=httpx.Response(
                    200,
                    json={"docs": [{"title": "Introduction to Algorithms", "isbn": ["9780262046305"]}]},
                )
            )
            rows = await candidates("Introduction to Algorithms", isbn=None, limit=5)

        assert [row.isbn for row in rows] == ["9780262046305"]

    @pytest.mark.asyncio
    async def test_a_slow_cluster_costs_its_rows_and_not_the_response(self, monkeypatch):
        """One live editions listing answered in 10.1s against a 0.64s to 2.19s
        norm, which is what the deadline is for."""
        with respx.mock(assert_all_called=False) as mock:
            self._routes(mock)
            mock.get(url__startswith="https://openlibrary.org/search.json").mock(
                return_value=httpx.Response(
                    200,
                    json={"docs": [{"title": "Introduction to Algorithms", "isbn": ["9780262046305"]}]},
                )
            )

            outlived: list[bool] = []

            async def _forever(
                isbn: str,
                limit: int,
                prefer_language: str | None = None,
                *,
                plan: sources.Plan,
            ) -> list[dict[str, object]]:
                # Ten times the budget. The deadline's cancel lands in the sleep, so an
                # append means the response waited the cluster out.
                await asyncio.sleep(10)
                outlived.append(True)
                return []

            monkeypatch.setattr(metadata, "editions", _forever)
            # The search half is held to the same constant and has to answer inside it,
            # so it is seconds and not the 0.05s that a loaded node can spend first.
            monkeypatch.setattr(metadata, "SEARCH_DEADLINE_SECONDS", 1.0)
            rows = await candidates("Introduction to Algorithms", isbn=ENGLISH_ISBN, limit=5)

        assert [row.isbn for row in rows] == ["9780262046305"]
        assert not outlived, "the response waited the slow cluster out"


class TestTheAustrianNationalLibrary:
    """The third MARCXML source and the fifth SRU one, and what it is here for.

    The two counts differ because the schemas do: the DNB answers `MARC21-xml`,
    K10plus and the ÖNB answer `marcxml`, the BnF answers `dublincore` and the
    Library of Congress answers `mods`.

    **It is asked only after the fast pair miss.** The ticket's whole premise is
    that it holds Austrian imprints the German catalogues do not, which is worth
    a fallback request and not worth widening the pair everybody pays for.
    Measured 2026-08-27 over 50 ISBNs from ten Austrian presses: ÖNB held 50,
    the DNB 47, K10plus 39, and 3 were held by ÖNB and by neither of the pair.

    **A wrong index name is not caught by the endpoint**, so it has to be caught
    here. See `OENB_WRONG_BOOK`.

    **Its records are the DNB's profile**, so they go through the same parser,
    which is what `_dnb_record`'s `source` argument exists for.

    **Over half of what a title search returns is journal articles**, which
    nothing already in this module refuses. See `OENB_ARTICLE`.
    """

    @pytest.mark.asyncio
    async def test_the_fast_pair_answering_means_the_oenb_is_never_asked(self):
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_RECORD))
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            oenb = mock.get(url__startswith=OENB).mock(return_value=_xml(OENB_RECORD))
            result = await lookup(GERMAN_ISBN)

        assert result.source == "dnb"
        assert not oenb.called

    @pytest.mark.asyncio
    async def test_an_austrian_imprint_neither_german_catalogue_holds_resolves(self):
        """The 3 of 50 the whole item turns on, as a test rather than a claim."""
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            silence_open_library(mock)
            silence_other_lookup_catalogues(mock, DNB, K10PLUS, OENB)
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_EMPTY))
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            mock.get(url__startswith=OENB).mock(return_value=_xml(OENB_AUSTRIAN_ONLY))
            result = await lookup("9783700316206")

        assert result.outcome is Outcome.FOUND
        assert result.source == "oenb"
        assert result.record is not None
        assert result.record.title == "?Kunst!"
        assert result.record.publisher == "Braumüller"
        assert result.record.year == 2007

    @pytest.mark.asyncio
    async def test_open_library_is_asked_before_the_oenb(self):
        """Order inside the fallback list, and #115 reversed it on a measurement.

        **It used to be the other way and the reason was latency**, which was
        the wrong question: the tail is asked one at a time and stops at the
        first hit, so what it costs is a round trip to whoever does not answer,
        and what orders it is how often each one does. Of the 279 ISBNs in 500
        that the leading pair missed, Open Library answers 83 and the OENB
        answers 1, re-measured 2026-08-31 with the NLG in the roster and the
        `020` rule fixed. The frames are named in `sources.MEASURED`, the
        marginal counts in `sources.TAIL_MARGINAL`, and the rule is asserted in
        `tests/test_sources.py::TestTheOrderFollowsTheMeasurement`.

        The old reason is not wrong about the seconds, and the seconds are not
        what is being bought: the OENB is faster, and asking it first buys a
        fast answer once in 279 and a wasted round trip 278 times.
        """
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_EMPTY))
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            oenb = mock.get(url__startswith=OENB).mock(return_value=_xml(OENB_AUSTRIAN_ONLY))
            mock.get(url__startswith=OPEN_LIBRARY).mock(
                return_value=httpx.Response(200, json=OPEN_LIBRARY_RECORD)
            )
            result = await lookup("9783700316206")

        # Both halves are needed: the source alone would pass on a chain that
        # asked the OENB first and preferred Open Library's answer anyway.
        assert result.source == "open_library"
        assert not oenb.called

    @pytest.mark.asyncio
    async def test_a_record_for_a_different_book_is_refused(self):
        """A mistyped CQL index answers with the catalogue, not with nothing.

        `alma.isbn13=` and `zzz.qqq=` both returned all 7,793,152 records under
        HTTP 200 with no diagnostic, measured live. Without the 020 check this
        source would answer a member's scan with whichever record sorted first.
        """
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            silence_other_lookup_catalogues(mock, DNB, K10PLUS, OENB)
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_EMPTY))
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            mock.get(url__startswith=OENB).mock(return_value=_xml(OENB_WRONG_BOOK))
            mock.get(url__startswith=OPEN_LIBRARY).mock(return_value=httpx.Response(404))
            mock.get(url__startswith=GOOGLE_BOOKS).mock(return_value=httpx.Response(200, json={"items": []}))
            result = await lookup("9783700316206")

        assert result.outcome is not Outcome.FOUND
        assert ("oenb", Outcome.NOT_FOUND) in result.attempts

    @pytest.mark.asyncio
    async def test_the_record_carries_its_classifications(self):
        """User story 3: confirming an ÖNB record enriches a Book like a DNB one."""
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            silence_open_library(mock)
            silence_other_lookup_catalogues(mock, DNB, K10PLUS, OENB)
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_EMPTY))
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            mock.get(url__startswith=OENB).mock(return_value=_xml(OENB_RECORD))
            result = await lookup("9783552058217")

        assert result.record is not None
        headings = result.record.headings
        assert Heading(ClassificationScheme.DDC, "853.92") in headings
        # The heading arrives from `655 $2 gnd-content`, so it is kept and it
        # says what it is. Refusing that vocabulary was the obvious fix for the
        # carrier defect and would have dropped exactly this row.
        assert (
            Heading(
                ClassificationScheme.GND,
                "1071854844",
                "Fiktionale Darstellung",
                HeadingKind.CONTENT,
            )
            in headings
        )

    @pytest.mark.asyncio
    async def test_a_heading_naming_another_vocabulary_is_not_a_classification(self):
        """`655 $a Roman $2 bellobv` has no `(DE-588)`, so it is a subject only.

        Same rule `Fields.controlled_subjects` applies to the DNB: a value with no GND
        number
        cannot become a classification row, and reaches `subjects`, which is the
        field documented as weak evidence.
        """
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            silence_open_library(mock)
            silence_other_lookup_catalogues(mock, DNB, K10PLUS, OENB)
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_EMPTY))
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            mock.get(url__startswith=OENB).mock(return_value=_xml(OENB_RECORD))
            result = await lookup("9783552058217")

        assert result.record is not None
        assert "Roman" in result.record.subject_labels
        assert not [heading for heading in result.record.headings if heading.number == "Roman"]

    @pytest.mark.asyncio
    async def test_no_author_identifier_is_taken_from_this_catalogue_yet(self):
        """A withheld decision, pinned so that taking it is deliberate.

        The fixture's `100` carries `(DE-588)138150680`, and the ÖNB carries one
        on 158 of 209 live `100 $a` fields, 75.6%, every one of them
        `(DE-588)`. So this is not absent for want of data. It is the rule
        `_k10plus_record` states: a catalogue is not read for a person's
        identifier until somebody has compared it live, and reusing the DNB's
        parser would otherwise have admitted a second source to that path as a
        side effect of a mapping.
        """
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            silence_open_library(mock)
            silence_other_lookup_catalogues(mock, DNB, K10PLUS, OENB)
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_EMPTY))
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            mock.get(url__startswith=OENB).mock(return_value=_xml(OENB_RECORD))
            result = await lookup("9783552058217")

        assert result.record is not None
        assert result.record.author_identifiers == ()

    @pytest.mark.asyncio
    async def test_the_translator_is_not_credited_as_an_author(self):
        """`700 $4 trl`. The live record is a novel translated from Italian."""
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            silence_open_library(mock)
            silence_other_lookup_catalogues(mock, DNB, K10PLUS, OENB)
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_EMPTY))
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            mock.get(url__startswith=OENB).mock(return_value=_xml(OENB_RECORD))
            result = await lookup("9783552058217")

        assert result.record is not None
        assert result.record.author == "Maurizio Torchio"

    @pytest.mark.asyncio
    async def test_the_lookup_asks_the_index_the_probe_established(self):
        """The one fact the whole item was blocked on, pinned.

        `alma.isbn` was confirmed by reading an ISBN off a live ÖNB record and
        putting it back through this index. The alternatives do not fail
        visibly: `alma.isbn13` and `zzz.qqq` both answer 200 with all 7,793,152
        records and no diagnostic, so a wrong value here is caught by
        `Fields.claims_isbn` turning every lookup into a miss rather than by
        anything raising. This says which index, so that the day it changes it
        changes here and not by accident.
        """
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            silence_open_library(mock)
            silence_other_lookup_catalogues(mock, DNB, K10PLUS, OENB)
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_EMPTY))
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            route = mock.get(url__startswith=OENB).mock(return_value=_xml(OENB_AUSTRIAN_ONLY))
            await lookup("9783700316206")

        params = route.calls.last.request.url.params
        assert params["query"] == "alma.isbn=9783700316206"
        assert params["recordSchema"] == "marcxml"
        assert params["maximumRecords"] == "5"

    @pytest.mark.asyncio
    async def test_a_throttled_oenb_is_not_reported_as_a_missing_book(self):
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            silence_other_lookup_catalogues(mock, DNB, K10PLUS, OENB)
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_EMPTY))
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            mock.get(url__startswith=OENB).mock(return_value=httpx.Response(429))
            mock.get(url__startswith=OPEN_LIBRARY).mock(return_value=httpx.Response(404))
            mock.get(url__startswith=GOOGLE_BOOKS).mock(return_value=httpx.Response(200, json={"items": []}))
            result = await lookup("9783700316206")

        assert ("oenb", Outcome.RATE_LIMITED) in result.attempts
        assert result.outcome is Outcome.RATE_LIMITED

    @pytest.mark.asyncio
    async def test_a_diagnostic_costs_the_source_its_rows_and_nothing_else(self):
        """Every error this endpoint reports arrives as HTTP 200.

        An invalid query answers with a well formed envelope carrying a
        `diag:diagnostic` and no records, and the body parses, so nothing raises
        and every other source still answers.

        **What the source reports for itself changed**, and the old answer was
        the conflation `Outcome` exists to refuse: a diagnostic is the target
        declining to answer, not the target answering that it holds no such
        book, and reporting the second sends a member to type in a book that was
        never looked for. `metadata._sru_refusal` carries the rule and why it is
        the diagnostics block rather than the code inside it. The other sources
        are asserted here as well, because the change must cost this source its
        rows and nothing else.
        """
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            silence_other_lookup_catalogues(mock, DNB, K10PLUS, OENB)
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_EMPTY))
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            mock.get(url__startswith=OENB).mock(return_value=_xml(OENB_DIAGNOSTIC))
            mock.get(url__startswith=OPEN_LIBRARY).mock(return_value=httpx.Response(404))
            mock.get(url__startswith=GOOGLE_BOOKS).mock(return_value=httpx.Response(200, json={"items": []}))
            result = await lookup("9783700316206")

        assert (CatalogueSource.OENB, Outcome.UNAVAILABLE) in result.attempts
        assert (CatalogueSource.DNB, Outcome.NOT_FOUND) in result.attempts
        assert (CatalogueSource.K10PLUS, Outcome.NOT_FOUND) in result.attempts

    @pytest.mark.asyncio
    async def test_an_enormous_oenb_answer_costs_the_oenb_and_nothing_else(self):
        """The response cap, at this source's own call site.

        `tests/test_fetch.py` proves the cap works. This proves going over lands
        in the handler a timeout already lands in rather than escaping as a 500,
        which is the same thing `TestTheResponseSizeCap` asks of the other four
        XML SRU callers.
        """
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            silence_other_lookup_catalogues(mock, DNB, K10PLUS, OENB)
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_EMPTY))
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            mock.get(url__startswith=OENB).mock(return_value=_xml("<x>" + "y" * 4096 + "</x>"))
            mock.get(url__startswith=OPEN_LIBRARY).mock(return_value=httpx.Response(404))
            mock.get(url__startswith=GOOGLE_BOOKS).mock(return_value=httpx.Response(200, json={"items": []}))
            with pytest.MonkeyPatch.context() as patch:
                patch.setattr(fetch, "MAX_RESPONSE_BYTES", 1024)
                result = await lookup("9783700316206")

        assert ("oenb", Outcome.UNAVAILABLE) in result.attempts


class TestTheAustrianNationalLibrarySearch:
    """Title search, and the noise that made it more than a fifth `_search`."""

    @staticmethod
    def _quiet(mock):
        """Every source but the ÖNB answering nothing.

        The ÖNB is named here and answered by the caller, which is what the
        exception list is for: a silencer registered before the caller's route
        wins over it, because respx resolves in registration order.
        """
        silence_covers(mock)
        silence_other_lookup_catalogues(mock, DNB, K10PLUS, OENB)
        mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_EMPTY))
        mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
        mock.get(url__startswith=OPEN_LIBRARY).mock(return_value=httpx.Response(200, json={"docs": []}))
        mock.get(url__startswith="https://catalogue.bnf.fr").mock(return_value=httpx.Response(500))
        mock.get(url__startswith="http://lx2.loc.gov").mock(return_value=httpx.Response(500))

    @pytest.mark.asyncio
    async def test_a_journal_article_is_not_offered_as_a_book(self):
        """55.4% of 280 live records over 8 title searches are this shape.

        The article in the fixture has a title, an author and a year and no
        extent at all, so every test already in this file would pass with it
        accepted. Only the leader says it is part of something else.
        """
        with respx.mock(assert_all_called=False) as mock:
            self._quiet(mock)
            mock.get(url__startswith=OENB).mock(return_value=_xml(OENB_SEARCH))
            rows = await search("angehaltene leben")

        assert [row.title for row in rows] == ["Das angehaltene Leben"]

    @pytest.mark.asyncio
    async def test_the_non_sorting_brackets_do_not_reach_the_title(self):
        """ÖNB writes MARC's non-sorting device as `<<` and `>>`.

        Untreated this row reads `<<Das>> angehaltene Leben`, and it would reach
        the picker and then the shelf that way: 21 of 150 live 245 `$a` values
        carry a bracketed run.
        """
        with respx.mock(assert_all_called=False) as mock:
            self._quiet(mock)
            mock.get(url__startswith=OENB).mock(return_value=_xml(OENB_SEARCH))
            rows = await search("angehaltene leben")

        assert rows[0].title == "Das angehaltene Leben"
        assert "<<" not in rows[0].title

    @pytest.mark.asyncio
    async def test_the_query_is_one_anded_term_per_word(self):
        """A bare multi-word term is refused by the endpoint, not merely loose.

        `alma.title=wien geschichte` answers 200 with diagnostic 200812
        `Invalid query`, measured live. So this is a correctness requirement
        where the same shape in the K10plus title search is a precision preference.
        """
        with respx.mock(assert_all_called=False) as mock:
            self._quiet(mock)
            route = mock.get(url__startswith=OENB).mock(return_value=_xml(OENB_EMPTY))
            await search("angehaltene leben")

        query = route.calls.last.request.url.params["query"]
        assert query == "alma.title=angehaltene and alma.title=leben"

    @pytest.mark.asyncio
    async def test_a_row_names_the_catalogue_that_found_it(self):
        """The record's own `source`, which is not the same field as `Lookup.source`.

        **Found by mutating `_dnb_record` and watching nothing fail.** Every
        other test here reads `Lookup.source`, and `lookup` sets that from the
        name of the chain entry it asked rather than from the record, so
        hardcoding this parser back to `"dnb"` passed the whole file. The search
        path is where it shows: `Record.source` becomes `BookMatch.source`,
        which the picker prints, and it is what `_MATCH_PRECEDENCE` ranks on, so
        a mislabelled ÖNB row would be believed over K10plus for a shared field.
        """
        with respx.mock(assert_all_called=False) as mock:
            self._quiet(mock)
            mock.get(url__startswith=OENB).mock(return_value=_xml(OENB_SEARCH))
            rows = await search("angehaltene leben")

        assert rows[0].sources == {"oenb"}

    @pytest.mark.asyncio
    async def test_an_online_resource_is_not_offered_as_a_book(self):
        """`bibliographic.is_physical_book` is a second refusal, not a spare one.

        This record's leader says monograph, so `marc_fields.is_component_part` passes
        it, and it carries no control field at all, so the carrier codes pass
        it too. Only the extent refuses it.

        That makes it the row proving the **prose half is not dead code at a MARC
        source** now that the carrier codes stand in front of it. It was written
        to show `bibliographic.is_physical_book` doing separate work from
        `marc_fields.is_component_part`
        and it is a third refusal in that path rather than a second, so the job it
        is named for is the one it still does and the ordinal was the stale part.
        """
        with respx.mock(assert_all_called=False) as mock:
            self._quiet(mock)
            mock.get(url__startswith=OENB).mock(return_value=_xml(OENB_SEARCH_WITH_ONLINE))
            rows = await search("nur online")

        assert [row.title for row in rows] == ["Das angehaltene Leben"]

    @pytest.mark.asyncio
    async def test_a_search_row_carries_no_author_identifier_either(self):
        """The other half of the withheld decision, and it was unpinned.

        The lookup path is asserted elsewhere in this file. The **search** path
        was not, and a review found that deleting `read_author_identifiers=False`
        from the ÖNB title search failed nothing: a search row reaches the HTTP layer
        through `Record.as_match()`, which carries no identifiers at all, so
        there is nothing to observe from outside.

        There is something to observe *here*, because `metadata.search` returns
        `Record` objects rather than the wire dictionaries. So the assertion is
        made at the seam that still has the fact.
        """
        with respx.mock(assert_all_called=False) as mock:
            self._quiet(mock)
            mock.get(url__startswith=OENB).mock(return_value=_xml(OENB_SEARCH))
            rows = await search("angehaltene leben")

        assert rows[0].author_identifiers == ()

    @pytest.mark.asyncio
    async def test_a_broken_oenb_costs_its_own_rows_and_no_others(self):
        """User story 5, from the search side."""
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            silence_other_lookup_catalogues(mock, OENB, K10PLUS, DNB)
            mock.get(url__startswith=OENB).mock(return_value=httpx.Response(500))
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_RECORD))
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_EMPTY))
            mock.get(url__startswith=OPEN_LIBRARY).mock(return_value=httpx.Response(200, json={"docs": []}))
            mock.get(url__startswith="https://catalogue.bnf.fr").mock(return_value=httpx.Response(500))
            mock.get(url__startswith="http://lx2.loc.gov").mock(return_value=httpx.Response(500))
            rows = await search("great gatsby")

        assert [row.title for row in rows] == ["The Great Gatsby"]

    #: The deadline this test patches in, and the sleep it puts behind one source.
    #: `_DEADLINE` stands in for `metadata.SEARCH_DEADLINE_SECONDS`, which is 4.0; the
    #: sleep stands in for nothing in the application, because no production value says
    #: how slow a slow source is. Both run on `VirtualClock`, so neither costs wall time
    #: and the only constraint between them is that the sleep ends after the deadline.
    _DEADLINE = 0.5
    _SLOWER_THAN_THE_DEADLINE = 3.0

    def test_a_slow_oenb_does_not_extend_the_shared_deadline(self, monkeypatch):
        """User story 5. The deadline degrades the results, never the latency.

        **Two arms, and neither reads the wall clock.** The slow source records how its
        own task ended, and the search runs on `VirtualClock`, shared with `deadline`,
        whose time moves only when the loop would otherwise wait. So the clock read at
        return is the instant the fan out's timer fired, a throttled pod reads the same
        as an idle one, and the elapsed assertion is an equality rather than a bound
        with a margin. The wall clock bound it replaced read 3.738s against 1.75s on
        correct code under load.

        **The equality sees both directions.** A deadline that waits for the source
        reads `_SLOWER_THAN_THE_DEADLINE`; a timeout shortened inside the fan out reads
        less than `_DEADLINE`, which the wall clock bound could not see, because the
        call's own cost hid every deadline below it.

        **`entered` is what tells this arm's own target from the configuration.**
        `_crawl` records it as its first statement, so a leak reads `['entered']` where
        a source that was never asked reads `[]`. Measured on the wall clock: the
        cancellation dropped from `_within_deadline` and the pending set discarded
        records `['entered']`, against `[]` for a roster that never asks the source.

        **What the arm holds is that the cancellation was delivered and awaited to the
        end.** The case earning the first half is a leak rather than a latency defect:
        drop the cancellation and discard the pending set, and the rows are right and
        the call returns at the deadline. No clock sees that.

        **`unwound` is the second half, and it is why the fixture's handler yields once
        before re-raising.** One event loop tick in place of the gather is enough for the
        sleep to raise, so a source whose own cleanup awaits is left unfinished against a
        closing transport, which is the leak the gather's comment exists to stop. The
        gather resumes the handler past that yield and `unwound` is appended; one tick
        does not, and this test fails on `['entered', 'cancelled']`.

        **What that second half costs, in both directions.** It pins the depth of the
        unwinding rather than the primitive: `asyncio.wait(pending)` in place of the
        gather stays green, and so does a pending task cancelled twice. What it does not
        survive is a yield between the fan out's cleanup and the snapshot below, because
        the leftover task would then be resumed by something other than the gather.
        There is none today: `_merge_matches` and `_ranked` are both synchronous, and
        `search()` awaits nothing after `_within_deadline` returns. **If that changes
        this arm goes green rather than red**, which is the direction nobody notices, so
        the constraint is written at the gather as well. **The snapshot is taken inside
        the loop for the same reason**: `asyncio.run` cancels and resumes every task
        left over when its coroutine returns, so a list read after it would read
        `unwound` for a task the gather never awaited.

        **What the virtual clock cannot see** is time spent on the loop's own thread, so
        a fan out that drops the slow catalogue on time and then spends seconds merging
        passes here. `VirtualClock`'s docstring states that cost for every test on it.
        """
        clock = VirtualClock()
        monkeypatch.setattr(deadline, "time", clock)
        monkeypatch.setattr(metadata, "SEARCH_DEADLINE_SECONDS", self._DEADLINE)
        outcome: list[str] = []

        async def _crawl(request):
            # First statement, so an empty `outcome` means this handler never ran.
            outcome.append("entered")
            try:
                await asyncio.sleep(self._SLOWER_THAN_THE_DEADLINE)
            except asyncio.CancelledError:
                outcome.append("cancelled")
                # A cleanup that awaits. Delete this yield and one event loop tick in
                # place of the fan out's gather passes the arm, which is the leak the
                # gather exists to stop.
                await asyncio.sleep(0)
                outcome.append("unwound")
                raise
            outcome.append("answered")
            return _xml(OENB_SEARCH)

        async def _search_and_snapshot():
            # Read before `asyncio.run` tears the loop down: its teardown resumes any
            # task the fan out left behind, which would append `unwound` for it.
            rows = await search("great gatsby")
            return rows, list(outcome), clock.now

        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            silence_other_lookup_catalogues(mock, OENB, K10PLUS, DNB)
            mock.get(url__startswith=OENB).mock(side_effect=_crawl)
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_RECORD))
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_EMPTY))
            mock.get(url__startswith=OPEN_LIBRARY).mock(return_value=httpx.Response(200, json={"docs": []}))
            mock.get(url__startswith="https://catalogue.bnf.fr").mock(return_value=httpx.Response(500))
            mock.get(url__startswith="http://lx2.loc.gov").mock(return_value=httpx.Response(500))
            rows, ended, elapsed = asyncio.run(_search_and_snapshot(), loop_factory=clock.loop)

        assert ended == ["entered", "cancelled", "unwound"], (
            f"the slow source ended as {ended} rather than entered, cancelled and "
            f"unwound, after {elapsed}s of virtual time: `answered` is a deadline that "
            "waited; `['entered']` is a task left running; `['entered', 'cancelled']` is "
            "a cancellation delivered but not awaited to the end; an empty list is a "
            "source that was never asked"
        )
        assert elapsed == pytest.approx(self._DEADLINE), (
            f"the search returned at {elapsed}s of virtual time against a deadline of {self._DEADLINE}s"
        )
        assert [row.title for row in rows] == ["The Great Gatsby"]


class TestTheNationalLibraryOfGreece:
    """The fourth MARCXML source, and the first outside German language Europe.

    **It is here because the chain held nothing for Greek publishing**, which is
    the same argument that put the ÖNB in it: a legal deposit library holds the
    domestic edition under the domestic ISBN, and that is exactly the book the
    other seven miss.

    Three things made it cheap, all measured 2026-08-30 and all recorded beside
    the constants they decided: it speaks SRU, its records are MARC21, and its
    p90 lookup is a fifth of a second.

    **One thing made it not cheap**, and it is the reason this class exists
    rather than a line in the ÖNB's: `Fields.claims_isbn` refused the records
    that prove it works. See `Fields._isbn_entries`.

    **A wrong index name is diagnosed here**, unlike at the ÖNB, and the identity
    check is kept regardless: this is a plaintext connection, so the record that
    arrives is not necessarily the record the catalogue sent.
    """

    ISBN = "9789602118962"

    @pytest.mark.asyncio
    async def test_a_greek_book_whose_only_isbn_is_qualified_resolves(self):
        """The finding the ticket was written around, as a test.

        Measured 2026-08-30 over 500 distinct NLG records drawn from ten title
        searches: 317 carry an 020 and 63 of those name their ISBN only in a
        qualified entry. **A different sample from the 400 records
        `metadata._marc_nodes` cites for the NLG**, which is eight searches and answers a
        different question, the bibliographic level. Refusing those refuses a
        fifth of the catalogue.
        """
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            silence_open_library(mock)
            silence_other_lookup_catalogues(mock, DNB, K10PLUS, NLG)
            mock.get(url__startswith=DNB).mock(return_value=_xml(DNB_EMPTY))
            mock.get(url__startswith=K10PLUS).mock(return_value=_xml(K10PLUS_EMPTY))
            mock.get(url__startswith=NLG).mock(return_value=_xml(NLG_RECORD))
            result = await lookup(self.ISBN)

        assert result.outcome is Outcome.FOUND
        assert result.source == "nlg"
        assert result.record is not None
        assert result.record.title == "Ιστορία της Ευρώπης"
        assert result.record.author == "Norman Davies"
        assert result.record.publisher == "Νεφέλη"
        assert result.record.year == 2009
        assert result.record.language == "el"

    @pytest.mark.asyncio
    async def test_the_dewey_number_is_read_and_the_greek_authority_is_not(self):
        """`082` is Dewey wherever it appears, and `$0` is a GND number only
        where it says so. The NLG writes `urn:nbn:gr:nlg:` in `$0`, and reading
        that as an identifier would file a Greek authority record's number under
        the German one's scheme."""
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=NLG).mock(return_value=_xml(NLG_RECORD))
            result = await metadata._lookup_one(
                targets.SEEDED[CatalogueSource.NLG], self.ISBN, "", credential=None
            )

        assert result.record is not None
        assert [(heading.scheme, heading.number) for heading in result.record.headings] == [
            (ClassificationScheme.DDC, "940")
        ]
        assert "Ευρώπη" in result.record.subject_labels

    @pytest.mark.asyncio
    async def test_a_record_that_names_another_isbn_is_refused(self):
        """The identity check, which here guards a plaintext connection rather
        than an index name: anyone on the path can answer for this catalogue,
        and what stops that becoming a member's book is that the record has to
        name the ISBN that was scanned."""
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=NLG).mock(return_value=_xml(NLG_WRONG_BOOK))
            result = await metadata._lookup_one(
                targets.SEEDED[CatalogueSource.NLG], self.ISBN, "", credential=None
            )

        assert result.outcome is Outcome.NOT_FOUND

    @pytest.mark.asyncio
    async def test_the_isbn_index_is_the_one_that_was_probed(self):
        """`dc.isbn`, established by probing and confirmed by round trip. The
        alternatives answer an SRU diagnostic rather than the catalogue, which
        is stated beside the constant; this pins what is actually sent."""
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            route = mock.get(url__startswith=NLG).mock(return_value=_xml(NLG_EMPTY))
            await metadata._lookup_one(targets.SEEDED[CatalogueSource.NLG], self.ISBN, "", credential=None)

        assert route.calls[0].request.url.params["query"] == f"dc.isbn={self.ISBN}"

    @pytest.mark.asyncio
    async def test_an_empty_answer_is_not_found_rather_than_unavailable(self):
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=NLG).mock(return_value=_xml(NLG_EMPTY))
            result = await metadata._lookup_one(
                targets.SEEDED[CatalogueSource.NLG], self.ISBN, "", credential=None
            )

        assert result.outcome is Outcome.NOT_FOUND

    @pytest.mark.asyncio
    async def test_a_component_part_is_not_a_book(self):
        """Measured zero times of 400 live records, and kept: an article is
        never a book, and the leader is one read."""
        article = NLG_RECORD.replace("01665nam a2200385 a 4500", "01665naa a2200385 a 4500")
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=NLG).mock(return_value=_xml(article))
            result = await metadata._lookup_one(
                targets.SEEDED[CatalogueSource.NLG], self.ISBN, "", credential=None
            )

        assert result.outcome is Outcome.NOT_FOUND


class TestTheNationalLibraryOfGreeceSearch:
    """The title path, which is the same shape as the two SRU sources above."""

    @pytest.mark.asyncio
    async def test_terms_are_anded_over_the_title_index(self):
        """One term per index reference. Measured 2026-08-30 against the live
        endpoint, `dc.title=zorba` answers 15 and `dc.title=zorba and
        dc.title=xyzzyqq` answers 0, so the second term is applied."""
        with respx.mock(assert_all_called=False) as mock:
            route = mock.get(url__startswith=NLG).mock(return_value=_xml(NLG_EMPTY))
            await _nlg_search("moby dick", 5)

        assert route.calls[0].request.url.params["query"] == ("dc.title=moby and dc.title=dick")

    @pytest.mark.asyncio
    async def test_the_request_is_bounded_because_the_endpoint_bounds_nothing(self):
        """This target returns 200 records when asked for 200, where the ÖNB
        silently caps at 50. So the cap in the request is the only one there is
        short of `fetch.MAX_RESPONSE_BYTES`."""
        with respx.mock(assert_all_called=False) as mock:
            route = mock.get(url__startswith=NLG).mock(return_value=_xml(NLG_EMPTY))
            await _nlg_search("ιστορία", 100)

        assert route.calls[0].request.url.params["maximumRecords"] == "50"

    @pytest.mark.asyncio
    async def test_a_search_result_is_parsed_as_a_book(self):
        with respx.mock(assert_all_called=False) as mock:
            route = mock.get(url__startswith=NLG).mock(return_value=_xml(NLG_RECORD))
            rows = await _nlg_search("ιστορία", 5)

        assert route.called
        assert [row.title for row in rows] == ["Ιστορία της Ευρώπης"]
        assert [row.source for row in rows] == ["nlg"]

    @pytest.mark.asyncio
    async def test_a_query_of_nothing_but_noise_asks_nobody(self):
        with respx.mock(assert_all_called=False) as mock:
            route = mock.get(url__startswith=NLG).mock(return_value=_xml(NLG_EMPTY))
            rows = await _nlg_search("a", 5)

        assert rows == []
        assert not route.called


def _unescaped(text: str, character: str) -> int:
    """How many of `character` are not escaped by a preceding backslash.

    Walks rather than matching, because a backslash can escape a backslash: in
    `a\\\\@b` the `@` is unescaped, and a regex for "not preceded by a
    backslash" reports it as escaped.
    """
    count = 0
    index = 0
    while index < len(text):
        if text[index] == "\\":
            index += 2
            continue
        if text[index] == character:
            count += 1
        index += 1
    return count


class TestTheNkpQueryIsQuotedByThePqfRule:
    """The injection control for the one source whose query is not CQL.

    **This class used to test a second PQF rule, and the rule was wrong.** The
    adapter carried its own `_pqf_literal`, which removed the double quote and
    nothing else, and the fixtures below were chosen to agree with it: the
    operator list carried `@attr` with a space and a comment saying the ticket's
    `@1=1016` was *not* one of the shapes that mattered. It is the shape that
    matters most. `z3950.pqf_term` was measured on 2026-08-28 with `p_query_rpn`
    and records that an `@` followed by a digit is read before the quoted run,
    so it survives quoting and takes the pinned use attribute with it.

    The fixtures are now that measurement's, and the assertions are about the
    query the adapter builds rather than about a helper of its own.
    """

    #: Shapes that reach a PQF parser as something other than text unless escaped.
    #:
    #: The first three are `z3950.pqf_term`'s own measured table, which the old
    #: local rule failed on two of three. The rest survive `_search_terms`, which
    #: strips `=` and so cannot reassemble `@attr 1=4`, but PQF's operators need
    #: no `=`.
    HOSTILE = (
        "@1=1016 praha",
        "praha\\",
        'moby" @attr 1=1016 "x',
        "@and",
        "@or",
        "@not",
        "@set",
        "@attrset",
        "@attr",
    )

    def test_the_cql_sanitiser_leaves_every_pqf_operator_intact(self):
        """The measurement the source's quoting rests on, as an assertion.

        A CQL constant that happens to cover PQF is a coincidence, not a control.
        If this fails because `targets.CQL_STRUCTURE` grew an arm, the arm is the finding.
        """
        for operator in ("@and", "@or", "@not", "@set", "@attrset", "@attr"):
            assert operator in metadata._search_terms(f"{operator} 1=1016 praha")

    def test_the_isbn_query_puts_the_attribute_outside_the_literal(self):
        """`@attr 1=7` is the adapter's, the term is the caller's, and the quote
        is the boundary between them."""
        assert _nkp_query("9788025712948") == '@attr 1=7 "9788025712948"'

    @pytest.mark.parametrize("hostile", HOSTILE)
    def test_nothing_hostile_reaches_the_parser_as_structure(self, hostile):
        """One quoted run, and the adapter's attribute is the only thing outside it.

        Structural rather than a comparison against an expected string: the
        injected text is still in there, and that is the point. It is inside the
        quotes, where PQF reads it as characters to match. What must hold is that
        it cannot get **out**.
        """
        built = _nkp_query(hostile)

        prefix, quote, rest = built.partition('"')
        assert prefix == "@attr 1=7 "
        assert quote == '"'
        # Every `"` and `@` inside the run is escaped, so the only unescaped
        # quote left is the closing one. Counting quotes would pass on the old
        # rule, which reached two by deleting the character instead.
        assert rest.endswith('"')
        assert _unescaped(rest[:-1], '"') == 0
        assert _unescaped(rest[:-1], "@") == 0

    def test_a_trailing_backslash_cannot_escape_the_closing_quote(self):
        """The arm the deleted local rule missed in full.

        `praha\\` quoted without escaping is `"praha\\"`, whose closing quote is
        escaped, so the term runs on into whatever follows.
        """
        assert _nkp_query("praha\\") == '@attr 1=7 "praha\\\\"'

    def test_an_at_sign_before_a_digit_cannot_repin_the_use_attribute(self):
        """The shape the old rule's docstring named and dismissed.

        `parse_isbn` does now yield thirteen ASCII digits or nothing, and until
        this was written it did not: it gated on `str.isdigit()`, which admits
        every Unicode digit. Pinned because the guard here is `z3950.pqf_term`
        and the next caller of this builder may not be `parse_isbn` at all.
        """
        assert _nkp_query("@1=1016 praha") == '@attr 1=7 "\\@1=1016 praha"'

    def test_the_whole_query_is_the_z3950_rule_rather_than_a_copy_of_it(self):
        """One PQF rule in the repository, not two that agree today.

        **Both halves, because the fix for the term half left the attribute half
        duplicated.** `_NKP_ISBN_ATTRIBUTE = "@attr 1=7"` sat beside
        `z3950.USE_ISBN = 7` in a module whose `isbn_query` already names this
        catalogue in its own measurement, so guarding only the term would have
        pinned the smaller of the two copies.

        The defect was two rules rather than one wrong rule: the local copy was
        defensible in isolation and disagreed with the measured one on two shapes
        out of three.
        """
        for hostile in self.HOSTILE:
            assert _nkp_query(hostile) == z3950.isbn_query(hostile)


class TestTheCzechNationalLibrary:
    """The fifth SRU source, the first that is lookup only, and the first whose
    query is not CQL.

    Three things here are this target's rather than SRU's, and each is measured
    beside the constant it decided: the query goes in `x-pquery` because `query`
    answers diagnostic 1/11, the database path `/NKC` is part of the address, and
    **one record per response is populated whatever page size is asked for**,
    which is why it answers no title search.
    """

    ISBN = "9788025712948"

    @pytest.mark.asyncio
    async def test_a_czech_book_resolves(self):
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=NKP).mock(return_value=_xml(_nkp_envelope(NKP_RECORD)))
            result = await metadata._lookup_one(
                targets.SEEDED[CatalogueSource.NKP], self.ISBN, "", credential=None
            )

        assert result.outcome is Outcome.FOUND
        assert result.record is not None
        assert result.record.title == "Ostře sledované vlaky"
        assert result.record.publisher == "Argo"
        assert result.record.year == 2018
        assert result.record.page_count == 96

    @pytest.mark.asyncio
    async def test_the_empty_stubs_this_target_pads_a_page_with_are_skipped(self):
        """391 of 400 records over eight live searches carried no `recordData`.

        A reader that assumed every `zs:record` has content would raise on the
        first page of the first query rather than on some rare shape.
        """
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=NKP).mock(return_value=_xml(_nkp_envelope(NKP_RECORD, empty_stubs=19)))
            result = await metadata._lookup_one(
                targets.SEEDED[CatalogueSource.NKP], self.ISBN, "", credential=None
            )

        assert result.outcome is Outcome.FOUND

    @pytest.mark.asyncio
    async def test_the_first_contributor_is_the_author_and_the_firm_is_not(self):
        """This catalogue writes no `creator` at all, measured 0 of 400, and up
        to three contributors of which the trailing ones are the supply chain.
        `Argo (firma)` is a company."""
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=NKP).mock(return_value=_xml(_nkp_envelope(NKP_RECORD)))
            result = await metadata._lookup_one(
                targets.SEEDED[CatalogueSource.NKP], self.ISBN, "", credential=None
            )

        assert result.record is not None
        # `bibliographic.flip_catalogue_name` puts the forename first and `bibliographic._PERSON_NOISE`
        # takes the life dates off, which is what every other source here gets.
        assert result.record.author == "Bohumil Hrabal"

    @pytest.mark.asyncio
    async def test_a_record_naming_another_isbn_is_refused(self):
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=NKP).mock(
                return_value=_xml(_nkp_envelope(NKP_RECORD.replace("978-80-257-1294-8", "978-80-000-0000-0")))
            )
            result = await metadata._lookup_one(
                targets.SEEDED[CatalogueSource.NKP], self.ISBN, "", credential=None
            )

        assert result.outcome is Outcome.NOT_FOUND

    @pytest.mark.asyncio
    async def test_the_hyphenated_identifier_matches_the_isbn_asked_for(self):
        """The catalogue prints `978-80-257-1294-8`; the scan is 13 digits."""
        assert metadata._nkp_claims_isbn(ElementTree.fromstring(NKP_RECORD), self.ISBN)

    @pytest.mark.asyncio
    async def test_the_query_goes_in_the_parameter_this_target_reads(self):
        """`query` answers SRU diagnostic 1/11 here and `queryType` answers 1/8,
        both measured live, so the parameter name is a fact about the target
        rather than a style."""
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            route = mock.get(url__startswith=NKP).mock(return_value=_xml(NKP_EMPTY))
            await metadata._lookup_one(targets.SEEDED[CatalogueSource.NKP], self.ISBN, "", credential=None)

        params = route.calls[0].request.url.params
        assert params["x-pquery"] == f'@attr 1=7 "{self.ISBN}"'
        assert "query" not in params

    @pytest.mark.asyncio
    async def test_one_record_is_asked_for_because_one_is_all_that_arrives(self):
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            route = mock.get(url__startswith=NKP).mock(return_value=_xml(NKP_EMPTY))
            await metadata._lookup_one(targets.SEEDED[CatalogueSource.NKP], self.ISBN, "", credential=None)

        assert route.calls[0].request.url.params["maximumRecords"] == "1"

    @pytest.mark.asyncio
    async def test_an_online_resource_is_refused_in_this_catalogues_own_words(self):
        """`bibliographic._NOT_A_BOOK` is German and English and cannot see `online zdroj`."""
        online = NKP_RECORD.replace(
            "<format>96 stran ;</format>",
            "<format>1 online zdroj (106 pages) :</format>",
        )
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=NKP).mock(return_value=_xml(_nkp_envelope(online)))
            result = await metadata._lookup_one(
                targets.SEEDED[CatalogueSource.NKP], self.ISBN, "", credential=None
            )

        assert result.outcome is Outcome.NOT_FOUND

    @pytest.mark.asyncio
    async def test_a_server_error_is_unavailable_rather_than_not_found(self):
        """Not found would send a member to type in a record that was going to
        resolve once the catalogue came back."""
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=NKP).mock(return_value=httpx.Response(500))
            result = await metadata._lookup_one(
                targets.SEEDED[CatalogueSource.NKP], self.ISBN, "", credential=None
            )

        assert result.outcome is Outcome.UNAVAILABLE

    @pytest.mark.parametrize(
        ("old", "new"),
        [
            pytest.param("<title>Ostře sledované vlaky /</title>", "", id="no title"),
            pytest.param("<type>text</type>", "<type>image</type>", id="not printed"),
            pytest.param(
                "<title>Ostře sledované vlaky /</title>", "<title>Band 2 /</title>", id="a volume slot"
            ),
        ],
    )
    def test_a_record_that_is_not_a_book_with_a_title_is_no_record(self, old, new):
        record = ElementTree.fromstring(NKP_RECORD.replace(old, new))
        assert metadata._nkp_record(record, self.ISBN, source="nkp") is None

    def test_the_shared_online_rule_is_left_alone(self):
        """The Czech phrasing is this source's constant and not a widening of
        `bibliographic._NOT_A_BOOK`, which every other source is filtered by. Widening that on
        a phrase measured in one catalogue would change what every other source
        refuses."""
        assert bibliographic.is_physical_book("1 online zdroj (106 pages) :", "Kniha")
        assert metadata._NKP_ONLINE.search("1 online zdroj (106 pages) :")

    def test_it_answers_no_title_search(self):
        """The scope this ticket narrowed to, as an assertion rather than a
        sentence: the server renders one populated record per response whatever
        is asked for, so ten candidates would be ten requests."""
        assert CatalogueSource.NKP in sources.LOOKUP_SOURCES
        assert CatalogueSource.NKP not in sources.SEARCH_SOURCES
        assert not targets.SEEDED[CatalogueSource.NKP].answers_search


class TestTheBibliotecaNacionalArgentina:
    """The sixth SRU source, the second in the bare Dublin Core dialect, and the
    first whose request carries a login.

    What is this target's rather than the format's, each measured beside the
    constant it decided: the credential is the gate and the transport is
    ordinary SRU, the response renders one populated record whatever page size
    is asked for, and a refusal arrives as a diagnostic under HTTP 200.
    """

    ISBN = "9789878539140"

    def _answer(self, mock, body: str):
        mock.get(url__startswith=BNA).mock(return_value=_xml(body))

    async def _lookup(self, body: str):
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            self._answer(mock, body)
            return await metadata._lookup_one(
                targets.SEEDED[CatalogueSource.BNA], self.ISBN, "", credential=None
            )

    @pytest.mark.asyncio
    async def test_an_argentine_book_resolves(self):
        result = await self._lookup(_nkp_envelope(BNA_RECORD))

        assert result.outcome is Outcome.FOUND
        assert result.record is not None
        assert result.record.title == "El mundo gamer"
        assert result.record.author == "Gonzalo Javier Rubio Piñeiro"
        assert result.record.publisher == "Dunken"
        assert result.record.year == 2024
        assert result.record.page_count == 271

    @pytest.mark.asyncio
    async def test_the_record_names_this_catalogue_and_not_the_czech_one(self):
        """The reader is shared and the label was not passed through it.

        Measured live on 2026-09-07 before it was fixed: the `Lookup` said
        `bna` and the `Record` inside it said `nkp`, which is what
        `_MATCH_PRECEDENCE`, `_SECONDARY_SOURCES`, `_merge_matches` and the
        attribution on a member's screen all read. Both halves are asserted
        because only one of them was wrong.
        """
        result = await self._lookup(_nkp_envelope(BNA_RECORD))

        assert result.source == "bna"
        assert result.record is not None
        assert result.record.source == "bna"

    @pytest.mark.asyncio
    async def test_a_subtitle_keeps_none_of_the_isbd_punctuation(self):
        """`main : sub /` with nothing after the slash.

        `bibliographic.split_title_statement` splits a statement of responsibility on `" / "`
        with the space, so a trailing slash survives into the subtitle where the
        title beside it was already stripped. 3 of the 10 live records measured
        on 2026-09-07 carry a subtitle and all 3 end this way.
        """
        result = await self._lookup(_nkp_envelope(BNA_RECORD))

        assert result.record is not None
        assert result.record.subtitle == "del juego al reclutamiento"

    @pytest.mark.asyncio
    async def test_a_credential_that_no_longer_works_is_not_a_missing_book(self):
        """The ticket's own requirement, and the distinction `Outcome` exists for.

        This target answers a wrong, missing or rotated credential with HTTP 200
        carrying diagnostic 1/3, so the body parses and the reader finds no
        records. Read as an empty answer it tells a member their book is not in
        a catalogue that refused to be asked, and sends them to type it in.
        """
        result = await self._lookup(BNA_UNAUTHENTICATED)

        assert result.outcome is Outcome.UNAVAILABLE

    @pytest.mark.asyncio
    async def test_a_diagnostics_body_with_no_records_is_still_a_refusal(self):
        """The rule is the diagnostics block and never the code inside it.

        A diagnostic this application has never seen has to read as a refusal:
        the numbers are an open registry and the ones that mean "the request was
        not honoured" are not a list anybody here can close. So a body carrying
        an unknown URI, and one carrying none at all, both refuse.
        """
        unknown = BNA_UNAUTHENTICATED.replace("1/3", "1/999")
        no_uri = BNA_UNAUTHENTICATED.replace("<diag:uri>info:srw/diagnostic/1/3</diag:uri>", "")

        for body in (unknown, no_uri):
            result = await self._lookup(body)
            assert result.outcome is Outcome.UNAVAILABLE, body

    @pytest.mark.asyncio
    async def test_nothing_a_diagnostic_says_reaches_the_log(self, caplog):
        """A diagnostic's details quote back the user name on the request.

        Measured 2026-09-07: this target's `diag:details` names the account this
        application authenticated as, truncated by its own parser. The URI is a
        code out of a registry and is logged; every other part of a third
        party's error text is dropped, because there is no reading of somebody
        else's free text that makes it safe to repeat into a container log.
        """
        secret = "User name somebody does not exist"
        body = BNA_UNAUTHENTICATED.replace(
            "</diag:diagnostic>", f"<diag:details>{secret}</diag:details></diag:diagnostic>"
        )

        with caplog.at_level(logging.WARNING):
            result = await self._lookup(body)

        assert result.outcome is Outcome.UNAVAILABLE
        assert "somebody" not in caplog.text
        assert "info:srw/diagnostic/1/3" in caplog.text

    @pytest.mark.asyncio
    async def test_a_diagnostic_about_one_record_is_not_a_refusal_either(self):
        """SRU allows a diagnostic inside `records`, and it is about that record.

        The rule reads a diagnostics block that is a direct child of the
        response and nothing else, so a record the target could not render is a
        record this application does not have rather than a catalogue that
        refused to be asked. Without the arm, one unrenderable record in a page
        would take the whole lookup out.
        """
        envelope = _nkp_envelope().replace(
            "<zs:records></zs:records>",
            "<zs:records><zs:record>"
            '<zs:diagnostics xmlns:diag="http://www.loc.gov/zing/srw/diagnostic/">'
            "<diag:diagnostic><diag:uri>info:srw/diagnostic/1/64</diag:uri>"
            "</diag:diagnostic></zs:diagnostics></zs:record></zs:records>",
        )
        assert "1/64" in envelope, "the fixture no longer carries the diagnostic"

        result = await self._lookup(envelope)

        assert result.outcome is Outcome.NOT_FOUND

    @pytest.mark.asyncio
    async def test_a_diagnostic_beside_a_record_is_not_a_refusal(self):
        """Records that parse win over anything the envelope says about itself.

        **A measured shape rather than an invented one.** The National Library
        of Greece answers the true `numberOfRecords` **and** `Unknown schema for
        retrieval` when no `recordSchema` is named, and `docs/decisions.md`
        records a probe that read every such response as unreadable and reported
        a confident zero for the country it was recommending. The rule that
        refuses a credential failure has to leave that case alone, so it asks
        only after the reader has found nothing.
        """
        envelope = _nkp_envelope(BNA_RECORD).replace(
            "</zs:searchRetrieveResponse>",
            '<zs:diagnostics xmlns:diag="http://www.loc.gov/zing/srw/diagnostic/">'
            "<diag:diagnostic><diag:uri>info:srw/diagnostic/1/66</diag:uri>"
            "</diag:diagnostic></zs:diagnostics></zs:searchRetrieveResponse>",
        )

        result = await self._lookup(envelope)

        assert result.outcome is Outcome.FOUND
        assert result.record is not None
        assert result.record.title == "El mundo gamer"

    @pytest.mark.asyncio
    async def test_the_lookup_asks_the_index_the_probe_established(self):
        """One record, PQF in `x-pquery`, use attribute 7, and no record schema.

        Every one of the four is a measurement rather than a default:
        `recordSchema=marcxml` answers diagnostic 1/66 here, and asking for five
        records returns one populated record and four stubs.
        """
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            route = mock.get(url__startswith=BNA).mock(return_value=_xml(_nkp_envelope(BNA_RECORD)))
            await metadata._lookup_one(targets.SEEDED[CatalogueSource.BNA], self.ISBN, "", credential=None)

        params = route.calls.last.request.url.params
        assert params["x-pquery"] == f'@attr 1=7 "{self.ISBN}"'
        assert params["maximumRecords"] == "1"
        assert "recordSchema" not in params
        assert "query" not in params

    def test_it_answers_no_title_search_and_needs_a_credential(self):
        """Both are properties of the row, asserted rather than described.

        The first is the Czech National Library's reason at a second Aleph. The
        second is what nothing else in the roster is: free and credentialled at
        once, so `sources.NEEDS_A_KEY` and `sources.METERED` are no longer the
        same set.
        """
        assert CatalogueSource.BNA in sources.LOOKUP_SOURCES
        assert CatalogueSource.BNA not in sources.SEARCH_SOURCES
        assert CatalogueSource.BNA in sources.NEEDS_A_KEY
        assert CatalogueSource.BNA not in sources.METERED


class TestTheCarrierTestIsTheOnlyWayIn:
    """One door in front of every MARC parse path, enforced rather than asked.

    `bibliographic._NOT_A_BOOK` was the whole rule and it is written in German and English, so
    it silently passed a Czech online resource (#124). The codes answer that, and
    the way a code test stops being applied is that somebody adds a source and
    parses it the way the neighbours do, minus one line. So the shape of the
    guard is the shape `TestTheShelfIsTheOnlyWayIn` uses for the privacy rule:
    the correct number of exceptions is a named few, so `ast` can count them.

    **The prose rule's own door count moved rather than went away.**
    `bibliographic.is_physical_book` is public in another module now, so a check
    reading `metadata.py` alone cannot see a second module reaching it, and
    `tests/test_bibliographic.py::TestTheProseRuleIsReachedOnlyThroughACarrierAwareDoor`
    asks the same question of every module of ours and of both call spellings.

    **The walk is every module of ours, for the same reason and after the same
    event.** While the parser was a private name in `metadata.py` a second module
    building one had to spell a private name, which
    `tests/test_marc.py::TestNoModuleReadsAnotherModulesPrivateNames` refuses, so
    reading `metadata.py` alone was sound and that compensating control was
    written into this class's blind spot list. `marc_fields.Fields` is public, so
    any module can build one and no other guard refuses it: `marc.py` already
    does. A check over one file would have been green on the whole class of
    evasion it exists for.

    **Both call spellings are collected.** The door is
    `marc_fields.Fields.describes_a_book`, so every call to it is an
    `ast.Attribute` and a walk keyed on `ast.Name` would see none of them. A call
    is collected by the attribute's own name and never by its receiver's, so
    binding a `Fields` to any name whatever does not hide the question it is then
    asked.

    **What it still cannot see**, listed here rather than left to be discovered.
    A **rebinding** inside the module (`build = Fields` then `build(node)`) and a
    call built by `getattr`. An **aliased import** (`from marc_fields import
    Fields as F`) is the ordinary shape of the same evasion and is closed rather
    than listed: `_functions` collects a call under the name it was imported as,
    which is `test_marc.py::_private_reads`' rule and its reason.

    `_fullest_physical` satisfies the first check for the lookup that names it,
    and it only **ranks**, so a search path that ranked where it should
    refuse would pass while refusing nothing; that is not true of any path today.
    A path that calls the door and **discards the answer** satisfies both checks;
    that is the cheapest evasion and it is not detectable by any guard keyed on
    call names, which is the same limit `TestTheShelfIsTheOnlyWayIn` lives with.
    And a source that parses MARC datafields without building a `Fields` at all
    is outside the first check entirely: it would be a second reader of one
    format, which is a finding on its own before it is a hole here.
    """

    #: The parse paths that build a `Fields` and ask nothing, by
    #: `<path>::<function>`, with the reason it is not the defect this class
    #: hunts.
    #:
    #: An upload is a cataloguer handing over their own file, so `marc.read`
    #: refuses a record with no title and nothing else: `marc._record`'s
    #: docstring carries the three divergences in full. A catalogue answered
    #: about an object this app did not ask for, which is what the carrier test
    #: is for; a file was chosen by the person importing it.
    #:
    #: `authority.py::_naf_person` builds a `Fields` only from an **authority**
    #: record: it refuses any record whose leader/06 is not `z`, before the
    #: `Fields`, and an authority record describes a person and never a book, so
    #: "is this a book" has no answer there to ask for. It also refuses what it
    #: does not read as a person: a heading carrying a title, a family, a
    #: reference record.
    #:
    #: `marc.py::read_keyed` reads a vendor record set, a file the admin chose
    #: for its ebooks: the carrier test would refuse every record it is for.
    #:
    #: `test_the_exemption_still_exists_to_be_exempted` is what stops this
    #: outliving its subject.
    EXEMPT = frozenset({"marc.py::read", "marc.py::read_keyed", "authority.py::_naf_person"})

    @staticmethod
    def _functions(root: Path = BACKEND) -> dict[str, set[str]]:
        """Every function under `root`, as `<path>::<name>`, by the names it calls.

        **`root` is a parameter for the reason `application_modules` takes one**: a
        walk asserted only against this checkout is a walk nobody has watched
        fail. `test_a_planted_parse_path_that_asks_nothing_is_reported` drives
        this one against a tree it builds, through this function rather than
        through a second copy of it.

        A plain call contributes its own name and a method or module attribute
        call contributes the attribute's, so `Fields(node)`,
        `marc_fields.Fields(node)` and `fields.describes_a_book(t)` are all
        visible and none of them depends on what the receiver is called.

        **A call is collected under the name it was imported as, not the name it
        was bound to**, so `from marc_fields import Fields as F` then `F(node)`
        is a reader. `test_marc.py::_private_reads` bought this same distinction
        one file over and records what it cost: keying on the local binding made
        an aliased import a clean evasion. Keyed on the binding here, a parse
        path could import the door under any letter and this walk would report a
        function that calls nothing it recognises.

        **It over reports where a local shadows an alias**, which is the safe
        direction and the same trade that guard takes: a module importing
        `Fields as F` and separately calling some other local `F` is credited
        with building one.

        **Qualified by path and by enclosing scope**, which is
        `test_bibliographic._callers`' rule and its reason: this package holds
        more than one `covers.py`, and a `def` nested inside another function
        takes the name of whatever encloses it.
        """

        def called(call: ast.Call, aliases: dict[str, str]) -> str | None:
            if isinstance(call.func, ast.Name):
                return aliases.get(call.func.id, call.func.id)
            if isinstance(call.func, ast.Attribute):
                return call.func.attr
            return None

        found: dict[str, set[str]] = {}

        def visit(node: ast.AST, path: str, qualified: str, aliases: dict[str, str]) -> None:
            for child in ast.iter_child_nodes(node):
                if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                    inner = child.name if qualified == "<module>" else f"{qualified}.{child.name}"
                    if not isinstance(child, ast.ClassDef):
                        found.setdefault(f"{path}::{inner}", set())
                    visit(child, path, inner, aliases)
                    continue
                if isinstance(child, ast.Call) and qualified != "<module>":
                    name = called(child, aliases)
                    if name is not None:
                        found.setdefault(f"{path}::{qualified}", set()).add(name)
                visit(child, path, qualified, aliases)

        for source in application_modules(root):
            tree = ast.parse(source.read_text(encoding="utf-8"))
            visit(
                tree,
                str(source.relative_to(root)),
                "<module>",
                {
                    alias.asname or alias.name: alias.name
                    for node in ast.walk(tree)
                    if isinstance(node, ast.ImportFrom)
                    for alias in node.names
                },
            )
        return found

    @staticmethod
    def _readers(functions: dict[str, set[str]]) -> dict[str, set[str]]:
        """Every function that builds a `Fields`, by the names it calls."""
        return {name: calls for name, calls in functions.items() if "Fields" in calls}

    def test_the_exemption_still_exists_to_be_exempted(self):
        """An allowlist entry for a path that no longer parses guards nothing.

        `test_house_rules` states the rule this follows: twice in this
        repository a guard went green with its own subject gone.
        """
        readers = set(self._readers(self._functions()))

        assert not self.EXEMPT - readers, sorted(self.EXEMPT - readers)

    def test_a_marc_parse_path_cannot_skip_the_carrier_test(self):
        """Reading a MARC record's fields obliges you to ask about its carrier.

        Three exemptions, `EXEMPT` above, and outside them the correct answer is zero:
        `Fields` exists to turn one record into book fields, and a caller doing
        that without asking whether it is a book is the defect.

        **Three readers across the tree, where this counted two in one file, and
        the third was always there.** `marc.read` has parsed uploads since before
        this class was written; it was invisible while the parser was private to
        `metadata.py` and this walked that file alone. So the number went up
        because the walk widened, not because a path was added, and the number
        that matters is that one of the three is exempt and two are not. The
        name authority file's reader is a fourth, and the record set reader a
        fifth, both exempt.
        """
        functions = self._functions()
        readers = self._readers(functions)
        assert len(readers) == 5, sorted(readers)
        # **`_marc_lookup` needs both names and not either, and that is a
        # regression this guard shipped for one round.** A critic deleted the
        # carrier door from its ranking arm and all three checks in this class
        # stayed green: one function holds two policies now, so the filtering
        # arm's `_fullest_physical` satisfied an "either" test on the ranking
        # arm's behalf. Under the old shape the DNB lookup was its own function
        # naming only the door, so the same deletion failed. The mutation is a
        # live defect and not a cosmetic one: a DNB response holding a
        # digitisation and a printed record that both claim the ISBN answered
        # with the digitisation, `page_count` None against 300.
        required = {
            "metadata.py::_marc_lookup": {"describes_a_book", "_fullest_physical"},
        }
        assert not [
            name
            for name, calls in readers.items()
            if name not in self.EXEMPT
            and (
                not calls >= required.get(name, set())
                or not calls & {"describes_a_book", "_fullest_physical"}
            )
        ], sorted(readers)

    def test_the_lookup_ranking_helper_is_itself_inside_the_door(self):
        """The check above is satisfied one hop early by the filtering arm.

        `_marc_lookup`'s filtering arm names `_fullest_physical` and not the
        door, so removing the carrier term from that helper's sort key would
        leave the checks above green for that arm. A critic measured it under the
        old shape, where the K10plus lookup, the ÖNB lookup and the NLG lookup
        were three functions doing it; the three are one arm of one function now
        and the hole is the same one. It is scope rather than a hole, because the
        ranking has tests of its own, and this closes it so the class
        docstring's claim is true of both arms.
        """
        assert "describes_a_book" in self._functions()["metadata.py::_fullest_physical"]

    @staticmethod
    def _plant(root: Path, **modules: str) -> Path:
        """A tree `application_modules` will walk, holding the modules given."""
        root.mkdir(parents=True, exist_ok=True)
        for name, source in modules.items():
            (root / f"{name}.py").write_text(source)
        return root

    #: A parse path spelled the way `metadata.py` spells it, with the door left
    #: out. The receiver is deliberately not called `fields`: a walk keyed on the
    #: receiver's name rather than the attribute's would pass this.
    SKIPS_THE_DOOR = (
        "import marc_fields\n\n\n"
        "def _read(node):\n"
        "    whatever = marc_fields.Fields(node)\n"
        "    return whatever.isbn()\n"
    )

    def test_a_planted_parse_path_that_asks_nothing_is_reported(self, tmp_path):
        """The evasion this class exists for, driven through its own instrument.

        The version this replaced asserted a comprehension it had written
        itself, so it could not fail for any change to `_functions`: reverting
        the collector to its `ast.Name` arm alone left it green while two other
        tests in this class went red. A test that re-implements the thing it is
        testing observes nothing.
        """
        root = self._plant(tmp_path / "backend", intruder=self.SKIPS_THE_DOOR)
        readers = self._readers(self._functions(root))

        assert set(readers) == {"intruder.py::_read"}
        assert not readers["intruder.py::_read"] & {
            "describes_a_book",
            "_fullest_physical",
        }

    def test_a_parse_path_that_imports_the_door_under_another_name_is_reported(self, tmp_path):
        """The ordinary spelling of the evasion, which is the import and not a
        rebinding inside the module.

        Keyed on the local binding this reader contributes the name `F`, so it
        is not a reader, the count stays at its expected value and every other
        test in this class stays green while the intruder asks nothing.
        Measured by a critic seat against the real file list.
        """
        root = self._plant(
            tmp_path / "backend",
            intruder=(
                "from marc_fields import Fields as F\n\n\ndef _read(node):\n    return F(node).isbn()\n"
            ),
        )
        readers = self._readers(self._functions(root))

        assert set(readers) == {"intruder.py::_read"}
        assert not readers["intruder.py::_read"] & {
            "describes_a_book",
            "_fullest_physical",
        }

    def test_a_planted_parse_path_that_asks_is_not_reported(self, tmp_path):
        """The other half of the diagonal: it must not report every reader.

        One line apart from the fixture above, so what separates them is the
        call to the door and nothing else.
        """
        root = self._plant(
            tmp_path / "backend",
            intruder=self.SKIPS_THE_DOOR.replace(
                "return whatever.isbn()", "return whatever.describes_a_book(None)"
            ),
        )
        readers = self._readers(self._functions(root))

        assert set(readers) == {"intruder.py::_read"}
        assert "describes_a_book" in readers["intruder.py::_read"]


class TestTheLookupsRankAPhysicalRecordFirst:
    """`_fullest_physical`, which three lookups did without.

    They ranked on `completeness` alone, and a digitisation is usually the
    fuller record. Measured over 210 live K10plus ISBN lookups in the September
    2026 roster measurement: 9 answered with both kinds and 8 of the 9 returned
    the non physical one.
    """

    @staticmethod
    def _book(control: str, title: str, pages: str, extra: str = "") -> Any:
        node = ElementTree.fromstring(
            '<record xmlns="http://www.loc.gov/MARC21/slim">'
            "<leader>01533nam a2200505 c 4500</leader>"
            f'<controlfield tag="007">{control}</controlfield>'
            '<datafield tag="245" ind1="1" ind2="0">'
            f'<subfield code="a">{title}</subfield></datafield>'
            '<datafield tag="300" ind1=" " ind2=" ">'
            f'<subfield code="a">{pages}</subfield></datafield>'
            f"{extra}</record>"
        )
        fields = Fields(node)
        return fields, metadata._k10plus_record(fields, "9783442267743")

    def _pair(self) -> Any:
        """A digitisation that is the fuller record, and a thinner printed one.

        **The page counts differ on purpose.** The first draft of this test gave
        both `992 Seiten`, because an online extent reads `1 Online-Ressource
        (992 Seiten)` and `bibliographic.pages_from_extent` reads the same number out of both.
        Deleting the ranking term left the assertion passing, and a mutation run
        is what said so: the fixture was named for the ranking and pinned the
        page parser.
        """
        online = self._book(
            "cr#|||||||||||",
            "Der Zauberberg",
            "1 Online-Ressource (999 Seiten) : Ill.",
            '<datafield tag="264" ind1=" " ind2="1">'
            '<subfield code="b">S. Fischer</subfield>'
            '<subfield code="c">2019</subfield></datafield>',
        )
        printed = self._book("tu", "Der Zauberberg", "992 Seiten")
        return online, printed

    def test_the_fixture_gives_the_digitisation_the_higher_completeness(self):
        """Otherwise the test below passes for the wrong reason.

        The digitisation being the fuller record is why ranking on completeness
        alone picked it, so a fixture where the printed record is fuller would
        agree with the code whether the ranking term is there or not.
        """
        online, printed = self._pair()

        assert online[1].completeness > printed[1].completeness

    def test_the_printed_edition_wins_over_the_fuller_digitisation(self):
        online, printed = self._pair()

        assert metadata._fullest_physical([online, printed]).page_count == 992
        assert metadata._fullest_physical([printed, online]).page_count == 992

    def test_an_online_record_still_answers_when_it_is_the_only_one(self):
        """A rank and not a refusal, which is the DNB lookup's documented asymmetry.

        31 of those 210 K10plus lookups are answered only by records this
        refuses, and reporting a miss for all 31 would be a different decision
        from the one this ticket took.
        """
        online = self._book("cr#|||||||||||", "Der Zauberberg", "1 Online-Ressource")

        assert metadata._fullest_physical([online]).title == "Der Zauberberg"


class TestTheDublinCoreAndModsSourcesRefuseInTheirOwnTerms:
    """The three sources with no MARC control fields to read.

    Two of them still declare something and one genuinely does not, which is the
    whole answer to the ticket's question about Dublin Core.
    """

    @staticmethod
    def _bnf(kind: str, extent: str, title: str = "Un livre") -> Any:
        return metadata._bnf_record(
            ElementTree.fromstring(
                '<record xmlns:dc="http://purl.org/dc/elements/1.1/">'
                f"<dc:title>{title}</dc:title>"
                f"<dc:type>{kind}</dc:type>"
                f"<dc:format>{extent}</dc:format></record>"
            ),
            source="bnf",
        )

    def test_an_ordinary_printed_bnf_record_is_still_a_book(self):
        assert self._bnf("texte imprime | printed text | text", "200 p.") is not None

    def test_a_printed_bnf_record_titled_as_a_volume_slot_is_refused(self):
        assert self._bnf("texte imprime | printed text | text", "200 p.", title="Volume 2") is None

    def test_the_dcmi_text_on_an_electronic_resource_no_longer_passes(self):
        """`_BNF_PRINTED` matches `text` as a substring, and the BnF writes the
        DCMI type `text` on an ebook. 8 of 444 live records pass that way."""
        kind = "ressource electronique | electronic resource | text"
        assert any(printed in kind for printed in metadata._BNF_PRINTED)
        assert self._bnf(kind, "") is None

    def test_a_dematerialised_resource_is_refused_although_the_type_says_printed(self):
        """The 6 records where the type is simply wrong, which is why the type
        gate above is not the whole BnF answer and prose survives here."""
        assert self._bnf("texte imprime | printed text | text", "1 ressource dematerialisee") is None
        assert bibliographic.is_physical_book("1 ressource dematerialisee", "Clean Code")

    @pytest.mark.parametrize(
        ("form", "expected"),
        [
            ('<form authority="marcform">print</form>', True),
            ('<form authority="rdamedia">unmediated</form>', True),
            ('<form authority="rdacarrier">volume</form>', True),
            ('<form authority="marcform">microfilm</form>', True),
            ('<form authority="marcform">electronic</form>', False),
            ('<form authority="marccategory">electronic resource</form>', False),
            ('<form authority="rdamedia">computer</form>', False),
            # An unqualified form names no vocabulary and decides nothing.
            ("<form>electronic</form>", True),
            # 1 of 391 live records carries no form at all.
            ("", True),
        ],
    )
    def test_the_mods_form_says_what_the_marc_codes_say(self, form, expected):
        record = ElementTree.fromstring(
            '<mods xmlns="http://www.loc.gov/mods/v3">'
            f"<physicalDescription>{form}<extent>464 p.</extent>"
            "</physicalDescription></mods>"
        )

        assert metadata._loc_carrier_is_book(record) is expected

    def test_a_cd_rom_reaches_the_member_without_the_form_test(self):
        """10 of the 30 records this refuses name a CD-ROM, 6 of them in one
        spelling, `1 CD-ROM : sd., col. ; 4 3/4 in. + 1 guide (14 p. : ill. ; 12
        cm.)`. No alternative in `bibliographic._DISC_FORMS` matches any of the 10 in any
        language: `CD-ROM` is missing from it in English too.

        The extent below is a third live spelling, which occurs once.
        """
        extent = "1 CD-ROM : sd., col. ; 4 3/4 in. + 1 guide (14 p.)"
        assert bibliographic.is_physical_book(extent, "Clean Code")

        mods = ElementTree.fromstring(
            '<mods xmlns="http://www.loc.gov/mods/v3">'
            "<typeOfResource>text</typeOfResource>"
            "<titleInfo><title>Clean Code</title></titleInfo>"
            '<physicalDescription><form authority="marcform">electronic</form>'
            f"<extent>{extent}</extent></physicalDescription></mods>"
        )

        assert _loc_record(mods, source="loc") is None


#: The expression the BnF publisher rule used to be, kept as the oracle the
#: linear rule is held to. **Here and nowhere in the application**, which is the
#: point: it is quadratic on a run of `(` or of spaces.
_BNF_PLACE: Final = re.compile(r"\s*\([^)]*\)\s*$")


class TestACatalogueOrderNameBlankOnceFlippedIsNotCredited:
    """`flip_catalogue_name(", 1901-1990")` is the empty string: a name that is
    only life dates is not blank as served and is blank once flipped."""

    def test_a_bnf_creator_blank_once_flipped_leaves_no_empty_name_in_the_credit_line(self):
        assert metadata._bnf_authors([", 1901-1990", "Doe, Jane"]) == "Jane Doe"

    def test_a_loc_name_blank_once_flipped_leaves_no_empty_name_in_the_credit_line(self):
        record = ElementTree.fromstring(
            '<mods xmlns="http://www.loc.gov/mods/v3">'
            "<name><namePart>, 1901-1990</namePart></name>"
            "<name><namePart>Doe, Jane</namePart></name></mods>"
        )

        assert metadata._loc_authors(record) == "Jane Doe"


class TestAnOpenLibrarySearchRowReadsEachArrayAsStrings:
    @pytest.mark.asyncio
    async def test_an_open_library_author_name_sent_as_one_string_credits_nobody_rather_than_its_letters(
        self,
    ):
        """A bare string iterates as its letters, so this stored `F, r, a, n, k,
        H, e, r, b, e, r, t`. Refused whole, as `google_books.strings` refuses
        Google's `authors` sent the same way."""
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith="https://openlibrary.org/search.json").mock(
                return_value=httpx.Response(
                    200, json={"docs": [{"title": "Dune", "author_name": "Frank Herbert"}]}
                )
            )
            [row] = await metadata._open_library_search("dune", 1)

        assert row.author is None

    @pytest.mark.asyncio
    async def test_an_open_library_row_whose_arrays_hold_no_strings_is_still_a_row(self):
        """Each of these raised and failed the whole search: a publisher that
        is a number, a language list holding one, and an isbn that is one."""
        doc = {"title": "Dune", "publisher": 7, "language": [3], "isbn": 9}
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith="https://openlibrary.org/search.json").mock(
                return_value=httpx.Response(200, json={"docs": [doc]})
            )
            [row] = await metadata._open_library_search("dune", 1)

        assert (row.publisher, row.language, row.isbn) == (None, None, None)


class TestTheBnfPublisherRuleIsLinear:
    """`metadata._without_trailing_place`, which replaced a quadratic expression.

    **No property sees time**, and none is built: `docs/decisions.md` refuses a
    wall clock deadline. So the two halves are held separately. The generated
    one holds the answer to the old expression's on every value; the named one
    is sized so the old form cannot finish inside the suite's per test ceiling,
    which is how it was red before the fix and is not a timing assertion.
    """

    @pytest.mark.property
    @given(
        publisher=st.text(
            st.sampled_from(["(", ")", " ", "\t", "\n", "\u00a0", "a", "Z", ","]),
            max_size=24,
        )
        | st.text(max_size=24)
    )
    def test_it_answers_what_the_expression_answered(self, publisher):
        """Drawn over the expression's own units, the characters it treats
        differently, plus anything, so a disagreement is reachable rather than
        sampled for. Exact, never a predicate: the rule's whole job is one
        string."""
        assert metadata._without_trailing_place(publisher) == (_BNF_PLACE.sub("", publisher).strip())

    def test_the_leftmost_parenthesis_after_the_last_closed_one_is_where_it_cuts(self):
        """The input on which the obvious linear form, the last `(`, differs
        from the expression. The expression's leftmost match wins."""
        assert metadata._without_trailing_place("Z ((a)") == "Z"
        assert metadata._without_trailing_place("Minard, Lettres modernes (Paris)") == (
            "Minard, Lettres modernes"
        )

    @pytest.mark.parametrize("unit", ["(", " "])
    def test_a_publisher_as_long_as_a_response_is_read_in_one_pass(self, unit):
        """A run of one unit filling a whole response, through the decoder.

        The two shapes the old expression backtracked on, each followed by the
        one character that keeps its match alive longest. At this length it
        cost of the order of an hour on the event loop; the publisher is then
        too wide for its column, so the record keeps its title and drops it.
        """
        run = unit * (fetch.MAX_RESPONSE_BYTES - 400)
        element = ElementTree.fromstring(
            '<record xmlns:dc="http://purl.org/dc/elements/1.1/">'
            "<dc:title>Un livre</dc:title>"
            f"<dc:publisher>Z{run}(x</dc:publisher></record>"
        )
        record = metadata.READERS[decoders.Reader.DUBLIN_CORE](
            element, decoders.Decoding(source="bnf", reader=decoders.Reader.DUBLIN_CORE)
        )
        assert record is not None
        assert record.title == "Un livre"
        assert record.publisher is None


@dataclass(frozen=True)
class CatalogueAnswer:
    """An SRU response as a spec: its records, some free text, and its charset.

    Drawn by the property in `TestACatalogueAnswerIsReadOrRefusedByName` and
    rebuilt by `a_catalogue_answer` in every named case it printed.
    """

    records: tuple[Node, ...]
    #: Text placed in the envelope outside any record, where a surrogate is drawn.
    extra: str
    #: The charset the response is labelled with and written in.
    charset: str
    #: How deep a chain of elements inside the free text's element goes.
    nest: int = 0
    #: How many empty siblings that element carries.
    width: int = 0


def a_catalogue_answer(answer: CatalogueAnswer) -> fetch.Fetched:
    """The response the spec describes, as the transport hands it to a lookup.

    **Built at the `fetch.Fetched` seam and never as a `str`**: a door reading
    `.text` can only ever see what that decoding produces, and a string drawn
    directly reaches values it cannot, which would be counterexamples to
    nothing.
    """
    inner = "".join(
        "<record><recordData>"
        f'<collection xmlns="{marc_fields.NAMESPACE}">{xml_of(record)}</collection>'
        "</recordData></record>"
        for record in answer.records
    )
    text = (
        '<searchRetrieveResponse xmlns="http://www.loc.gov/zing/srw/">'
        f"<numberOfRecords>{len(answer.records)}</numberOfRecords>"
        f"<records>{inner}</records>"
        + xml_of(Node("extraResponseData", text=answer.extra, nest=answer.nest, width=answer.width))
        + "</searchRetrieveResponse>"
    )
    return fetch.Fetched(200, encoded(text, answer.charset), answer.charset)


#: The Unicode category of a surrogate, named as a category for the reason
#: `strategies.INVISIBLE_CATEGORIES` gives.
SURROGATES: Final[tuple[Literal["Cs"]]] = ("Cs",)

#: A catalogue's answer, drawn: MARC records, free text that sometimes carries
#: a surrogate, and a charset.
#:
#: **The surrogate is drawn around ordinary text rather than as one more
#: character of it.** Alternated with `xml_characters` inside one `text`, it was
#: never drawn: measured, none in 400 draws. Hypothesis merges a union of
#: character strategies, and the UTF-8 filter on one side reaching the other is
#: the likely reason; it was not traced further.
CATALOGUE_ANSWERS: Final = st.builds(
    CatalogueAnswer,
    records=st.lists(marc_records(), max_size=2).map(tuple),
    extra=st.text(xml_characters(), max_size=8)
    | text_around(st.text(st.characters(categories=SURROGATES), min_size=1, max_size=2), padding=4),
    charset=charsets(),
    # The envelope and the free text's element are two levels of the bound.
    nest=depths(xml_parse.MAX_DEPTH - 2),
    width=widths(),
)

#: Every seeded SRU target that answers a lookup, and every one that answers a
#: search, in a fixed order so a printed counterexample names the same row.
_SRU_LOOKUPS: Final = sorted(
    (
        target
        for target in targets.SEEDED.values()
        if target.transport is targets.Transport.SRU and target.can(Capability.ANSWERS_ISBN)
    ),
    key=lambda target: target.source.value,
)
_SRU_SEARCHES: Final = sorted(
    (
        target
        for target in targets.SEEDED.values()
        if target.transport is targets.Transport.SRU and target.can(Capability.ANSWERS_TITLE_SEARCH)
    ),
    key=lambda target: target.source.value,
)


#: Every seeded Z39.50 target that answers a lookup, PORBASE's UNIMARC among
#: them, in the same fixed order.
_Z3950_LOOKUPS: Final = sorted(
    (
        target
        for target in targets.SEEDED.values()
        if target.transport is targets.Transport.Z3950 and target.can(Capability.ANSWERS_ISBN)
    ),
    key=lambda target: target.source.value,
)


def _rendered_records(row: targets.Target) -> SearchStrategy[tuple[z3950.Record, ...]]:
    """What the client hands this row's door: drawn records in the row's own
    syntax, UNIMARC over the tags the crosswalk converts where the row asks
    for it, each written in a drawn charset where the client renders UTF-8."""
    syntax = row.z3950_target.syntax
    records = (
        marc_records(tags=sorted({*metadata._UNIMARC_FIELDS, "106"}), title_tag="200")
        if syntax is z3950.Syntax.UNIMARC
        else marc_records()
    )
    namespaced = records.map(
        lambda record: dataclasses.replace(record, attrs=(("xmlns", marc_fields.NAMESPACE),))
    )
    return st.lists(
        st.builds(
            lambda record, charset: z3950.Record(
                syntax=syntax, reported=syntax.value, raw=encoded(xml_of(record), charset)
            ),
            namespaced,
            charsets(),
        ),
        max_size=2,
    ).map(tuple)


def z3950_asked(row: targets.Target, rendered: tuple[z3950.Record, ...]) -> metadata.Lookup:
    """What one Z39.50 lookup answers when the client hands over these records.

    Patched with `mock` for the reason `asked` gives. Zero records is zero
    hits, the miss, so the ISBN-10 retry is asked on its row too.
    """
    client = FakeClient(session=FakeSession(hits=len(rendered), records=list(rendered)))
    with mock.patch.object(z3950, "_default_client", return_value=client):
        return asyncio.run(metadata._z3950_lookup(row, "9789722040801", deadline=None))


def _parses(response: fetch.Fetched) -> bool:
    """Whether the catalogue parse builds a tree from this response's text."""
    try:
        _parsed(response.text)
    except ElementTree.ParseError:
        return False
    return True


def asked(
    response: fetch.Fetched, looked_up: targets.Target, searched: targets.Target
) -> tuple[metadata.Lookup, list[Record]]:
    """What one SRU lookup and one SRU search answer when this is the response.

    Patched with `mock` rather than `monkeypatch` because a generated test may
    not take a function scoped fixture: every example would share one.
    """

    async def get_once(*_args: object, **_kwargs: object) -> fetch.Fetched:
        return response

    with mock.patch.object(fetch.Admitted, "get_once", get_once):
        lookup = asyncio.run(metadata._sru_lookup(looked_up, "9783161484100", None, deadline=None))
        found = asyncio.run(metadata._sru_search(searched, "der zauberberg", 5, None, deadline=None))
    return lookup, found


def _coverage_traces_this_process() -> bool:
    """Whether a coverage tracer watches this process: `sys.monitoring`'s
    coverage tool, which coverage.py's default core on 3.14 takes, or a
    `sys.settrace` tracer, which its other cores install."""
    return sys.gettrace() is not None or sys.monitoring.get_tool(sys.monitoring.COVERAGE_ID) is not None


def _assert_peak_inside(got: Answered[object], bound: int) -> None:
    """Hold a door's traced peak to its bound; under a coverage tracer, its
    warm call's alone.

    **Under coverage a first call's peak is partly the tracer's.** The tracer
    allocates as it first meets each code object and branch, inside the call
    `tracemalloc` traces, so a first call through a door the run had not yet
    reached peaked at 526,003 bytes on `oszk` with zero records, against a
    floor of 262,144, and at 2,052,832 on an SRU lookup of 180 bytes. The
    second call meets nothing new: over this class under `--cov` it spent at
    most 625,728 bytes less than the first, against 10,373 in a plain run
    (measured 2026-11-26). So the per byte bound holds in every run, the
    merged gate's `--cov` run included, and a property lets the first call's
    check for state kept per input go under coverage, which the fixed inputs
    of `_assert_inside_the_bound` hold in every run. Raising the bound to fit
    the tracer instead would let a door grow eightfold unnoticed.
    `test_only_a_coverage_run_lets_the_first_call_go` holds which runs those are.
    """
    assert (got.warm if _coverage_traces_this_process() else got.peak) <= bound


class TestACatalogueAnswerIsReadOrRefusedByName:
    """The catalogue response path: an SRU lookup and an SRU search, which
    declare no refusal at all. Any exception out of either is a 500 that, through
    the fan out's `gather`, costs every other source's answer too."""

    @pytest.mark.property
    @given(
        answer=CATALOGUE_ANSWERS,
        looked_up=st.sampled_from(_SRU_LOOKUPS),
        searched=st.sampled_from(_SRU_SEARCHES),
    )
    def test_both_answer_and_neither_raises_inside_the_allocation_bound(self, answer, looked_up, searched):
        """**Generated at the `fetch.Fetched` seam, as `(bytes, charset)`**: the
        charset from the codec registry, weighted to the ones that decode to a
        lone surrogate, and the text built with one in it, which is the only
        way the class is reached. The value is the spec's: a search cannot
        answer more books than the response held."""
        response = a_catalogue_answer(answer)
        got = answer_of(asked, response, looked_up, searched, answers=tuple, refuses=None)
        assert got.value is not None
        lookup, found = got.value
        assert isinstance(lookup, metadata.Lookup)
        assert len(found) <= len(answer.records)
        # Per byte of the text the parser is handed, as the OPDS door's bound
        # is, never of the body on the wire: a body in `utf_32` is four times
        # its text, and dividing by it loosened this bound fourfold on every
        # draw of that charset.
        _assert_peak_inside(
            got,
            metadata.ALLOCATION_FACTOR * len(response.text.encode()) + xml_parse.ALLOCATION_FLOOR,
        )

    @pytest.mark.property
    @given(
        drawn=st.sampled_from(_Z3950_LOOKUPS).flatmap(
            lambda row: st.tuples(st.just(row), _rendered_records(row))
        )
    )
    def test_a_z3950_lookup_answers_and_does_not_raise_inside_the_allocation_bound(self, drawn):
        """The Z39.50 door's half, generated at the client seam: the records as
        `z3950.Record` values, UNIMARC on the row that asks for it. An escape
        here is the same 500 as at the SRU door, over a door with no TLS."""
        row, rendered = drawn
        got = answer_of(z3950_asked, row, rendered, answers=metadata.Lookup, refuses=None)
        assert got.value is not None
        _assert_peak_inside(
            got,
            metadata.ALLOCATION_FACTOR * sum(len(record.raw) for record in rendered)
            + xml_parse.ALLOCATION_FLOOR,
        )

    def test_only_a_coverage_run_lets_the_first_call_go(self, request: pytest.FixtureRequest):
        """Or a tracer some other run installs would let the first call go in
        the guard runs too, and a run under `--cov` whose tracer this no longer
        recognised would fail the bound on the tracer's allocations."""
        assert _coverage_traces_this_process() is bool(request.config.getoption("cov_source", default=None))

    def test_the_z3950_property_reaches_a_unimarc_row_and_a_record_it_reads(self):
        """Or the UNIMARC reader, the one PORBASE drives, is outside the property.
        A record the reader reads is not found unless it claims the ISBN, so
        this asks for a record read at all rather than for a book."""
        assert any(row.z3950_target.syntax is z3950.Syntax.UNIMARC for row in _Z3950_LOOKUPS)
        witness(
            _rendered_records(targets.SEEDED[CatalogueSource.PORBASE]),
            lambda rendered: (
                bool(rendered)
                and z3950_asked(targets.SEEDED[CatalogueSource.PORBASE], rendered).outcome
                is not Outcome.UNAVAILABLE
            ),
            reaches="a UNIMARC record handed to the reader rather than refused before it",
        )

    def test_the_generator_still_reaches_a_charset_that_yields_a_lone_surrogate(self):
        """Asked of the raw decode the seam repairs, which is the input the class
        is about; after the repair no `.text` carries one, by construction."""
        witness(
            CATALOGUE_ANSWERS,
            lambda answer: (
                any(
                    0xD800 <= ord(character) <= 0xDFFF
                    for character in a_catalogue_answer(answer).content.decode(answer.charset, "replace")
                )
                if answer.charset != "idna"
                else False
            ),
            reaches="a response whose charset decodes to a lone surrogate",
        )

    def test_the_generator_still_reaches_a_wide_response_parsed(self):
        """The builder's positive control at this door is a wide element
        reaching the parse, asked of what the parse did: a wide response the
        charset garbles is refused before any element is built."""
        witness(
            CATALOGUE_ANSWERS,
            lambda answer: answer.width > 0 and _parses(a_catalogue_answer(answer)),
            reaches="a response carrying `WIDE` empty siblings, parsed",
        )

    def test_the_generator_still_reaches_a_book_found_by_a_search(self):
        witness(
            st.tuples(CATALOGUE_ANSWERS, st.sampled_from(_SRU_SEARCHES)),
            lambda pair: bool(asked(a_catalogue_answer(pair[0]), _SRU_LOOKUPS[0], pair[1])[1]),
            reaches="a record a search reader accepts",
        )

    def test_a_charset_decoding_to_a_lone_surrogate_costs_one_source_nothing(self):
        """Was `UnicodeEncodeError` out of both functions. The literal the
        property printed against the tree before the fix: one surrogate, and a
        charset whose decoding hands it to the parser unpaired."""
        answer = CatalogueAnswer(records=(), extra="\ud800", charset="punycode")
        lookup, found = asked(
            a_catalogue_answer(answer),
            targets.SEEDED[CatalogueSource.BNA],
            targets.SEEDED[CatalogueSource.BNF],
        )
        assert lookup.outcome is Outcome.NOT_FOUND
        assert found == []

    def test_a_response_at_the_depth_bound_parses_and_one_deeper_is_refused(self):
        """The positive control for `xml_parse.MAX_DEPTH` at the catalogue parse,
        as a `ParseError`, which both SRU functions turn into an unavailable
        source rather than a 500."""
        depth = xml_parse.MAX_DEPTH
        assert _parsed("<a>" * depth + "</a>" * depth).tag == "a"
        with pytest.raises(ElementTree.ParseError, match="nested more than"):
            _parsed("<a>" * (depth + 1) + "</a>" * (depth + 1))

    def test_a_namespace_at_the_bound_parses_and_one_byte_longer_is_refused(self):
        """The positive control for `xml_parse.MAX_NAMESPACE` at the catalogue
        parse, refused as the depth bound is."""
        bound = xml_parse.MAX_NAMESPACE
        assert _parsed(f'<a xmlns:x="{"u" * bound}"/>').tag == "a"
        with pytest.raises(ElementTree.ParseError, match="namespace is longer"):
            _parsed(f'<a xmlns:x="{"u" * (bound + 1)}"/>')

    @staticmethod
    def _response_holding(fill: str) -> fetch.Fetched:
        """A search response whose one record carries `fill` among its fields."""
        text = (
            '<searchRetrieveResponse xmlns="http://www.loc.gov/zing/srw/">'
            "<numberOfRecords>1</numberOfRecords><records><record><recordData>"
            f'<collection xmlns="{marc_fields.NAMESPACE}"><record>'
            '<datafield tag="245"><subfield code="a">T</subfield></datafield>'
            f"{fill}</record></collection>"
            "</recordData></record></records></searchRetrieveResponse>"
        )
        return fetch.Fetched(200, text.encode(), "utf-8")

    @staticmethod
    def _answer_and_bound(
        response: fetch.Fetched,
    ) -> tuple[Answered[tuple[metadata.Lookup, list[Record]]], int]:
        """One measured SRU lookup and search of this response, and its bound."""
        got = answer_of(
            asked,
            response,
            targets.SEEDED[CatalogueSource.BNA],
            targets.SEEDED[CatalogueSource.BNF],
            answers=tuple,
            refuses=None,
        )
        return got, metadata.ALLOCATION_FACTOR * len(response.text.encode()) + xml_parse.ALLOCATION_FLOOR

    def _assert_inside_the_bound(self, response: fetch.Fetched) -> None:
        """Hold the first call's peak as well, in every run, coverage included.

        **These fixed inputs are what catches a door keeping state per input
        under `--cov`**, where a property holds the warm call alone
        (`_assert_peak_inside`); a memo on the parse plus a per byte buffer was
        green in every `--cov` run without this. The tracer's cost to a first
        call fits their headroom: alone in a fresh `--cov` process, where the
        tracer meets the door on this call, one short element repeated peaked at
        1,243,455 bytes against 29,972,968 and bare elements at 17,176,205
        against 26,672,968 (measured 2026-11-26), over 9 MB of room where the
        largest first call cost of the tracer measured is 2,052,832. A test
        measures before it calls the parse itself, which would fill such a memo.
        """
        got, bound = self._answer_and_bound(response)
        assert got.peak <= bound

    def test_a_response_of_one_short_element_repeated_is_refused_inside_its_bound(self):
        """The shortest element carrying an attribute, which read whole cost
        37.5 times the response. Refused by `xml_parse.BYTES_PER_ATTRIBUTED`,
        as a `ParseError` like the bounds above."""
        response = self._response_holding('<e a=""/>' * 100_000)
        self._assert_inside_the_bound(response)
        with pytest.raises(ElementTree.ParseError, match="carries an attribute"):
            _parsed(response.text)

    def test_the_costliest_shape_found_at_the_bound_is_read_inside_its_bound(self):
        """**The shape `metadata.ALLOCATION_FACTOR` is measured on**, as
        `opds.ALLOCATION_FACTOR`'s is, after one character above U+FFFF: this
        door decodes the response inside the call, and that character makes
        the whole text four bytes a character."""
        shape = '<e a=""/>Ā<x/>Ā<x/>Ā'
        assert len(shape) == xml_parse.BYTES_PER_ATTRIBUTED
        response = self._response_holding("\U0001d400" + shape * 45_000)
        got, bound = self._answer_and_bound(response)
        # At its bound by design, so it holds the warm call under coverage as a
        # property does: alone in a fresh `--cov` process its peak was 34,060,467
        # against 34,428,100, too close for the tracer's cost (measured 2026-11-26).
        _assert_peak_inside(got, bound)
        assert _parses(response)

    def test_a_response_of_bare_elements_is_read_inside_the_bound_by_a_dublin_core_search(self):
        """**The Dublin Core search walked to each record through ElementPath's
        `..`**, which maps every element of the tree to its parent first, so
        bare elements cost 35 times their size through it and 21 through every
        other reader."""
        self._assert_inside_the_bound(self._response_holding("<e/>" * 200_000))

    def test_a_dublin_core_search_finds_parents_in_the_order_element_path_does(self):
        """`_parents_of` stands in for `findall(".//t/..")`, which yields each
        parent at its first `t` in document order: here a nested parent's `t`
        comes before its enclosing parent's own, and the root holds one too."""
        root = ElementTree.fromstring("<r><p><q><t/></q><t/><t/></p><t/><s/></r>")
        assert [element.tag for element in metadata._parents_of(root, "t")] == [
            element.tag for element in root.findall(".//t/..")
        ]
        assert [element.tag for element in metadata._parents_of(root, "t")] == ["q", "p", "r"]


class TestEverySourceSetsTheIsbnItWasAskedFor:
    """`catalogue.Record.as_lookup()`'s guarantee, as a test rather than a docstring.

    **That docstring is a tripwire and it fired once.** It says a `Record` with
    no `isbn` makes `BookLookup(**record.as_lookup())` raise, that `lookup_isbn`
    catches no `ValidationError`, and that the response would therefore be a
    500. Nothing enforces it: the return type is `dict[str, Any]`, so mypy sees
    no requirement, and the guarantee lives in the adapters. It ended "a fifth
    lookup source that leaves `isbn` unset is the change that turns this
    paragraph into a defect", and on 2026-08-27 the ÖNB was that fifth source.

    It fired because somebody wrote the **trigger** down rather than only the
    count. It should not have to fire twice. The standing rule here is that a
    mechanically detectable finding becomes a test, and this one is: every value
    that answers a lookup reaches one door, `metadata._lookup_one`, so
    driving each of them with a body that resolves and asserting the record
    carries the ISBN asked for covers all five at once.

    **Parametrised over `metadata._lookup_one` itself, not over a list written here**, which
    is the whole point: a sixth source is covered the moment it is registered,
    and a sixth source with no response body below fails this file rather than
    being silently skipped. Without that, arming the guarantee depends on
    somebody adding a source in `metadata.py` and happening to read a docstring
    in `catalogue.py`. That is the same distance that let five copies of six
    stale figures sit in `test_fetch.py`.

    **What this asserts is the invariant, not the mechanism, and that boundary
    was measured rather than assumed.** Five mutations were tried. Making
    `_open_library` or `_google_books` stop passing the argument fails here, and
    so does registering a sixth source with no body. Making the **MARC**
    adapters pass `None` instead of the argument does **not**, and that is
    correct rather than a hole: all three MARC lookups filter their candidates
    through `Fields.claims_isbn` first, so a record that reaches the parser is
    guaranteed to carry a matching 020, and `_dnb_record` falls back to the
    record's own `Fields.isbn`, which supplies the same canonical value. Two
    independent mechanisms satisfy the invariant on those paths, and the
    invariant is what `as_lookup()` needs. A test that failed
    there would be pinning which of the two ran, which is not the guarantee and
    would break on a legitimate refactor.
    """

    ISBN = "9780743273565"

    #: One resolving response per source, keyed by its name in `metadata._lookup_one`.
    #:
    #: Each is the smallest body that reaches `Outcome.FOUND` for that adapter,
    #: because what is under test is which field the record carries rather than
    #: how richly it parses.
    #:
    #: **No body carries the canonical ISBN-13 anywhere**, which is what makes
    #: the assertion discriminating rather than circular. The JSON sources carry
    #: no identifier at all. The MARC sources cannot do that, because
    #: `Fields.claims_isbn` refuses a record whose own 020 does not name the ISBN
    #: asked for, so their 020 carries the **ISBN-10** form, `0743273567`. That
    #: satisfies the identity check, which canonicalises both sides, while
    #: leaving `9780743273565` obtainable only from the argument. A first draft
    #: of this class omitted the 020 entirely and two of the five adapters
    #: correctly reported NOT_FOUND.
    # `tuple[str, httpx.Response]`, not `object`: the values are unpacked as
    # `host, response` at three call sites, and `object` is not iterable.
    def _bodies(self) -> dict[str, tuple[str, httpx.Response]]:
        marc = _marc(
            '<record xmlns="http://www.loc.gov/MARC21/slim">'
            "<leader>01533nam a2200505 c 4500</leader>"
            '<datafield tag="020" ind1=" " ind2=" ">'
            '<subfield code="a">0743273567</subfield></datafield>'
            '<datafield tag="245" ind1="1" ind2="0">'
            '<subfield code="a">The Great Gatsby</subfield></datafield>'
            '<datafield tag="264" ind1=" " ind2="1">'
            '<subfield code="c">1925</subfield></datafield>'
            '<datafield tag="300" ind1=" " ind2=" ">'
            '<subfield code="a">218 S.</subfield></datafield>'
            "</record>"
        )
        oenb = _oenb_envelope(
            '<record xmlns="http://www.loc.gov/MARC21/slim">'
            "<leader>01533nam a2200505 c 4500</leader>"
            '<datafield tag="020" ind1=" " ind2=" ">'
            '<subfield code="a">0743273567</subfield></datafield>'
            '<datafield tag="245" ind1="1" ind2="0">'
            '<subfield code="a">The Great Gatsby</subfield></datafield>'
            '<datafield tag="264" ind1=" " ind2="1">'
            '<subfield code="c">1925</subfield></datafield>'
            '<datafield tag="300" ind1=" " ind2=" ">'
            '<subfield code="a">218 S.</subfield></datafield>'
            "</record>"
        )
        return {
            "dnb": (DNB, _xml(marc)),
            "k10plus": (K10PLUS, _xml(marc)),
            "oenb": (OENB, _xml(oenb)),
            "nlg": (NLG, _xml(marc)),
            # Dublin Core rather than MARC, and the identifier carries the
            # ISBN-10 so the assertion stays discriminating: `_nkp_claims_isbn`
            # canonicalises both sides, leaving the 13 digit form obtainable
            # only from the argument.
            "nkp": (
                NKP,
                _xml(
                    _nkp_envelope(
                        "<dc-record><type>text</type>"
                        "<identifier>0743273567</identifier>"
                        "<title>The Great Gatsby</title>"
                        "<date>1925</date>"
                        "<format>218 p.</format></dc-record>"
                    )
                ),
            ),
            # The Alma envelope, because that is what this source answers in,
            # and the ÖNB's record body, because the two share a profile. The
            # 020 carries the ISBN-10 for the reason the class docstring gives.
            "bne": (BNE, _xml(oenb)),
            # The BNE's reason, at a second Alma tenant.
            "bn_pl": (BN_PL, _xml(oenb)),
            # MARC21 in the SRU envelope every MARC target here answers in.
            "libris": (LIBRIS, _xml(oenb)),
            # The BNE's reason, at a third Alma tenant.
            "kb_dk": (KB_DK, _xml(oenb)),
            # The same, at an Alma network zone rather than an institution.
            "bibsys": (BIBSYS, _xml(oenb)),
            "melinda": (MELINDA, _xml(oenb)),
            # The NKP's envelope and dialect at a second target, with the
            # identifier in the ISBN-10 form for the reason above.
            "bna": (
                BNA,
                _xml(
                    _nkp_envelope(
                        "<dc-record><type>text</type>"
                        "<identifier>0743273567</identifier>"
                        "<title>The Great Gatsby</title>"
                        "<date>1925</date>"
                        "<format>218 p.</format></dc-record>"
                    )
                ),
            ),
            "bnu": (
                BNU,
                _xml(
                    _nkp_envelope(
                        "<dc-record><type>text</type>"
                        "<identifier>0743273567</identifier>"
                        "<title>The Great Gatsby</title>"
                        "<date>1925</date>"
                        "<format>218 p.</format></dc-record>"
                    )
                ),
            ),
            "open_library": (
                OPEN_LIBRARY,
                httpx.Response(200, json={"title": "The Great Gatsby"}),
            ),
            "google_books": (
                GOOGLE_BOOKS,
                httpx.Response(
                    200,
                    json={"items": [{"id": "gb-1", "volumeInfo": {"title": "The Great Gatsby"}}]},
                ),
            ),
        }

    @staticmethod
    def _records() -> dict[str, z3950.Record]:
        """One rendered record per Z39.50 source, the ISBN-10 in its own identifier field."""
        isbn10 = '<subfield code="a">0743273567</subfield></datafield>'
        marc21 = (
            '<record xmlns="http://www.loc.gov/MARC21/slim">'
            "<leader>01533nam a2200505 c 4500</leader>"
            f'<datafield tag="020" ind1=" " ind2=" ">{isbn10}'
            '<datafield tag="245" ind1="1" ind2="0">'
            '<subfield code="a">The Great Gatsby</subfield></datafield>'
            "</record>"
        )
        unimarc = SRU_PROBE_UNIMARC.format(identifier=f'<datafield tag="010" ind1=" " ind2=" ">{isbn10}')
        return {
            "sbn": z3950.Record(syntax=z3950.Syntax.MARC21, reported="USmarc", raw=marc21.encode()),
            "oszk": z3950.Record(syntax=z3950.Syntax.MARC21, reported="USmarc", raw=marc21.encode()),
            "snk": z3950.Record(syntax=z3950.Syntax.MARC21, reported="USmarc", raw=marc21.encode()),
            "porbase": z3950.Record(syntax=z3950.Syntax.UNIMARC, reported="Unimarc", raw=unimarc.encode()),
        }

    async def _asked(self, name: str, monkeypatch: pytest.MonkeyPatch) -> metadata.Lookup:
        """The lookup, with this source's body on whichever door its row names."""
        target = targets.SEEDED[CatalogueSource(name)]
        if target.transport is targets.Transport.Z3950:
            client = FakeClient(session=FakeSession(records=[self._records()[name]]))
            monkeypatch.setattr(z3950, "_default_client", lambda: client)
            return await metadata._lookup_one(target, self.ISBN, "a-key", credential=None)
        host, response = self._bodies()[name]
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            mock.get(url__startswith=host).mock(return_value=response)
            return await metadata._lookup_one(target, self.ISBN, "a-key", credential=None)

    def test_every_registered_source_has_a_body_here(self):
        """The arming step, and the reason this class is parametrised on `metadata._lookup_one`.

        A source that answers a lookup with no entry below would make the
        parametrised test skip it in silence. This turns that into a failure, so
        adding a source forces the question the `catalogue.py` docstring asks.
        """
        missing = sorted(set(sources.LOOKUP_SOURCES) - set(self._bodies()) - set(self._records()))
        assert not missing, (
            f"{missing} answers an ISBN lookup with no response body "
            "in this test. Add one, and check the new adapter sets `isbn` from "
            "the argument rather than from the record it parsed: see "
            "`catalogue.Record.as_lookup`."
        )

    @pytest.mark.asyncio
    @pytest.mark.parametrize("name", sorted(sources.LOOKUP_SOURCES))
    async def test_the_record_carries_the_isbn_the_source_was_asked_for(self, name, monkeypatch):
        result = await self._asked(name, monkeypatch)

        assert result.outcome is Outcome.FOUND, f"the {name} body no longer resolves, so this asserts nothing"
        assert result.record is not None
        assert result.record.isbn == self.ISBN

    @pytest.mark.asyncio
    @pytest.mark.parametrize("name", sorted(sources.LOOKUP_SOURCES))
    async def test_the_lookup_schema_accepts_what_each_source_produces(self, name, monkeypatch):
        """The other end of the same guarantee: the dictionary must build.

        `as_lookup()` names `isbn` as required and coerces only `title`, and
        `lookup_isbn` catches no `ValidationError`, so a record reaching here
        without an ISBN is a 500 rather than a bad answer. This constructs the
        model the route constructs.
        """
        result = await self._asked(name, monkeypatch)

        assert result.record is not None
        assert BookLookup(**result.record.as_lookup()).isbn == self.ISBN


#: How many orders are drawn at random, on top of the rotations below.
#:
#: **One property of its own, and breadth beyond it.** The rotations carry
#: position and precedence; what this buys and they cannot is adjacency. The
#: rotations are one circular arrangement cut twenty one ways, so all twenty one
#: put the same pairs **next to each other in the lookup chain**: one adjacency
#: per source, so 19 of the 342 ordered pairs, and the sample takes that to 342
#: of 342.
#:
#: **"Next to each other" means in the chain and never in the roster**, and the
#: two are different numbers: `bnf` and `loc` sit side by side at the end of
#: `DEFAULT_ORDER` and are never asked, so counting roster adjacencies with both
#: endpoints a lookup source gives 18 rather than 19. The chain is what `lookup`
#: walks, and it is what both tests below collect.
#:
#: Neither figure is left stated.
#: `test_the_rotations_are_one_circular_arrangement` recomputes the 19 from the
#: roster and `test_every_source_is_tried_next_to_every_other` the 342, so lowering
#: this constant fails rather than quietly staling the figures below.
#:
#: **It is not a coverage figure and must not be read as one**: the orders under
#: test reach a vanishing fraction of the distinct lookup chains the lookup
#: sources can be put in.
_SAMPLED_ORDERS = 200

#: Fixed, so a failure reproduces. A sample redrawn per run would make this class
#: red once and green on the re-run, with nothing in the tree saying which orders
#: were tried.
_SAMPLE_SEED = 0


def _rotations[T](roster: tuple[T, ...]) -> tuple[tuple[T, ...], ...]:
    """The family that carries both of this class's covering claims.

    Each member lands at each index exactly once, so a source is asked from
    every position it can hold; and rotating until a source leads puts it before
    every other, so every ordered pair is tried both ways round.

    **Rotating the roster rotates the lookup chain**, which is what makes those
    two sentences about the roster into sentences about what `lookup` sees.
    Filtering a rotated sequence and rotating a filtered one cut it in the same
    place, and what the filter drops is the two sources that answer no ISBN.

    **Its own function so the claim can be tested on it alone.** The claims held
    for the whole set with this deleted, because 200 sampled orders happen to
    cover every cell and every pair on their own, so a test over the whole set
    left this family at "a docstring says so". That is a reason to keep this
    function rather than a reason to trust the sampling: the
    sample reaches every cell and every ordered pair well inside
    `_SAMPLED_ORDERS`, so the margin it leaves is the roster's to spend and
    nothing recomputes it.
    `test_every_source_reaches_every_position_in_the_lookup_chain` and
    `test_every_pair_of_sources_is_tried_in_both_directions` read this, and
    `test_the_orders_asked_hold_every_rotation` is what ties it back to the set
    the class actually runs.
    """
    return tuple(roster[i:] + roster[:i] for i in range(len(roster)))


def _orders_worth_asking[T](roster: tuple[T, ...]) -> tuple[tuple[T, ...], ...]:
    """Bounded by the roster's length, where enumeration was bounded by its factorial.

    The rotations, which carry the position and the precedence claims, and a
    fixed sample, which carries one of its own, adjacency. See `_rotations` and
    `_SAMPLED_ORDERS`.

    **The reversed roster and its rotations were here and were measured out.**
    They cover no cell and no pair the rotations do not, and their only
    contribution, its mirrored **chain** adjacencies, is inside what the sample
    already reaches. A family kept for a property
    another family already carries is a reason a reviewer agrees with and a hole
    nobody looks at.

    `dict.fromkeys` rather than a set, so the rotations run before the sampled
    orders and a failure names a reproducible order first.
    """
    draw = random.Random(_SAMPLE_SEED)
    sampled = []
    for _ in range(_SAMPLED_ORDERS):
        one = list(roster)
        draw.shuffle(one)
        sampled.append(tuple(one))
    return tuple(dict.fromkeys(list(_rotations(roster)) + sampled))


#: Every order the class below asks `lookup` about.
ORDERS_UNDER_TEST = _orders_worth_asking(sources.DEFAULT_ORDER)


class TestNoOrderOfTheRosterFindsMoreBooks:
    """The chain asks every enabled source until one answers, so order is a schedule.

    **`sources.DEFAULT_ORDER`'s docstring rests on this and #115 measured it**, so
    it is pinned here rather than left as a sentence: over 500 domestic ISBNs,
    five candidate orders resolved the same 300. A test is the better half of
    that claim, because the survey measured the orders that were considered and
    this measures every position each source can hold.

    What it protects is a refusal. The cheap answer to "the chain misses books in
    Greece" is to reorder the list, and reordering cannot help: the only thing a
    reorder buys is latency and which records `_merge` folds. A future change
    that makes a hit depend on position, an early exit or a per tier deadline
    say, breaks this rather than quietly narrowing what the chain finds.

    **This enumerated the roster's permutations and no longer does.** Enumeration
    is factorial in the roster and the roster grows: a ninth source multiplied the
    work ninefold overnight and a tenth would have multiplied it again, with the
    enumeration on the suite's critical path. `ORDERS_UNDER_TEST` grows by one
    order per source rather than by a factor of the roster, which
    `test_the_order_set_grows_with_the_roster_and_not_with_its_factorial` holds.

    **What that gave up, stated rather than implied.** Kept: every source is
    asked from every index of the lookup chain, every ordered pair of sources is
    tried in both directions, and every ordered pair is tried next to each other
    in the lookup chain, that last one carried by the sample rather than by the
    rotations and asserted by `test_every_source_is_tried_next_to_every_other`.
    Given up: any failure that needs two sources in particular positions at once,
    beyond one preceding the other or sitting next to it in the chain. An early
    exit, a per tier deadline and a rule keyed on one source's position are each
    a claim about a single position, so each is still refused; a defect that
    loses a book only when the DNB leads **and** the NLG sits exactly two behind
    it turns on a **distance**, which nothing here varies deliberately, and is
    reached only if the sample happens on it.

    **Each holder is asked about a book in its own registration group, and #122
    is why.** `sources.SERVES_GROUPS` skips a national catalogue on the lookup
    path for a group outside its remit, so a source in the tail genuinely is
    unreachable for a foreign ISBN and the invariant above is now conditional on
    the remit rather than absolute. Handing every holder one English ISBN would
    make this class fail for two sources on a change that is deliberate, and
    hiding that by dropping those two rows would leave the strongest test of the
    order silently not covering them.

    **What that condition costs is measured and is zero.** A source may carry a
    remit only if it uniquely answers nothing outside it, which
    `test_no_source_with_a_remit_uniquely_answers_outside_it` recomputes from the
    committed sample. So the books this class is about are unaffected; what moved
    is which ISBN each of two sources has to be asked about to be reached at all.
    """

    #: One ISBN per holder, in a group that holder's remit reaches. Sources with
    #: no remit take the English one, which is outside both declared remits and
    #: therefore also proves the unrestricted ones are not filtered.
    ISBN = "9780306406157"
    ISBNS = {
        CatalogueSource.NLG: GREEK_ISBN,
        CatalogueSource.OENB: GERMAN_ISBN,
        CatalogueSource.BNU: URUGUAYAN_ISBN,
        CatalogueSource.BN_PL: POLISH_ISBN,
        CatalogueSource.KB_DK: DANISH_ISBN,
        CatalogueSource.SBN: ITALIAN_ISBN,
        CatalogueSource.PORBASE: PORTUGUESE_ISBN,
        CatalogueSource.OSZK: HUNGARIAN_ISBN,
        CatalogueSource.SNK: SLOVAK_ISBN,
    }

    def _plan(self, order: tuple[CatalogueSource, ...]) -> sources.Plan:
        return sources.parse({"sources": [{"source": name.value, "enabled": True} for name in order]})

    @staticmethod
    def _only(holder: CatalogueSource):
        """A `metadata._lookup_one` table where exactly one catalogue holds the book."""

        def make(name: CatalogueSource):
            async def answer(isbn: str, api_key: str) -> metadata.Lookup:
                if name is not holder:
                    return metadata.Lookup(metadata.Outcome.NOT_FOUND)
                return metadata.Lookup(
                    metadata.Outcome.FOUND,
                    record=Record(source=name.value, isbn=isbn, title="Held here"),
                    source=name.value,
                )

            return answer

        return {name: make(name) for name in sources.LOOKUP_SOURCES}

    @staticmethod
    def _no_cover_service(monkeypatch: pytest.MonkeyPatch) -> None:
        """No cover lookup, and the signature is mirrored rather than swallowed.

        conftest's reason: a stub that accepts anything keeps passing after the
        real one changes shape.
        """

        async def no_cover(
            raw_isbn: str, supplied: str | None = None, deadline: float | None = None
        ) -> str | None:
            return None

        monkeypatch.setattr(covers, "resolve", no_cover)

    @pytest.mark.asyncio
    @pytest.mark.parametrize("holder", sorted(sources.LOOKUP_SOURCES))
    async def test_a_source_is_found_from_every_position_it_can_hold(
        self,
        holder: CatalogueSource,
        monkeypatch: pytest.MonkeyPatch,
    ):
        """Parametrised on the holder, because a table where nothing answers
        would pass this with the chain deleted."""
        patch_lookup_adapters(monkeypatch, self._only(holder))
        self._no_cover_service(monkeypatch)
        isbn = self.ISBNS.get(holder, self.ISBN)
        first_asked = set()
        for order in ORDERS_UNDER_TEST:
            metadata.clear_cache()
            result = await metadata.lookup(isbn, access=access(self._plan(order), "a-key"))
            assert result.outcome is metadata.Outcome.FOUND, order
            # **`record.sources`, not `in result.source`.** That was a substring
            # match on a joined string, and `"dnb" in "oenb"` is True, so it
            # could not tell a DNB hit from an OENB one. Nothing was masked
            # because `_only` lets exactly one source answer, which is the kind
            # of accident that stops being one after an edit.
            assert result.record is not None
            assert holder.value in result.record.sources, order
            first_asked.add(result.attempts[0][0])
        # **Anti vacuity, and it is the assertion that makes the loop mean
        # something.** Everything above passes on an implementation that ignores
        # the plan and asks all of them, and on a `parse` that returns
        # `DEFAULT_PLAN` for every input.
        #
        # **The whole set and not `> 1`, and it is derived rather than counted.**
        # `attempts[0]` is the first member of the gathered tier, and
        # `lookup_together` refuses a metered source whatever position it holds,
        # so the sources that can be asked first are exactly these. Requiring all
        # of them is what makes this fail when the orders stop reaching index
        # zero, which a threshold of two would not notice.
        assert first_asked == set(sources.LOOKUP_SOURCES) - sources.METERED

    def test_every_source_reaches_every_position_in_the_lookup_chain(self):
        """The covering claim, recomputed from the rotations rather than argued for.

        This is what replaced enumeration, so it is the half that has to be
        checkable: an early exit after the first tier, or a deadline that drops
        the tail, is caught only because some order puts the missed source there.
        """
        reached: dict[CatalogueSource, set[int]] = {}
        for order in _rotations(sources.DEFAULT_ORDER):
            for index, name in enumerate(self._plan(order).lookup_chain):
                reached.setdefault(name, set()).add(index)
        every_index = set(range(len(sources.LOOKUP_SOURCES)))
        assert {name: reached.get(name, set()) for name in sources.LOOKUP_SOURCES} == dict.fromkeys(
            sources.LOOKUP_SOURCES, every_index
        )

    @staticmethod
    def _every_ordered_pair() -> set[tuple[CatalogueSource, CatalogueSource]]:
        """The 72 ordered pairs of lookup sources, which two tests compare against.

        One expression rather than two, because the two tests differ in what
        they collect and not in what a complete answer looks like.
        """
        return {
            (one, other)
            for one in sources.LOOKUP_SOURCES
            for other in sources.LOOKUP_SOURCES
            if one is not other
        }

    def test_every_pair_of_sources_is_tried_in_both_directions(self):
        """The other covering claim: a rule keyed on one source preceding another
        is refused, because both directions are asked."""
        tried: set[tuple[CatalogueSource, CatalogueSource]] = set()
        for order in _rotations(sources.DEFAULT_ORDER):
            chain = self._plan(order).lookup_chain
            for position, earlier in enumerate(chain):
                tried.update((earlier, later) for later in chain[position + 1 :])
        assert tried == self._every_ordered_pair()

    def test_the_rotations_are_one_circular_arrangement(self):
        """What the sample is bought to fix, recomputed rather than stated.

        Rotating a cycle never changes which source follows which, so the
        rotations reach exactly one adjacency per source however many ways they
        are cut. **Asserted against the roster and not against a literal 7**,
        which is the difference between this figure and the one that was here: a
        number in prose stops being re-derived and starts being copied, and this
        one was copied under two readings at once.

        The unit is adjacency **in the lookup chain**. In the roster the answer
        is 18, because `bnf` and `loc` are adjacent and neither is ever asked, and
        that reading is the one to refuse: it counts positions `lookup` cannot
        see.
        """
        beside: set[tuple[CatalogueSource, CatalogueSource]] = set()
        for order in _rotations(sources.DEFAULT_ORDER):
            chain = self._plan(order).lookup_chain
            beside.update(itertools.pairwise(chain))
        assert len(beside) == len(sources.LOOKUP_SOURCES)
        assert beside < self._every_ordered_pair()

    def test_every_source_is_tried_next_to_every_other(self):
        """The sample's one purchase, recomputed rather than stated.

        The rotations are one circular arrangement cut twenty one ways, so all
        twenty one put the same 19 of the 342 ordered pairs next to each other in
        the chain, which `test_the_rotations_are_one_circular_arrangement` is
        what says; the other 323 come from the sample. Nothing else here notices
        `_SAMPLED_ORDERS` being lowered, and three figures in this module move
        with it.

        **A red here means the sample is too small for a roster that grew, not
        that the chain is broken**, and that is the one thing to know before
        chasing it: this is the only property the construction reaches
        statistically rather than by construction. At seed 0 and today's roster
        the sample reaches every adjacency inside `_SAMPLED_ORDERS`; re-derive the
        margin before lowering it, since no figure for it is kept.
        """
        beside: set[tuple[CatalogueSource, CatalogueSource]] = set()
        for order in ORDERS_UNDER_TEST:
            chain = self._plan(order).lookup_chain
            beside.update(itertools.pairwise(chain))
        assert beside == self._every_ordered_pair()

    def test_the_orders_asked_hold_every_rotation(self):
        """What ties the two covering tests above to the set this class runs.

        They read `_rotations`, so on their own they say nothing about
        `ORDERS_UNDER_TEST`: replacing it with a single order leaves both green.
        This is the other half, and it is a subset check rather than an equality
        because the sample is deliberately free to grow.
        """
        assert set(_rotations(sources.DEFAULT_ORDER)) <= set(ORDERS_UNDER_TEST)

    def test_the_order_set_grows_with_the_roster_and_not_with_its_factorial(self):
        """The cost bound, and it is the reason enumeration was dropped.

        **Bounded on both sides, because each side catches what the other
        cannot.** The upper bound fails if anything factorial comes back; a lower
        bound that a shrunk set would break is what the two covering tests above
        already are, and it is repeated here in the roster's own unit so this
        test is not a one way inequality that a smaller set passes.

        Driven over a range of sizes rather than the roster's own, because a
        bound checked at one point is a bound checked where it does not yet
        bite.
        """
        for size in range(len(sources.DEFAULT_ORDER), len(sources.DEFAULT_ORDER) + 12):
            count = len(_orders_worth_asking(tuple(range(size))))
            assert size <= count <= size + _SAMPLED_ORDERS, size

    @pytest.mark.asyncio
    async def test_a_tail_that_is_never_asked_would_fail_this(self, monkeypatch: pytest.MonkeyPatch):
        """The evasion for the covering set, run rather than argued.

        A per tier deadline that abandons the tail is the change this class
        exists to catch, and it is caught only if some order puts each source
        there. So drop the tail and require that **every** holder is missed by
        some order. It fails if the set shrinks back toward the roster's own
        order, which the covering tests would also catch, and unlike them it asks
        `lookup` rather than `Plan`.
        """
        monkeypatch.setattr(sources.Plan, "lookup_in_turn", lambda self, group: ())
        self._no_cover_service(monkeypatch)
        for holder in sorted(sources.LOOKUP_SOURCES):
            patch_lookup_adapters(monkeypatch, self._only(holder))
            isbn = self.ISBNS.get(holder, self.ISBN)
            missed = False
            for order in ORDERS_UNDER_TEST:
                metadata.clear_cache()
                result = await metadata.lookup(isbn, access=access(self._plan(order), "a-key"))
                if result.outcome is not metadata.Outcome.FOUND:
                    missed = True
                    break
            assert missed, holder

    @pytest.mark.asyncio
    async def test_a_source_no_order_reaches_would_fail_this(self, monkeypatch: pytest.MonkeyPatch):
        """The evasion, run rather than argued.

        A holder that is dropped from the plan is unreachable under **every**
        order, which is what the test above would look like if `parse` were
        losing a source. It has to fail, or the parametrised test is measuring
        that the chain answers rather than that the order does not matter.
        """
        patch_lookup_adapters(monkeypatch, self._only(CatalogueSource.OPEN_LIBRARY))
        metadata.clear_cache()
        without = sources.parse({"sources": [{"source": "open_library", "enabled": False}]})
        result = await metadata.lookup(self.ISBN, access=access(without, "a-key"))
        assert result.outcome is not metadata.Outcome.FOUND


class TestALibraryThatAsksNothing:
    """Every catalogue switched off is a real state, and it must not raise.

    **`asyncio.wait` refuses an empty set with `ValueError`**, so the fan out
    turned a title search into a 500 for exactly the library that had just used
    the new setting. It arrived with the fix for the sibling case: `lookup`
    learned to say "nothing was asked" and this path was left to find out.

    The routes refuse before they get here, with a 409 naming the setting. This
    is the layer under that, and it is tested separately because a caller
    passing a plan by hand is not a caller that consulted the settings table.
    """

    @staticmethod
    def _nothing_on() -> sources.Plan:
        return sources.parse(
            {"sources": [{"source": source.value, "enabled": False} for source in sources.DEFAULT_ORDER]}
        )

    @pytest.mark.asyncio
    async def test_a_title_search_answers_nothing_rather_than_raising(self):
        assert await metadata.search("anything", access=access(self._nothing_on())) == []

    @pytest.mark.asyncio
    async def test_the_edition_candidates_answer_nothing_rather_than_raising(self):
        rows = await metadata.candidates("anything", isbn=ENGLISH_ISBN, access=access(self._nothing_on()))
        assert rows == []

    @pytest.mark.asyncio
    async def test_an_isbn_lookup_says_nothing_was_asked(self):
        """Distinct from "no catalogue has this book", which is a claim."""
        metadata.clear_cache()
        result = await metadata.lookup(ENGLISH_ISBN, access=access(self._nothing_on()))
        assert result.outcome is metadata.Outcome.NO_SOURCES
        assert result.attempts == []

    @pytest.mark.asyncio
    async def test_the_edition_cluster_is_not_asked_with_open_library_off(self):
        """Open Library is the only source of a cluster, so off means empty."""
        without = sources.parse({"sources": [{"source": "open_library", "enabled": False}]})
        assert await metadata.editions(ENGLISH_ISBN, 5, plan=without) == []


def _newcombe(first_hits: int, first_n: int, second_hits: int, second_n: int) -> tuple[float, float, float]:
    """The difference between two proportions and its 95% interval, as percentages.

    Newcombe's method 10, which builds the difference interval out of the two Wilson
    intervals rather than assuming normality, and is what every interval quoted in this
    docstring was computed with.
    """
    z = 1.959964

    def wilson(hits: int, total: int) -> tuple[float, float]:
        share = hits / total
        spread = 1 + z * z / total
        centre = (share + z * z / (2 * total)) / spread
        half = z * math.sqrt(share * (1 - share) / total + z * z / (4 * total * total)) / spread
        return max(0.0, centre - half), min(1.0, centre + half)

    first, second = first_hits / first_n, second_hits / second_n
    first_low, first_high = wilson(first_hits, first_n)
    second_low, second_high = wilson(second_hits, second_n)
    low = (first - second) - math.sqrt((first - first_low) ** 2 + (second_high - second) ** 2)
    high = (first - second) + math.sqrt((first_high - first) ** 2 + (second - second_low) ** 2)
    return 100 * (first - second), 100 * low, 100 * high


class TestTheLibraryOfCongressTableAgreesWithItself:
    """`metadata.title_search`'s docstring states six percentages and their fractions.

    **The measurement cannot be pinned and the arithmetic can.** Re-taking the numbers
    means asking a national library from the suite, which is a test that fails when that
    library is down. Recomputing a stated percentage from the stated fraction beside it
    needs no network at all, and it is the habit `test_serialisation`'s
    "the number in the docstring is the number it costs" already establishes here.

    **What this catches is the edit that changes one row and not the other**, which is the
    shape that made the sentence above the table wrong twice: a claim written in two places
    and corrected in one.

    **It is written to fail if its own subject is deleted**, because a docstring guard that
    goes vacuous is the recurring defect this repository has recorded twenty times. The
    table's shape is asserted before its contents are: two rows, six columns each, and the
    countries named in the order the prose then reasons about them.
    """

    #: The country columns, in the docstring's own left to right order, which the prose
    #: below the table depends on: it calls the first the only separated result and
    #: compares the fourth and sixth against the second and third.
    COUNTRIES = ("Uruguay", "Spain", "Italy", "Brazil", "Portugal", "Argentina")

    @staticmethod
    def _rows() -> tuple[list[str], list[str], list[str]]:
        """The table's three rows as cell lists: headings, fractions, percentages."""
        doc = metadata.title_search.__doc__ or ""
        lines = [
            [cell.strip() for cell in line.strip().strip("|").split("|")]
            for line in doc.splitlines()
            if line.strip().startswith("|")
        ]
        assert len(lines) == 4, f"expected a four line table, found {len(lines)}"
        return lines[0][1:], lines[2][1:], lines[3][1:]

    def test_the_table_is_still_there_and_still_the_shape_the_prose_reads(self):
        headings, fractions, percentages = self._rows()
        assert tuple(headings) == self.COUNTRIES
        assert len(fractions) == len(percentages) == len(self.COUNTRIES)

    def test_every_percentage_is_the_fraction_beside_it(self):
        _, fractions, percentages = self._rows()
        for country, fraction, stated in zip(self.COUNTRIES, fractions, percentages, strict=True):
            held, _, asked = fraction.partition("/")
            shown = float(stated.strip("*").rstrip("%"))
            assert round(100 * int(held) / int(asked), 1) == shown, (
                f"{country}: the docstring says {stated} and {fraction} is "
                f"{100 * int(held) / int(asked):.1f}%"
            )

    def test_uruguay_leads_the_table_it_is_named_for(self):
        """The prose calls it the only separated result, so it had better be the largest."""
        _, fractions, _ = self._rows()
        shares = [int(f.split("/")[0]) / int(f.split("/")[1]) for f in fractions]
        assert shares[0] == max(shares)

    def test_the_tier_line_is_word_for_word_what_was_measured(self):
        """The clause is pinned exactly, because it has been wrong twice and neither
        spelling names a country.

        **Matching country nouns does not see the mistake this guards against.** The
        first version of this test looked for `Spain` and `Portugal` in the line. Both
        times the line was wrong it was wrong **adjectivally**, "Spanish, Portuguese and
        Latin American printings", and `Spain` is not a substring of `Spanish`. Two
        mutations written by a second seat, adding "and Spanish printings" and "and
        Portuguese printings", walked straight past it.

        **The fix is not a longer word list**, which would leave Brazilian, Argentine,
        Argentinian, Italian, Iberian and Latin American behind it: that is the
        enumerating-guard shape this repository has paid for repeatedly. It is to pin the
        clause, so that **any** edit to it fails and whoever makes it re-derives the
        claim, which is what `test_fetch.py` does for the source count. An edit backed by
        a measurement updates one string here; an edit backed by nothing cannot.
        """
        doc = metadata.title_search.__doc__ or ""
        start = doc.index("**Tier two")
        clause = doc[start : doc.index(".", doc.index("ÖNB", start))]
        assert clause == (
            "**Tier two, free, regional:** the BnF for French, the Library of Congress\n"
            "for Uruguayan printings and for anything printed before ISBNs existed, the\n"
            "ÖNB for Austrian imprints, the NLG for Greek publishing"
        ), f"the tier two clause changed and nothing re-derived it:\n{clause!r}"

    #: Which columns each aggregate in the prose sums, by position in `COUNTRIES`.
    #:
    #: Named here rather than spelled inside a test, because the prose reasons about two
    #: groups and a subtraction and all three have to agree with the same table.
    _LATIN_AMERICA = (0, 3, 5)  # Uruguay, Brazil, Argentina
    _THE_TWO_DROPPED = (1, 2)  # Spain, Italy
    _LATIN_AMERICA_WITHOUT_URUGUAY = (3, 5)

    @staticmethod
    def _prose() -> str:
        """The docstring with every run of whitespace collapsed to one space.

        **Matched against this rather than the raw text, because a regex that knows
        where a sentence wraps breaks on any rewording that moves the wrap.** The
        aggregate sentence currently breaks between `+5.3` and `points`, and the first
        version of the test below encoded that position and failed on the unmutated
        docstring.
        """
        return " ".join((metadata.title_search.__doc__ or "").split())

    def _sum(self, fractions: list[str], columns: tuple[int, ...]) -> tuple[int, int]:
        pairs = [(int(fractions[i].split("/")[0]), int(fractions[i].split("/")[1])) for i in columns]
        return sum(p[0] for p in pairs), sum(p[1] for p in pairs)

    def test_the_aggregate_figures_recompute_from_the_table_too(self):
        """The sibling test pinned three derived figures and left seven, which is the
        defect it exists to describe, one subset across.

        **Measured by a second seat**, seven mutations against the previous version:
        changing `43/142`, `24/96`, `17/95`, `17.9%`, the aggregate `+5.3` and its `-6.5`
        bound all survived, and only the control was caught. Six of seven, every one
        recomputable from the two rows the test already parses.

        **So there is no unguarded figure left in this docstring.** Sixteen in total:
        six table percentages, and **ten derived from them**, being the Uruguay triple, the
        aggregate triple, the two aggregate fractions and the without-Uruguay pair. That is
        the claim, and it is what makes this test worth the ten lines rather than a note
        saying which figures are covered.

        That sentence said "ten in total" over a list summing to sixteen, folding the six
        percentages into a total that excluded them. Ten is the count of the **derived**
        figures alone, which is the number the finding above uses. **A note about a
        miscounted enumeration, miscounting its own.**
        """
        _, fractions, _ = self._rows()
        prose = self._prose()

        region = self._sum(fractions, self._LATIN_AMERICA)
        europe = self._sum(fractions, self._THE_TWO_DROPPED)
        difference, low, high = _newcombe(*region, *europe)
        stated = re.search(
            r"Latin America is (\d+)/(\d+) against Spain and Italy's (\d+)/(\d+), "
            r"\+(\d+\.\d) points, 95% Newcombe (-\d+\.\d) to \+(\d+\.\d)",
            prose,
        )
        assert stated is not None, "the docstring no longer states the aggregate sentence"
        assert (int(stated.group(1)), int(stated.group(2))) == region
        assert (int(stated.group(3)), int(stated.group(4))) == europe
        assert [round(v, 1) for v in (difference, low, high)] == [float(g) for g in stated.group(5, 6, 7)]

        rest = self._sum(fractions, self._LATIN_AMERICA_WITHOUT_URUGUAY)
        without = re.search(r"without Uruguay it is (\d+)/(\d+), or (\d+\.\d)%", prose)
        assert without is not None, "the docstring no longer states the without-Uruguay figure"
        assert (int(without.group(1)), int(without.group(2))) == rest
        assert round(100 * rest[0] / rest[1], 1) == float(without.group(3))

    def test_the_three_derived_figures_recompute_from_the_table(self):
        """The percentages were pinned and the numbers drawn from them were not.

        **That is exactly how they went wrong.** The prose stated +28.0 points and a
        Newcombe interval of +9.0 to +44.4, which is `26/50` against `12/50`: the flat
        sample size, from before the table was corrected to the denominators that actually
        answered. The six table percentages were guarded and these three were not, so the
        guard's own coverage had picked the case that was already right.
        """
        _, fractions, _ = self._rows()
        uruguay, spain = ((int(f.split("/")[0]), int(f.split("/")[1])) for f in fractions[:2])
        difference, low, high = _newcombe(*uruguay, *spain)
        stated = re.search(
            r"\+(\d+\.\d) points over Spain, 95% Newcombe \+(\d+\.\d) to \+(\d+\.\d)",
            self._prose(),
        )
        assert stated is not None, "the docstring no longer states the three figures"
        assert [round(v, 1) for v in (difference, low, high)] == [float(g) for g in stated.groups()], (
            f"the docstring says {stated.groups()} and the table gives "
            f"{difference:.1f}, {low:.1f}, {high:.1f}"
        )


class TestThePlaintextSourcesAreCounted:
    """The documented count of plaintext catalogues is derived, not written down.

    **This exists because the number went stale four times.** Each plaintext
    source that landed left the previous source's prose behind: when the Czech
    national library was added, `docs/legend.md` still said two,
    `docs/security.md` still named two, and a `metadata.py` docstring still said
    "the one catalogue here reached over plaintext HTTP". None of them failed
    anything, because a count in prose does not recount itself.

    So the set is recomputed from the module's own endpoint values and the docs
    are checked against it. A fifth plaintext source fails this test rather than
    quietly making three documents wrong.

    **Three sentences are checked and there were two**, which is the hole a
    critic found in the round that added the fourth source: `DOCUMENTS` named
    `backend/targets.py` and nothing here read the count in it, so that module
    stated three while the two documents beside it said four.

    **Two critics broke the first version of this class independently and it is
    worth recording how**, because every hole was in the guard rather than in its
    subject. It keyed on a `_*_URL` name, so a fourth endpoint spelled anything
    else passed. Its mutation test re-spelled the matching rule inline instead of
    calling it, so blanking the real rule left all five tests green. It scanned
    two files when the class docstring names three. And it matched a line at a
    time, so the retired sentence wrapped across two lines went unseen, which is
    the likely shape in a file that wraps prose at ninety five characters.
    """

    #: Number words as the docs spell them. Deliberately not a digit parse: the
    #: docs are prose and spell these out, and a test that accepted either would
    #: pass on a sentence no reviewer would let through.
    WORDS = {
        1: "one",
        2: "two",
        3: "three",
        4: "four",
        5: "five",
        6: "six",
        7: "seven",
        8: "eight",
        9: "nine",
    }

    #: The sentence that went stale, which names no number and so cannot be
    #: caught by counting words.
    RETIRED = "the one catalogue here reached over plaintext"

    #: Every file that states the count or the claim, checked as one list so a
    #: relapse cannot land in a document the tests happen not to read.
    DOCUMENTS = (
        "backend/targets.py",
        "docs/legend.md",
        "docs/security.md",
        "docs/decisions.md",
        "backend/metadata.py",
        "README.md",
    )

    @staticmethod
    def plaintext() -> dict[str, str]:
        """Every endpoint this module reaches without TLS, by constant name.

        **Every module level string starting `http://`, with no filter on the
        name.** The first version required the name to end `_URL`, which made the
        guard agree with a convention rather than with the code: an endpoint
        added as `_NKP_MIRROR_ENDPOINT` passed it, measured. Nothing enforces that
        spelling, so nothing may depend on it.

        The XML namespace URIs are not module level values here, so dropping the
        name filter costs nothing. Should one ever be added, this test fails and
        the fix is to name the exclusion, not to guess at a prefix again.

        **Two sources of endpoints now, and keeping the old one is the point.**
        The addresses became rows, so `targets.SEEDED` is where they are and a
        scan of `metadata`'s module namespace alone would find nothing and report
        zero plaintext sources with every document still saying three. The module
        scan is kept anyway, over the three modules that talk to a catalogue,
        because what it refused is a plaintext endpoint reintroduced as a
        constant beside the rows, and dropping it to follow the data would be a
        guard that got narrower in the round its subject moved.

        **A row counts unless it is `https://`**, because a `z3950://` address is
        plaintext too: the protocol here has no TLS form.
        """
        found = {
            f"{target.source.value}.base_url": target.base_url
            for target in targets.SEEDED.values()
            if not target.base_url.startswith("https://")
        }
        for module in (metadata, targets, google_books):
            found.update(
                {
                    f"{module.__name__}.{name}": value
                    for name, value in vars(module).items()
                    if isinstance(value, str) and value.startswith("http://")
                }
            )
        return found

    def test_a_z3950_row_is_counted_as_plaintext(self, monkeypatch):
        row = z3950_row()
        seeded: dict[CatalogueSource | RegisteredCatalogue | targets.AddedCatalogue, targets.Target] = dict(
            targets.SEEDED.items()
        )
        seeded[row.source] = row
        monkeypatch.setattr(targets, "SEEDED", seeded)
        assert self.plaintext()[f"{row.source.value}.base_url"] == row.base_url

    @staticmethod
    def mentions_only(text: str, phrase: str) -> bool:
        """Whether every occurrence of `phrase` opens a quotation rather than a claim.

        **The one rule, called by the check and by its own mutation test.** An
        earlier version spelled the regex inline in both places, so blanking the
        real rule left the mutation test passing on its own copy: it validated the
        idiom rather than the subject.

        **It does not pair quotes, and that is the point.** The version before
        this collapsed the whole document to one line and asked whether each
        occurrence fell inside a `"[^"]*"` span. Pairing quotes across a whole
        file is unbounded: `backend/metadata.py` holds 1,901 double quotes at odd
        parity, every string literal is a pair, and the gaps between pairs are
        wide enough to swallow a bare claim. Measured by planting the unquoted
        sentence at ten evenly spaced positions in each of the five documents:
        **6 of 50 went undetected**, five of them in `metadata.py`. Collapsing per
        paragraph instead brings that to 1 of 50. Asking what precedes the phrase
        brings it to **0 of 50**, and needs no pairing at all.

        So: a mention is an occurrence immediately preceded by `"` or a backtick,
        which is what quoting the retired sentence actually looks like. Anything
        else is the document saying it.

        **Whitespace is collapsed per paragraph** so a sentence wrapped across two
        lines is still seen; `docs/decisions.md` wraps prose at about ninety five
        characters and the retired sentence is forty six, so the wrapped form is
        the likely one and a line scoped match never sees it.

        **A quotation the phrase sits in the middle of reads as a claim here.**
        That is a false positive and it is the safe direction: it forces a
        rewording rather than hiding a relapse.
        """
        for paragraph in re.split(r"\n\s*\n", text):
            flat = " ".join(paragraph.split())
            index = flat.find(phrase)
            while index != -1:
                if index == 0 or flat[index - 1] not in '"`':
                    return False
                index = flat.find(phrase, index + 1)
        return True

    def test_the_set_is_the_nine_this_repository_has_accepted(self):
        """The guard's own subject, pinned.

        Without this the test passes on an empty set, which is what it would
        compute if every endpoint moved to HTTPS or was renamed.

        **The BNA and the BNU are the ones that carry a login**, which is a
        different exposure from the other seven rather than more of the same: a plaintext
        request that authenticates puts an `Authorization` header on the wire.
        `targets.SEEDED[CatalogueSource.BNA]` carries what that costs and why the
        library offers nothing else.
        """
        assert set(self.plaintext()) == {
            "loc.base_url",
            "nlg.base_url",
            "nkp.base_url",
            "bna.base_url",
            "bnu.base_url",
            "sbn.base_url",
            "porbase.base_url",
            "oszk.base_url",
            "snk.base_url",
        }

    def test_the_legend_states_the_current_count(self):
        legend = (BACKEND.parent / "docs" / "legend.md").read_text(encoding="utf-8")
        expected = self.WORDS[len(self.plaintext())]

        assert f"One of the {expected} sources reached without TLS" in legend

    def test_the_security_note_states_the_current_count(self):
        security = (BACKEND.parent / "docs" / "security.md").read_text(encoding="utf-8")
        expected = self.WORDS[len(self.plaintext())]

        assert f"the {expected} catalogues with no TLS endpoint" in security

    def test_the_targets_module_states_the_current_count(self):
        """The module the addresses live in, and it went stale unnoticed.

        `DOCUMENTS` has listed it all along, and the only thing read there was
        the retired sentence, so the count beside `SEEDED_ORIGINS` was wrong in
        the commit that added the fourth plaintext target while this class
        passed. A guard that reads two of the three places it names is two
        thirds of a guard.
        """
        module = (BACKEND / "targets.py").read_text(encoding="utf-8")
        expected = self.WORDS[len(self.plaintext())].capitalize()
        # **Whitespace collapsed and the comment marker with it**, which is the
        # lesson `mentions_only` records one method along: this file wraps prose
        # at about eighty characters behind a `#:`, so the sentence is split
        # across two lines and a raw substring never sees it. The first version
        # of this test read the raw text and failed on prose that was correct.
        flat = " ".join(module.replace("#:", " ").split())

        assert f"**{expected}** targets speak no TLS" in flat

    def test_no_document_asserts_a_single_plaintext_catalogue(self):
        """The retired sentence may be quoted, and may not be said.

        **This failed on its first run against the entry recording that the
        sentence was wrong.** `docs/decisions.md` quotes it while explaining that
        three catalogues were configured when it still read "one". A plain
        substring check cannot tell that apart from the claim itself.

        The rule is **use against mention**: a document saying the sentence in its
        own voice is a defect, one quoting it as an error is the record of the
        defect, and quotation marks separate them.
        """
        for relative in self.DOCUMENTS:
            text = (BACKEND.parent / relative).read_text(encoding="utf-8")

            assert self.mentions_only(text, self.RETIRED), (
                f"{relative} states the retired sentence rather than quoting it"
            )

    def test_the_use_against_mention_rule_still_refuses_the_bare_claim(self):
        """Or the test above passes on a document that does assert it.

        **Calls `mentions_only` rather than re-spelling it**, which is the whole
        point: the first version matched its own inline copy of the regex, so
        blanking the real rule left this green. A critic demonstrated that by
        replacing the pattern with `.*` and watching all five tests pass.

        The mutation that matters is not deleting the sentence, it is writing it
        unquoted, and writing it unquoted **across a line break**, which is how it
        would actually appear in a wrapped document.
        """
        stated = f"It is {self.RETIRED} HTTP, and that is fine."
        wrapped = "It is the one catalogue here reached over\nplaintext HTTP, and that is fine."
        mentioned = f'It said "{self.RETIRED} HTTP" and was wrong.'
        absent = "Nothing here says anything about that at all."

        assert not self.mentions_only(stated, self.RETIRED)
        assert not self.mentions_only(wrapped, self.RETIRED)
        assert self.mentions_only(mentioned, self.RETIRED)
        assert self.mentions_only(absent, self.RETIRED)


class TestACatalogueIsNotAskedAboutAForeignIsbn:
    """`sources.SERVES_GROUPS` reaching `lookup`, from the call site rather than
    from the plan.

    **The plan level tests cannot see any of this**, which is why the class
    exists. `Plan.lookup_together` takes no registration group, so an assertion
    that the tier is unfiltered is true by construction there and pins nothing;
    the thing that could go wrong is `lookup` deciding to filter the tier too,
    and only a call site test sees that.
    """

    @staticmethod
    def _plan(*names: str) -> sources.Plan:
        """A plan holding exactly these sources, **in the order given here**.

        The named ones lead, then every other source disabled. Ordering by
        `DEFAULT_ORDER` instead was the first version and it silently ignored the
        argument order: `_plan("oenb", "nlg", "dnb")` came back as the default
        order filtered, so a test meaning to put two restricted sources in the
        leading tier got the DNB in it and passed on a different plan than the
        one it named.
        """
        plan = sources.parse(
            {
                "sources": [{"source": name, "enabled": True} for name in names]
                + [
                    {"source": source.value, "enabled": False}
                    for source in sources.DEFAULT_ORDER
                    if source.value not in names
                ]
            }
        )
        assert [source.value for source in plan.asked] == list(names)
        return plan

    @staticmethod
    def _recording(asked: list[str]):
        """A `metadata._lookup_one` table where nothing answers and everything is recorded.

        Nothing answers on purpose: the chain then runs to the end and the list
        is every source the ISBN actually reached, rather than every source
        ahead of the first hit.
        """

        def make(name: CatalogueSource):
            async def answer(isbn: str, api_key: str) -> metadata.Lookup:
                asked.append(name.value)
                return metadata.Lookup(metadata.Outcome.NOT_FOUND)

            return answer

        return {name: make(name) for name in sources.LOOKUP_SOURCES}

    @pytest.fixture
    def asked(self, monkeypatch: pytest.MonkeyPatch) -> list[str]:
        seen: list[str] = []
        patch_lookup_adapters(monkeypatch, self._recording(seen))
        metadata.clear_cache()
        return seen

    @pytest.mark.asyncio
    async def test_a_national_catalogue_in_the_tail_is_skipped_for_a_foreign_isbn(self, asked: list[str]):
        await metadata.lookup(ENGLISH_ISBN, access=access(self._plan("dnb", "k10plus", "nlg", "oenb")))
        assert asked == ["dnb", "k10plus"]

    @pytest.mark.asyncio
    async def test_the_same_plan_asks_it_about_a_book_from_its_own_group(self, asked: list[str]):
        """The other half, and without it the test above passes on a `lookup`
        that never reaches the tail at all."""
        await metadata.lookup(GREEK_ISBN, access=access(self._plan("dnb", "k10plus", "nlg", "oenb")))
        assert asked == ["dnb", "k10plus", "nlg"]

    @pytest.mark.asyncio
    async def test_the_leading_tier_is_asked_whatever_the_isbn(self, asked: list[str]):
        """**The tier is gathered, so it costs its slowest member and not their
        sum**, measured in `sources.DEFAULT_ORDER` at 0.389s for the German pair
        against 0.388s for K10plus alone. There is no round trip to save, and
        filtering it would resize per ISBN the one cost bound `ALWAYS_ASKED`
        promises a household is fixed.

        Both restricted sources lead here and the ISBN is in neither remit, so a
        `lookup` that filtered the tier would ask nobody at all. The DNB behind
        them is unrestricted and is the arm that keeps this from passing on a
        `lookup` that never reaches the tail.
        """
        plan = self._plan("oenb", "nlg", "dnb")
        assert plan.lookup_together == (CatalogueSource.OENB, CatalogueSource.NLG)
        await metadata.lookup(ENGLISH_ISBN, access=access(plan))
        assert sorted(asked[: sources.ALWAYS_ASKED]) == ["nlg", "oenb"]
        assert asked[sources.ALWAYS_ASKED :] == ["dnb"]

    @pytest.mark.asyncio
    async def test_an_isbn_with_no_decodable_group_asks_everyone(self, asked: list[str]):
        """**Fail open.** `isbn.registration_group` returns None for a group the
        published ranges do not cover, and the answer to no claim is to ask
        everyone, because the alternative is a catalogue quietly not asked about
        a book it holds.
        """
        assert registration_group("9789999912341") is None
        await metadata.lookup("9789999912341", access=access(self._plan("dnb", "k10plus", "nlg", "oenb")))
        assert asked == ["dnb", "k10plus", "nlg", "oenb"]

    @pytest.mark.asyncio
    async def test_a_book_no_enabled_catalogue_serves_is_not_found_rather_than_unasked(
        self, asked: list[str]
    ):
        """**`NO_SOURCES` is a fact about the library and this is a fact about
        the book.** Its 409 tells a household it has switched every catalogue off
        and to go and switch one back on, which is the wrong sentence entirely
        for a full list that simply does not reach Spanish publishing. The
        outcome is read off `Plan.lookup_chain` rather than off `attempts` for
        exactly this, since the group rule made an empty `attempts` mean two
        different things.
        """
        # **Checked rather than assumed, because it was wrong.** The first
        # spelling of this ISBN failed its own checksum, so `lookup` returned
        # before asking anybody, `asked` was empty for that reason, and the
        # outcome assertion below passed on a lookup that never happened.
        spanish = "9788420471839"
        assert registration_group(spanish) == "978-84"
        result = await metadata.lookup(spanish, access=access(self._plan("nlg", "oenb")))
        assert asked == ["nlg", "oenb"]
        assert result.outcome is metadata.Outcome.NOT_FOUND

    @pytest.mark.asyncio
    async def test_a_library_with_every_catalogue_off_still_says_nothing_was_asked(self, asked: list[str]):
        """The arm that keeps the test above from deleting `NO_SOURCES`."""
        result = await metadata.lookup(ENGLISH_ISBN, access=access(self._plan()))
        assert asked == []
        assert result.outcome is metadata.Outcome.NO_SOURCES

    @pytest.mark.asyncio
    async def test_a_metered_source_with_a_remit_is_still_not_no_sources(
        self, asked: list[str], monkeypatch: pytest.MonkeyPatch
    ):
        """**The one case where reading the chain and reading `attempts` differ,
        made reachable.**

        On today's roster they agree: the leading tier is never filtered and
        holds a non metered chain member whenever one exists, and no metered
        source has a remit, so an empty `attempts` implies an empty chain. That
        makes `lookup`'s choice between them untestable and therefore
        unenforced, which is how a defensive branch comes to be deleted by
        somebody simplifying.

        One row makes them disagree. A metered source is barred from the tier
        whatever its position, so with it alone the tier is empty; give it a
        remit and a foreign ISBN empties the tail too, and `attempts` is empty
        while the library has a catalogue switched on. That is a fact about the
        book, and a 409 saying "switch a catalogue back on" would be the mistake
        `NO_SOURCES` exists to fix, pointed the other way.
        """
        monkeypatch.setattr(
            sources,
            "SERVES_GROUPS",
            {**sources.SERVES_GROUPS, CatalogueSource.GOOGLE_BOOKS: frozenset({"978-3"})},
        )
        plan = self._plan("google_books")
        assert plan.lookup_together == ()
        assert plan.lookup_chain == (CatalogueSource.GOOGLE_BOOKS,)
        result = await metadata.lookup("9788420471839", access=access(plan, "a-key"))
        assert asked == []
        assert result.outcome is metadata.Outcome.NOT_FOUND


class TestSearchingHarder:
    """The second action asks the slow catalogues, under its own deadline.

    **One spy reads both halves of the pair**, because the failure worth
    catching is the mismatched combination rather than either half: the long
    roster under the short deadline asks the slow catalogues and then cancels
    every one of them, which spends the requests and returns the rows the
    default search would have returned, with nothing in the answer to say so.

    `sources.SLOW_SEARCHES` is empty on the shipped roster, so every test here
    injects one. The ÖNB is what is injected, being the source the deadline is
    likeliest to drop today.
    """

    @pytest.fixture
    def fan_out(self, monkeypatch):
        """Records which catalogues were asked and under what budget."""
        asked: list[CatalogueSource] = []
        budgets: list[float] = []

        def recorder(name: CatalogueSource):
            async def adapter(query: str, limit: int, *rest: str) -> list[Record]:
                asked.append(name)
                return []

            return adapter

        # One door now, so the recorder replaces it and reads the source off
        # the row rather than off a table key. Same question as before: which
        # catalogues were asked, and under which deadline.
        async def door(
            target, query: str, limit: int, api_key: str, *, credential: Any = None
        ) -> list[Record]:
            return await recorder(target.source)(query, limit)

        monkeypatch.setattr(metadata, "_search_one", door)

        real = metadata._within_deadline

        async def spy(searches, deadline_seconds):
            budgets.append(deadline_seconds)
            return await real(searches, deadline_seconds)

        monkeypatch.setattr(metadata, "_within_deadline", spy)
        return asked, budgets

    @pytest.fixture
    def slow_oenb(self, monkeypatch):
        monkeypatch.setattr(sources, "SLOW_SEARCHES", frozenset({CatalogueSource.OENB}))

    @pytest.mark.asyncio
    async def test_the_default_search_asks_the_fast_roster_on_the_short_deadline(self, fan_out, slow_oenb):
        asked, budgets = fan_out
        await metadata.search("moby dick", access=access(sources.DEFAULT_PLAN, "key"))

        assert CatalogueSource.OENB not in asked
        assert set(asked) == set(sources.DEFAULT_PLAN.searched)
        assert budgets == [metadata.SEARCH_DEADLINE_SECONDS]

    @pytest.mark.asyncio
    async def test_searching_harder_asks_the_slow_one_on_the_long_deadline(self, fan_out, slow_oenb):
        asked, budgets = fan_out
        await metadata.search("moby dick", access=access(sources.DEFAULT_PLAN, "key"), harder=True)

        assert CatalogueSource.OENB in asked
        assert set(asked) == set(sources.DEFAULT_PLAN.searched_harder)
        assert budgets == [metadata.SEARCH_HARDER_DEADLINE_SECONDS]

    @pytest.mark.asyncio
    async def test_the_two_deadlines_are_not_the_same_number(self):
        """Or every test above passes on a build where the feature does nothing."""
        assert metadata.SEARCH_HARDER_DEADLINE_SECONDS > metadata.SEARCH_DEADLINE_SECONDS

    @pytest.mark.asyncio
    async def test_asking_harder_with_no_slow_catalogue_keeps_the_short_deadline(self, fan_out):
        """The rosters are equal, so the longer wait would buy nothing.

        `harder` is a query parameter and not a button: nothing obliges a caller
        to have pressed anything, and three times the wall clock for the
        identical fan out is a cost with no benefit on every install that has no
        slow catalogue, which is every install today.
        """
        asked, budgets = fan_out
        await metadata.search("moby dick", access=access(sources.DEFAULT_PLAN, "key"), harder=True)

        assert set(asked) == set(sources.DEFAULT_PLAN.searched)
        assert budgets == [metadata.SEARCH_DEADLINE_SECONDS]

    @pytest.mark.asyncio
    async def test_a_second_harder_search_runs_the_ordinary_one_instead(
        self, fan_out, slow_oenb, monkeypatch
    ):
        """The slot is never waited for. See `metadata._HARDER_AT_ONCE`.

        A queue here would hold a database connection for the length of the
        wait, so the second caller gets a true fast answer rather than a slow
        turn in a line.
        """
        asked, budgets = fan_out
        released = asyncio.Event()
        first_is_in = asyncio.Event()
        real = metadata._within_deadline

        async def hold(searches, deadline_seconds):
            budgets.append(deadline_seconds)
            first_is_in.set()
            await released.wait()
            return await real(searches, deadline_seconds)

        monkeypatch.setattr(metadata, "_within_deadline", hold)
        holding = asyncio.ensure_future(
            metadata.search("moby dick", access=access(sources.DEFAULT_PLAN, "key"), harder=True)
        )
        await first_is_in.wait()

        monkeypatch.setattr(metadata, "_within_deadline", real)
        second = asyncio.ensure_future(
            metadata.search("moby dick", access=access(sources.DEFAULT_PLAN, "key"), harder=True)
        )
        # Bounded, because a refused slot that became a wait would hang here
        # until the suite's own timeout instead of failing this test by name.
        await asyncio.wait_for(second, 5)

        assert CatalogueSource.OENB not in asked
        assert budgets[-1] == metadata.SEARCH_DEADLINE_SECONDS

        released.set()
        await holding

    @pytest.mark.asyncio
    async def test_the_slot_is_given_back_when_the_fan_out_raises(self, fan_out, slow_oenb, monkeypatch):
        """A slot leaked once is a slot leaked for the life of the process.

        Nothing below `_within_deadline` raises today: every adapter swallows
        its own failures. That is the reason to pin it rather than not to, since
        a `finally` nothing exercises is a `finally` a later edit can drop.
        """

        async def boom(searches, deadline_seconds):
            for coroutine in searches:
                coroutine.close()
            raise RuntimeError("the fan out fell over")

        monkeypatch.setattr(metadata, "_within_deadline", boom)
        with pytest.raises(RuntimeError, match="the fan out fell over"):
            await metadata.search("moby dick", access=access(sources.DEFAULT_PLAN, "key"), harder=True)

        assert not metadata._HARDER_AT_ONCE.locked()


class TestGoogleIdentifiersAreParsedRatherThanTrusted:
    """`industryIdentifiers` is somebody else's JSON and nothing validated it.

    **A diagonal over the shapes, not one example**, because the two failures
    this family produces are different failures and a fixture for either alone
    would have looked like the whole thing. A 40 character string builds a
    `BookLookup` and puts a 40 digit ISBN in front of a member; a non string
    identifier reaches `BookLookup.isbn`, which is `str`, and 500s a scan.

    The second is also why the obvious one line fix is wrong: `parse_isbn` calls
    string methods, so parsing the int raises `TypeError` out of an adapter
    whose caller catches `httpx.HTTPError` and `ValueError` only. Every arm here
    fails against that fix as well as against the original.
    """

    #: Everything the field can hold that is not an ISBN. The two non string
    #: entries are the ones a bare parse turns into a different 500.
    NOT_AN_ISBN = ["9" * 40, "12345", 123, 9.5, True, ["9783596294336"], {}, "", None]

    def _fields(self, identifier: object) -> dict:
        volume = {
            "id": "x",
            "volumeInfo": {
                "title": "T",
                "industryIdentifiers": [{"type": "ISBN_13", "identifier": identifier}],
            },
        }
        return google_books._volume_to_fields(volume)

    @pytest.mark.parametrize("identifier", NOT_AN_ISBN)
    def test_a_lookup_falls_back_to_the_isbn_that_was_asked_for(self, identifier):
        record = metadata._google_record(self._fields(identifier), "9783596294336")

        assert record.isbn == "9783596294336"

    @pytest.mark.parametrize("identifier", NOT_AN_ISBN)
    def test_the_response_schema_can_still_be_built(self, identifier):
        """The 500 this closes. `lookup_isbn` catches no `ValidationError`."""
        assert BookLookup(**metadata._google_record(self._fields(identifier), "9783596294336").as_lookup())

    @pytest.mark.parametrize("identifier", NOT_AN_ISBN)
    def test_a_search_row_carries_no_isbn_rather_than_a_bogus_one(self, identifier):
        """A search row has no canonical ISBN to fall back to, so it carries none.

        `_google_search` calls `_google_record` with no second argument, which
        is the path that used to publish the malformed identifier as `isbn13`.
        """
        assert metadata._google_record(self._fields(identifier)).isbn is None

    def test_a_real_identifier_is_kept_and_canonicalised(self):
        """The other end of the diagonal, or every arm above passes vacuously.

        Google prints the hyphenated form, so this also pins that the fallback
        is not silently swallowing every identifier Google sends.
        """
        record = metadata._google_record(self._fields("978-3-16-148410-0"))

        assert record.isbn == "9783161484100"


class TestACatalogueLoginReachesTheRequestItWasStoredFor:
    """A stored login is sent, to the catalogue it was stored for and nowhere else.

    This is what #209 was: `credentials.for_request` had no production caller, so
    a login could be sealed, reported as held and counted as making its source
    ready while every request went out unauthenticated. The old guard for it
    asserted a **signature**, and a door that accepted the argument and dropped
    it would have passed.

    **The real `credentials.Credential`, not a double.** The property under test
    spans the resolver and the door: the origin binding is the secret's and the
    attachment is `fetch`'s, and a double carrying a `header_for` of its own
    would exercise neither. `metadata` still imports nothing from `credentials`,
    which is the rule the ticket drew and `test_house_rules.py` is where an
    import of it would be caught.
    """

    ISBN = "9783960092353"
    #: RFC 7617 Basic for `alice:hunter2`, spelled out so the assertion is about
    #: the bytes on the wire rather than about a re-run of the encoder.
    SENT = "Basic " + b64encode(b"alice:hunter2").decode()

    def _login(self, base_url: str) -> credentials.Credential:
        return credentials.Credential(credentials.origin_of(base_url), "alice", "hunter2")

    async def _headers_the_dnb_saw(self, credential) -> httpx.Headers:
        with respx.mock(assert_all_called=False) as mock:
            route = mock.get(url__startswith=DNB).mock(return_value=sru_response())
            silence_sru_catalogues(mock)
            await metadata._lookup_one(
                targets.SEEDED[CatalogueSource.DNB],
                self.ISBN,
                "",
                credential=credential,
            )
        assert route.called
        return route.calls.last.request.headers

    async def test_a_login_for_this_catalogue_is_sent_with_its_lookup(self):
        headers = await self._headers_the_dnb_saw(self._login(DNB))

        assert headers["authorization"] == self.SENT

    async def test_a_catalogue_with_no_login_is_asked_anonymously(self):
        """The arm that makes the one above evidence rather than a tautology."""
        headers = await self._headers_the_dnb_saw(None)

        assert "authorization" not in headers

    async def test_a_login_set_for_another_catalogue_is_withheld(self):
        """A caller holding the wrong login sends no login, and not the wrong one.

        The refusal is `credentials.Credential.header_for`'s and is exercised
        here through the door rather than against it, because a door that pinned
        the header to the client instead of computing it per hop would satisfy
        that unit test and fail this.
        """
        headers = await self._headers_the_dnb_saw(self._login(K10PLUS))

        assert "authorization" not in headers

    async def test_a_title_search_carries_the_login_too(self):
        """The search door, which reaches the same catalogues by another query."""
        with respx.mock(assert_all_called=False) as mock:
            route = mock.get(url__startswith=DNB).mock(return_value=sru_response())
            silence_sru_catalogues(mock)
            await metadata._search_one(
                targets.SEEDED[CatalogueSource.DNB],
                "praxiswissen docker",
                5,
                "",
                credential=self._login(DNB),
            )

        assert route.called
        assert route.calls.last.request.headers["authorization"] == self.SENT

    async def test_a_lookup_hands_each_catalogue_the_login_stored_for_it(self):
        """The mapping, which is the part a router fills in.

        A login for the DNB and none for K10plus, so a door that took the mapping
        and sent the same entry to everything in the fan out fails here.
        """
        with respx.mock(assert_all_called=False) as mock:
            dnb = mock.get(url__startswith=DNB).mock(return_value=sru_response())
            k10plus = mock.get(url__startswith=K10PLUS).mock(return_value=sru_response())
            silence_catalogues(mock)
            await metadata.lookup(
                self.ISBN,
                access=access(logins={CatalogueSource.DNB: self._login(DNB)}),
            )

        assert dnb.called
        assert k10plus.called
        assert dnb.calls.last.request.headers["authorization"] == self.SENT
        assert "authorization" not in k10plus.calls.last.request.headers

    async def test_a_title_search_hands_each_catalogue_the_login_stored_for_it(self):
        """The same mapping down the other path, which threads through `search`."""
        with respx.mock(assert_all_called=False) as mock:
            dnb = mock.get(url__startswith=DNB).mock(return_value=sru_response())
            k10plus = mock.get(url__startswith=K10PLUS).mock(return_value=sru_response())
            silence_catalogues(mock)
            await metadata.search(
                "praxiswissen docker",
                access=access(logins={CatalogueSource.DNB: self._login(DNB)}),
            )

        assert dnb.called
        assert k10plus.called
        assert dnb.calls.last.request.headers["authorization"] == self.SENT
        assert "authorization" not in k10plus.calls.last.request.headers


class TestOnlyTheKeysOwnerIsHandedIt:
    """`metadata.Access.api_key` reaches the one source it belongs to.

    **The key is not "a credential".** It is Google Books' own, this
    deployment's quota, and it travels in a query string. So the question the
    dispatch has to answer is which secret a row's adapter takes, not whether
    the row is metered and not whether it needs a credential: several sources
    can answer yes to either, and the first bespoke credentialled non Google
    source to arrive under one of those predicates would be handed Google's key
    and would send it wherever its own adapter sends things.

    **Asked of what `_lookup_one` passes, not of what the adapter does with
    it.** Open Library's used to open with `del api_key`, so a test through the
    wire passed whether the door was narrow or not. It has no such parameter
    now, which is the fix rather than a convenience: `_FREE_LOOKUPS` values take
    an ISBN and there is nothing a secret could arrive in.

    **The seeded roster cannot separate the candidate predicates, so two arms
    construct rows it has not got.** Its two bespoke lookup rows agree on
    `metered`, on `needs_key` and on `secret`: Open Library is no to all three,
    Google Books is yes to all three. An expectation computed from any of them
    would therefore be right on this roster whichever one it read, which is what
    the previous version of this class was and why it pinned the defect as
    correct. The literal table below is written out for the same reason.

    **What the old rule refused and this one must go on refusing**: Open
    Library receives nothing. `test_a_free_door_is_handed_no_secret` is that
    arm, and it is the one to break first when attacking this class.
    """

    ISBN = "9780743273565"
    KEY = "a-metered-key"
    QUERY = "the great gatsby"
    LIMIT = 5

    #: What each seeded bespoke lookup row's adapter is handed, written out
    #: rather than computed. A tuple, because its **length** is which of the two
    #: tables the dispatch chose, so a wrong table is visible here rather than
    #: inferred from a `KeyError`.
    EXPECTED = {
        CatalogueSource.OPEN_LIBRARY: (ISBN,),
        CatalogueSource.GOOGLE_BOOKS: (ISBN, KEY),
    }

    BESPOKE = sorted(
        (
            name
            for name, row in targets.SEEDED.items()
            if row.answers_lookup and row.transport is targets.Transport.BESPOKE
        ),
        key=lambda name: name.value,
    )

    def _captured(self, monkeypatch) -> list[tuple[str, ...]]:
        """What each bespoke adapter was handed, in call order.

        Both tables are replaced, each recorder keeping its own table's arity,
        so which door was reached is part of what is recorded.
        """
        seen: list[tuple[str, ...]] = []

        async def free(isbn: str) -> metadata.Lookup:
            seen.append((isbn,))
            return metadata.Lookup(Outcome.NOT_FOUND, source="")

        async def keyed(isbn: str, api_key: str) -> metadata.Lookup:
            seen.append((isbn, api_key))
            return metadata.Lookup(Outcome.NOT_FOUND, source="")

        monkeypatch.setattr(metadata, "_FREE_LOOKUPS", dict.fromkeys(metadata._FREE_LOOKUPS, free))
        monkeypatch.setattr(metadata, "_KEYED_LOOKUPS", dict.fromkeys(metadata._KEYED_LOOKUPS, keyed))
        return seen

    def test_the_table_covers_every_bespoke_lookup_row(self):
        """A row added to the roster and not to `EXPECTED` would be uncovered by
        an arm that only walks what it finds."""
        assert sorted(self.EXPECTED, key=lambda name: name.value) == self.BESPOKE

    @pytest.mark.parametrize("source", BESPOKE, ids=lambda source: source.value)
    async def test_a_seeded_door_is_handed_what_the_table_says(self, source, monkeypatch):
        seen = self._captured(monkeypatch)

        await metadata._lookup_one(targets.SEEDED[source], self.ISBN, self.KEY, credential=None)

        assert seen == [self.EXPECTED[source]]

    async def test_a_free_door_is_handed_no_secret(self, monkeypatch):
        """The rule the old version got right, kept and strengthened.

        It is now a statement about the argument list rather than about the
        value: the free door receives one argument, and no spelling of an empty
        secret is available to be passed.
        """
        seen = self._captured(monkeypatch)

        await metadata._lookup_one(
            targets.SEEDED[CatalogueSource.OPEN_LIBRARY],
            self.ISBN,
            self.KEY,
            credential=None,
        )

        assert seen == [(self.ISBN,)]

    async def test_being_metered_does_not_entitle_a_row_to_the_key(self, monkeypatch):
        """The first row the roster has not got, and the one that separates
        `metered` from the secret's owner.

        Being billed per request and being entitled to one named source's key
        are different facts, and no seeded row holds one without the other.
        """
        row = dataclasses.replace(targets.SEEDED[CatalogueSource.OPEN_LIBRARY], metered=True)
        seen = self._captured(monkeypatch)

        await metadata._lookup_one(row, self.ISBN, self.KEY, credential=None)

        assert seen == [(self.ISBN,)]

    async def test_needing_a_credential_does_not_entitle_a_row_to_the_key(self, monkeypatch):
        """The second, and the one the plan's own remedy would have failed.

        Substituting `Capability.NEEDS_A_CREDENTIAL` for the metered test was
        the proposed fix. It is a leak where the defect it replaced was a drop:
        this row needs a credential, owns no key, and under that predicate is
        handed Google's.
        """
        row = dataclasses.replace(targets.SEEDED[CatalogueSource.OPEN_LIBRARY], needs_key=True)
        seen = self._captured(monkeypatch)

        await metadata._lookup_one(row, self.ISBN, self.KEY, credential=None)

        assert seen == [(self.ISBN,)]

    def test_such_a_row_never_reaches_the_dispatch_at_all(self):
        """And the arm above is the second of two checks rather than the only
        one.

        A bespoke row needing a credential and naming no secret has nothing that
        can supply one: a sealed login goes out of the SRU door and no other.
        `resolve` refuses it at boot, so the author of the next catalogue learns
        it while writing the row rather than reading a miss in production.

        **This arm holds two facts the pair below cannot see, so it is not a
        weaker version of either.** Their rows are Google Books', which is
        metered **and** needs a credential, so a refusal asking `metered` where
        it should ask `needs_key`, the exact confusion this whole rule exists to
        kill, is invisible to both. This row is Open Library's with a credential
        added, metered False, and it is the only one that separates them. And it
        carries a shipped credential, which is the one field a constructible row
        can differ on while answering both doors: without it, a refusal narrowed
        to rows shipping no login would let a row whose login is dropped
        silently walk past, which is the drop this rule turns into a loud boot
        failure.

        **The transport half of the refusal is untestable today** and is stated
        rather than left to be found: `Target` refuses the other bespoke
        transport at construction, so no constructible row separates "not SRU"
        from "is bespoke", and no arm here or anywhere can.
        """
        row = dataclasses.replace(
            targets.SEEDED[CatalogueSource.OPEN_LIBRARY],
            needs_key=True,
            shipped_credential=targets.ShippedCredential("u", "p"),
        )

        with pytest.raises(ValueError, match="its door carries none"):
            metadata.resolve(row)

    async def test_the_row_is_read_and_not_the_tables_key_set(self, monkeypatch):
        """Selecting on `target.reader in _KEYED_LOOKUPS` is the same defect.

        It agrees with the row on every seeded target, because
        `main.seed_catalogue_targets` runs `resolve` over the roster at boot and
        a row whose reader is in no matching table fails there. So the agreement
        is a property of the roster and not of the dispatch, and a table's key
        set standing in for a rule about the row is what this function was fixed
        for.

        **The row that separates them owns the key's reader and names no
        secret.** The shipped dispatch reads the row, reaches the free table and
        finds no Google Books entry in it; a reader keyed test reaches the keyed
        table and answers. `KeyError` is the shape of the refusal because this
        row cannot reach `resolve`'s roster, which is where a named refusal
        lives.

        **It separates for the right reason, which is not automatic**: every
        other fact the dispatch could have read still answers "keyed" on this
        row, so the arm fails on a reader keyed test and on nothing incidental.
        The one fact that agrees with the row here, `shipped_credential is
        None`, reddens a different named arm of this class, so a dispatch
        reading that instead is covered without a second arm here.
        """
        row = dataclasses.replace(targets.SEEDED[CatalogueSource.GOOGLE_BOOKS], secret=targets.Secret.NONE)
        seen = self._captured(monkeypatch)

        with pytest.raises(KeyError, match=r"Reader\.GOOGLE_BOOKS"):
            await metadata._lookup_one(row, self.ISBN, self.KEY, credential=None)

        assert seen == []

    #: The same oracle for the search door, written out for the same reason.
    #: The tuple's length is which of the two search tables was reached.
    EXPECTED_SEARCH = {
        CatalogueSource.OPEN_LIBRARY: (QUERY, LIMIT),
        CatalogueSource.GOOGLE_BOOKS: (QUERY, LIMIT, KEY),
    }

    BESPOKE_SEARCH = sorted(
        (
            name
            for name, row in targets.SEEDED.items()
            if row.answers_search and row.transport is not targets.Transport.SRU
        ),
        key=lambda name: name.value,
    )

    def _captured_search(self, monkeypatch) -> list[tuple[object, ...]]:
        """What each bespoke search adapter was handed, in call order."""
        seen: list[tuple[object, ...]] = []

        async def free(query: str, limit: int) -> list[Record]:
            seen.append((query, limit))
            return []

        async def keyed(query: str, limit: int, api_key: str) -> list[Record]:
            seen.append((query, limit, api_key))
            return []

        monkeypatch.setattr(metadata, "_FREE_SEARCHES", dict.fromkeys(metadata._FREE_SEARCHES, free))
        monkeypatch.setattr(
            metadata,
            "_METERED_SEARCHES",
            dict.fromkeys(metadata._METERED_SEARCHES, keyed),
        )
        return seen

    def test_the_search_table_covers_every_bespoke_search_row(self):
        assert sorted(self.EXPECTED_SEARCH, key=lambda name: name.value) == self.BESPOKE_SEARCH

    @pytest.mark.parametrize("source", BESPOKE_SEARCH, ids=lambda source: source.value)
    async def test_a_seeded_search_door_is_handed_what_the_table_says(self, source, monkeypatch):
        seen = self._captured_search(monkeypatch)

        await metadata._search_one(targets.SEEDED[source], self.QUERY, self.LIMIT, self.KEY, credential=None)

        assert seen == [self.EXPECTED_SEARCH[source]]

    async def test_being_metered_does_not_entitle_a_search_door_to_the_key(self, monkeypatch):
        """The search door reads the row, and it used to read `METERED`.

        **The same latent leak, one screen from the lookup door.** The two
        search tables differ by arity, so the old test read as a signature
        selector; it was also the credential gate, and a second metered bespoke
        source added to the keyed table would have been handed Google's key by
        arriving. Whose key it is has nothing to do with which question is being
        asked, so both doors read the same field.
        """
        row = dataclasses.replace(targets.SEEDED[CatalogueSource.OPEN_LIBRARY], metered=True)
        seen = self._captured_search(monkeypatch)

        await metadata._search_one(row, self.QUERY, self.LIMIT, self.KEY, credential=None)

        assert seen == [(self.QUERY, self.LIMIT)]

    def test_a_search_only_row_is_refused_by_the_same_rule(self):
        """The reason that refusal sits above both arms and not inside one.

        A row whose only door is the search door needs the same refusal: a
        sealed login goes out of the SRU door and no other, whichever question
        is being asked. Written into the lookup arm, where it began, this row
        walked past it.

        **This arm and the lookup only one below are a pair, and neither is
        redundant**, which is not obvious and is the sentence that stops one of
        them being deleted. **Both seeded bespoke rows answer both doors**, each
        `answers_lookup=True, answers_search=True`, so no row on the roster
        separates the two sides and every arm using one pins neither. Each of
        the pair therefore constructs a row the roster has not got, and each is
        the only thing that sees its own half of the refusal narrowed away.

        **The `match` is the load bearing half of both.** With the refusal
        narrowed to the lookup arm, this row still raises, from the search arm's
        reader check and with a different message, so a `raises` with no `match`
        would be green against the one change it exists to catch.
        """
        row = dataclasses.replace(
            targets.SEEDED[CatalogueSource.GOOGLE_BOOKS],
            answers_lookup=False,
            secret=targets.Secret.NONE,
        )

        with pytest.raises(ValueError, match="its door carries none"):
            metadata.resolve(row)

    def test_a_lookup_only_row_is_refused_by_the_same_rule(self):
        """The other half of the diagonal. See the arm above for why both.

        Narrowed to the search arm instead, this row resolves, reaches the free
        door and sends a request without the credential it declares, which is
        the drop the refusal exists to turn into a loud boot failure.

        The `match` is load bearing here for the mirror of the reason above:
        under that narrowing the row still raises, from the lookup arm's reader
        check and with a different message.
        """
        row = dataclasses.replace(
            targets.SEEDED[CatalogueSource.GOOGLE_BOOKS],
            answers_search=False,
            secret=targets.Secret.NONE,
        )

        with pytest.raises(ValueError, match="its door carries none"):
            metadata.resolve(row)

    def test_the_roster_holds_a_door_of_each_kind(self):
        """Or the parametrised arm is over one answer and proves half of it."""
        owners = [
            source for source in self.BESPOKE if targets.SEEDED[source].secret is not targets.Secret.NONE
        ]

        assert owners
        assert len(owners) < len(self.BESPOKE)


class TestWhichDoorCarriesALogin:
    """`metadata.carries_a_credential` measured against the wire, row by row.

    **The rule is spelled in a single place, a column of `metadata._DOORS`.**
    `metadata.resolve` reads it at boot and `test_credentials.py` asks it of the
    roster. A copy written into the tripwire instead would be the edit a red
    tripwire asks for, and would green while the door still dropped the login.

    **So the column, a declaration, is compared with each door's behaviour
    rather than read again.** Every seeded row that answers a lookup is asked through
    `_lookup_one` holding a login for its own origin, and the verdict is whether
    an `Authorization` header actually left the process. That is a different
    instrument from reading the transport field, and it is the one that would
    notice a door which took the argument and dropped it.
    """

    ISBN = "9783960092353"
    ASKED = [source for source, row in targets.SEEDED.items() if row.answers_lookup]

    def test_the_roster_answers_a_lookup_at_all(self):
        """Or every arm below is parametrised over nothing and passes vacuously."""
        assert self.ASKED

    @pytest.mark.parametrize("source", ASKED, ids=lambda source: source.value)
    async def test_the_rule_predicts_what_reaches_the_wire(self, source, monkeypatch):
        target = targets.SEEDED[source]
        login = credentials.Credential(credentials.origin_of(target.base_url), "alice", "hunter2")

        if target.transport is targets.Transport.Z3950:
            asked, sent = await self._through_the_z3950_client(target, login, monkeypatch)
        else:
            with respx.mock(assert_all_called=False) as mock:
                silence_catalogues(mock)
                await metadata._lookup_one(target, self.ISBN, "a-key", credential=login)
                # Read inside the block: respx clears the router's call log on exit,
                # and an empty log after it looks exactly like a source never asked.
                requests = [
                    call.request for call in mock.calls if str(call.request.url).startswith(target.base_url)
                ]
            asked = bool(requests)
            sent = any("authorization" in request.headers for request in requests)

        assert asked, f"{source.value} was never asked, so its verdict is vacuous"

        assert sent is metadata.carries_a_credential(target), (
            f"{source.value}: the rule says {metadata.carries_a_credential(target)} and the wire says {sent}"
        )

    async def _through_the_z3950_client(
        self, target: targets.Target, login: credentials.Credential, monkeypatch: pytest.MonkeyPatch
    ) -> tuple[bool, bool]:
        """Whether the client was asked, and whether the login reached anything it was handed.

        The Z39.50 wire is what `z3950.Client` receives, its target and every
        query, so the password appearing anywhere in that is the login sent.
        """
        client = FakeClient(session=FakeSession(hits=0))
        monkeypatch.setattr(z3950, "_default_client", lambda: client)
        await metadata._lookup_one(target, self.ISBN, "a-key", credential=login)
        handed = repr(client.opens) + repr(client.session.log)
        return bool(client.opens), "hunter2" in handed or "alice" in handed


class _HoldsOnlyTheTenDigitForm(FakeSession):
    """A target that finds The Great Gatsby only under its ISBN-10."""

    def search(self, pqf: str) -> int:
        hits = super().search(pqf)
        return hits if '"0743273567"' in pqf else 0


@dataclass
class _MissesThenRefuses(FakeSession):
    """A target that answers no hits for the first search and refuses every later one."""

    refused: Exception = field(default_factory=lambda: z3950.Refused(101, "Access-control failure"))

    def search(self, pqf: str) -> int:
        first = not self.searched
        super().search(pqf)
        if first:
            return 0
        raise self.refused


@dataclass
class _RefusesAsTemporary(FakeSession):
    """A target that refuses its first `times` searches with Bib-1 diagnostic 2, then answers."""

    times: int = 1

    def search(self, pqf: str) -> int:
        hits = super().search(pqf)
        if len(self.searched) <= self.times:
            raise z3950.Refused(2, "Temporary system error", temporary=True)
        return hits


class TestTheIsbn10RetryMovesOnFromAMissOnly:
    """The retry at the SRU door, on a row that sets it: `_first_answer` asks
    the ten digit form only after a miss, so a refusal is not asked twice and a
    miss then a hit is found."""

    ISBN = "9780743273565"

    @staticmethod
    def _row() -> targets.Target:
        return dataclasses.replace(targets.SEEDED[CatalogueSource.K10PLUS], retries_as_isbn10=True)

    async def _asked(self, *bodies: str) -> tuple[metadata.Lookup, list[str]]:
        with respx.mock(assert_all_called=False) as mock:
            route = mock.get(url__startswith=K10PLUS).mock(side_effect=[_xml(body) for body in bodies])
            result = await metadata._sru_lookup(self._row(), self.ISBN, None, deadline=None)
            sent = [str(call.request.url) for call in route.calls]
        return result, sent

    async def test_a_refusal_is_unavailable_and_asked_once(self):
        result, sent = await self._asked(BNA_UNAUTHENTICATED, K10PLUS_RECORD)

        assert result.outcome is Outcome.UNAVAILABLE
        assert len(sent) == 1

    async def test_a_miss_then_a_hit_is_found_on_the_second_request(self):
        result, sent = await self._asked(K10PLUS_EMPTY, K10PLUS_RECORD)

        assert result.outcome is Outcome.FOUND
        assert len(sent) == 2
        assert "0743273567" in sent[1]


class TestTheZ3950DoorIsBehindTheSameDispatch:
    """A Z39.50 row reaches its door through `_DOORS`, and the seam's bounds hold there.

    Every client is `test_z3950`'s fake, installed as the seam's default, so
    nothing here opens a socket. The records arrive as the client renders them,
    MARCXML in UTF-8.
    """

    ISBN = "9780743273565"

    @staticmethod
    def _rendered(*, pad: int = 0) -> z3950.Record:
        """One record as the client hands it over, with `pad` bytes of comment after it."""
        raw = _marc_record(isbn=TestTheZ3950DoorIsBehindTheSameDispatch.ISBN).encode()
        if pad:
            raw += b"<!--" + b"x" * pad + b"-->"
        return z3950.Record(syntax=z3950.Syntax.MARC21, reported="USmarc", raw=raw)

    @staticmethod
    def _install(monkeypatch, session: FakeSession) -> FakeClient:
        client = FakeClient(session=session)
        monkeypatch.setattr(z3950, "_default_client", lambda: client)
        return client

    def _lookup(self, row: targets.Target | None = None) -> metadata.Lookup:
        return asyncio.run(metadata._lookup_one(row or z3950_row(), self.ISBN, "", credential=None))

    def test_a_lookup_goes_out_of_the_z3950_door_and_is_read_by_the_rows_reader(self, monkeypatch):
        client = self._install(monkeypatch, FakeSession(records=[self._rendered()]))

        result = self._lookup()

        assert result.outcome is Outcome.FOUND
        assert result.record is not None
        assert result.record.title == "The Great Gatsby"
        assert client.opens[0][0] == z3950_row().z3950_target
        assert client.session.searched == [z3950.isbn_query(self.ISBN)]

    def test_a_miss_is_asked_again_as_an_isbn10_on_the_same_association(self, monkeypatch):
        """The row's retry: the catalogue indexes the book under the ten digit
        form its record states, and the reader still checks the thirteen."""
        record = z3950.Record(
            syntax=z3950.Syntax.MARC21, reported="USmarc", raw=_marc_record(isbn="0743273567").encode()
        )
        client = self._install(monkeypatch, _HoldsOnlyTheTenDigitForm(records=[record]))

        result = self._lookup(z3950_row(retries_as_isbn10=True))

        assert result.outcome is Outcome.FOUND
        assert client.session.searched == [z3950.isbn_query(self.ISBN), z3950.isbn_query("0743273567")]
        assert len(client.opens) == 1

    def test_a_miss_then_a_refusal_is_unavailable_rather_than_a_miss(self, monkeypatch):
        """The ten digit search refused after the thirteen missed. The retry
        moves on from a miss only, and the refusal is the answer."""
        client = self._install(monkeypatch, _MissesThenRefuses())

        result = self._lookup(z3950_row(retries_as_isbn10=True))

        assert result.outcome is Outcome.UNAVAILABLE
        assert client.session.searched == [z3950.isbn_query(self.ISBN), z3950.isbn_query("0743273567")]

    def test_a_temporary_refusal_then_an_answer_is_found_on_the_same_association(self, monkeypatch):
        client = self._install(monkeypatch, _RefusesAsTemporary(records=[self._rendered()]))

        assert self._lookup().outcome is Outcome.FOUND
        assert client.session.searched == [z3950.isbn_query(self.ISBN)] * 2
        assert len(client.opens) == 1

    def test_a_temporary_refusal_is_logged_as_a_lookup_retried(self, monkeypatch, caplog):
        """A lookup's event, never `catalogue.search_*`, which counts a member's title searches."""
        self._install(monkeypatch, _RefusesAsTemporary(records=[self._rendered()]))

        with caplog.at_level(logging.INFO):
            self._lookup()

        retried = [
            (record.event, record.fields["isbn"])
            for record in caplog.records
            if str(getattr(record, "event", "")).endswith("retried")
        ]
        assert retried == [("catalogue.lookup_retried", self.ISBN)]

    def test_three_temporary_refusals_are_unavailable_after_exactly_three_asks(self, monkeypatch):
        """The bound, `_TEMPORARY_REFUSAL_RETRIES`: a target that keeps saying
        "temporary" is asked three times and no more, then reads as a refusal."""
        client = self._install(monkeypatch, _RefusesAsTemporary(times=10**6, records=[self._rendered()]))

        assert self._lookup().outcome is Outcome.UNAVAILABLE
        assert client.session.searched == [z3950.isbn_query(self.ISBN)] * 3

    @pytest.mark.parametrize(
        "refused",
        [z3950.Refused(101, "Access-control failure"), z3950.Refused(2, "Code 2 in a set that is not Bib-1")],
        ids=["another diagnostic", "code 2 not marked temporary"],
    )
    def test_a_refusal_that_is_not_temporary_is_not_asked_again(self, monkeypatch, refused):
        client = self._install(monkeypatch, FakeSession(search_error=refused))

        assert self._lookup().outcome is Outcome.UNAVAILABLE
        assert client.session.searched == [z3950.isbn_query(self.ISBN)]

    def test_a_row_that_does_not_retry_asks_once(self, monkeypatch):
        client = self._install(monkeypatch, _HoldsOnlyTheTenDigitForm())

        assert self._lookup().outcome is Outcome.NOT_FOUND
        assert client.session.searched == [z3950.isbn_query(self.ISBN)]

    def test_zero_hits_is_a_miss_and_asks_for_no_record(self, monkeypatch):
        client = self._install(monkeypatch, FakeSession(hits=0))

        assert self._lookup().outcome is Outcome.NOT_FOUND
        assert client.session.fetched == []

    def test_a_refusal_is_unavailable_rather_than_a_miss(self, monkeypatch):
        refused = z3950.Refused(101, "Access-control failure")
        self._install(monkeypatch, FakeSession(search_error=refused))

        assert self._lookup().outcome is Outcome.UNAVAILABLE

    def test_a_record_that_is_not_xml_is_unavailable(self, monkeypatch):
        """What an unrendered ISO 2709 record would be, had the client handed one over."""
        raw = z3950.Record(syntax=z3950.Syntax.MARC21, reported="USmarc", raw=b"00042nam a2200025 a 4500\x1e")
        self._install(monkeypatch, FakeSession(records=[raw]))

        assert self._lookup().outcome is Outcome.UNAVAILABLE

    def test_the_byte_bound_holds_on_this_door(self, monkeypatch):
        """A record that parses and claims the ISBN, one byte past the seam's cap.

        **The pad is what makes this discriminate**: the record is valid XML
        either side of the cap, so only `z3950.MAX_RESPONSE_BYTES` refuses it.
        The control a byte under is found.
        """
        under = self._rendered()
        padding = z3950.MAX_RESPONSE_BYTES - len(under.raw) - len(b"<!---->")
        self._install(monkeypatch, FakeSession(records=[self._rendered(pad=padding)]))
        assert self._lookup().outcome is Outcome.FOUND

        self._install(monkeypatch, FakeSession(records=[self._rendered(pad=padding + 1)]))
        assert self._lookup().outcome is Outcome.UNAVAILABLE

    def test_the_deadline_holds_on_this_door(self, monkeypatch):
        """A target still answering at the seam's deadline is unavailable, at the deadline."""
        held = Event()
        session = FakeSession(held=held)
        self._install(monkeypatch, session)
        monkeypatch.setattr(z3950, "TIMEOUT_SECONDS", 0.5)
        try:
            result = self._lookup()
            # Read off the session, not a clock: a lookup that waited for the held search
            # would have seen it answer.
            answered = [line for line in session.log if line.startswith("answered")]
        finally:
            held.set()

        assert result.outcome is Outcome.UNAVAILABLE
        assert answered == [], session.log

    def test_the_record_count_is_the_rows_whatever_the_hit_count(self, monkeypatch):
        client = self._install(monkeypatch, FakeSession(hits=10_000, records=[self._rendered()]))

        self._lookup(z3950_row(lookup_records=2))

        assert client.session.fetched == [0, 1]

    def test_a_title_search_goes_out_of_the_same_door(self, monkeypatch):
        client = self._install(monkeypatch, FakeSession(records=[self._rendered()]))

        found = asyncio.run(metadata._search_one(z3950_row(), "great gatsby", 5, "", credential=None))

        assert [record.title for record in found] == ["The Great Gatsby"]
        assert client.session.searched == [z3950.title_query("great gatsby")]

    def test_a_failed_search_is_no_matches(self, monkeypatch):
        self._install(monkeypatch, FakeSession(search_error=z3950.Unreachable("down")))

        assert asyncio.run(metadata._search_one(z3950_row(), "great gatsby", 5, "", credential=None)) == []

    def test_the_door_carries_no_login_and_says_so(self):
        assert metadata.carries_a_credential(z3950_row()) is False

    def test_a_z3950_row_resolves(self):
        metadata.resolve(z3950_row())

    def test_a_record_in_another_syntax_is_dropped_rather_than_read(self, monkeypatch, caplog):
        """Plant C: a UNIMARC labelled record on a MARC21 row, ahead of a MARC21 one.

        Both claim the ISBN, so a door reading the substitution answers with its
        title; the one dropping it answers with the honoured record's.
        """
        substituted = z3950.Record(
            syntax=z3950.Syntax.UNIMARC,
            reported="Unimarc",
            raw=_marc_record(isbn=self.ISBN, title='<subfield code="a">Substituted</subfield>').encode(),
        )
        self._install(monkeypatch, FakeSession(hits=2, records=[substituted, self._rendered()]))

        with caplog.at_level(logging.WARNING, logger=metadata.logger.name):
            result = self._lookup()

        assert result.record is not None
        assert result.record.title == "The Great Gatsby"
        assert "answered a marc21 request with a Unimarc record (unimarc); dropped" in caplog.text

    def test_hits_with_every_record_dropped_is_unavailable_rather_than_a_miss(self, monkeypatch):
        """A miss tells a member to type the book in by hand; this target holds it.

        The one record is substituted, so nothing survives the drop while the
        target counted a hit. Read as zero hits, a target that always
        substitutes, or one whose records the client cannot render, would be
        a miss on every lookup with only a log line saying otherwise.
        """
        substituted = z3950.Record(syntax=z3950.Syntax.UNIMARC, reported="Unimarc", raw=self._rendered().raw)
        self._install(monkeypatch, FakeSession(hits=1, records=[substituted]))

        assert self._lookup().outcome is Outcome.UNAVAILABLE

    def test_resolve_reads_the_readers_off_the_rows_door(self, monkeypatch):
        """The boot check asks the same row of `_DOORS` the dispatch does.

        A door that serves no reader refuses a row naming one; before, `resolve`
        served every non bespoke transport the XML tables whatever its door said.
        """
        doors = dict(metadata._DOORS)
        doors[targets.Transport.Z3950] = dataclasses.replace(
            doors[targets.Transport.Z3950], lookup_readers=lambda _target: frozenset()
        )
        monkeypatch.setattr(metadata, "_DOORS", doors)

        with pytest.raises(ValueError, match="answers a lookup"):
            metadata.resolve(z3950_row())


_FAILED_SEARCH_QUERY: Final = "der zauberberg"


def _unreachable(*_args: object, **_kwargs: object) -> Any:
    """A transport failure whose message repeats the query and the URL that carried it."""
    raise httpx.ConnectError(f"no route to https://catalogue.test/search?query={_FAILED_SEARCH_QUERY}")


async def _open_library_failed(monkeypatch) -> list[Record]:
    monkeypatch.setattr(fetch, "get_once", _unreachable)
    return await metadata._open_library_search(_FAILED_SEARCH_QUERY, 5)


async def _sru_failed(monkeypatch) -> list[Record]:
    monkeypatch.setattr(fetch.Admitted, "get_once", _unreachable)
    return await metadata._sru_search(
        targets.SEEDED[CatalogueSource.DNB], _FAILED_SEARCH_QUERY, 5, None, deadline=None
    )


async def _z3950_failed(monkeypatch) -> list[Record]:
    refused = z3950.Refused(101, f"Access-control failure for {_FAILED_SEARCH_QUERY}")
    client = FakeClient(session=FakeSession(search_error=refused))
    monkeypatch.setattr(z3950, "_default_client", lambda: client)
    return await metadata._z3950_search(z3950_row(), _FAILED_SEARCH_QUERY, 5, deadline=None)


async def _google_failed(monkeypatch) -> list[Record]:
    monkeypatch.setattr(google_books, "search", _unreachable)
    return await metadata._google_search(_FAILED_SEARCH_QUERY, 5, "key")


class TestAFailedTitleSearchIsLoggedWithoutTheQuery:
    """What a member typed is theirs: a failed search logs its length and the failure's type.

    One arm per search door, since each has its own handler. The failure here
    repeats the query, as an exception message may, so the arm reads the
    traceback as well as the message.
    """

    DOORS: Final = {
        "open library": (_open_library_failed, "open_library", "ConnectError"),
        "sru": (_sru_failed, "dnb", "ConnectError"),
        "z39.50": (_z3950_failed, CatalogueSource.LOC.value, "Refused"),
        "google books": (_google_failed, "google_books", "ConnectError"),
    }

    @staticmethod
    def _searched(monkeypatch, caplog, door: str) -> None:
        failing = TestAFailedTitleSearchIsLoggedWithoutTheQuery.DOORS[door][0]
        with caplog.at_level(logging.DEBUG):
            assert asyncio.run(failing(monkeypatch)) == []

    @pytest.mark.parametrize("door", DOORS)
    def test_a_failed_search_logs_its_event_with_the_querys_length(self, monkeypatch, caplog, door):
        _, source, error = self.DOORS[door]
        self._searched(monkeypatch, caplog, door)

        failed = [
            record.fields
            for record in caplog.records
            if getattr(record, "event", None) == "catalogue.search_failed"
        ]
        assert failed == [{"source": source, "query_length": len(_FAILED_SEARCH_QUERY), "error": error}]

    @pytest.mark.parametrize("door", DOORS)
    def test_a_failed_search_writes_no_query_text_into_any_record(self, monkeypatch, caplog, door):
        self._searched(monkeypatch, caplog, door)

        rendered = "\n".join(logs.formatter_for(LogFormat.JSON).format(record) for record in caplog.records)
        assert "search_failed" in rendered
        assert "zauberberg" not in rendered


class TestEachSourceIsBoundedByItsOwnRow:
    """`Target.timeout_seconds` ends one source's answer at the seam every door sits behind.

    The first three arms run on a door that sleeps, so they hold the seam and not
    a protocol; the last two hold that each protocol door is handed the same moment.
    """

    _BOUND = 0.5
    _SLOWER_THAN_THE_BOUND = 3.0

    @staticmethod
    def _door(monkeypatch, door) -> None:
        doors = dict(metadata._DOORS)
        doors[targets.Transport.Z3950] = dataclasses.replace(
            doors[targets.Transport.Z3950], lookup=door, search=door
        )
        monkeypatch.setattr(metadata, "_DOORS", doors)

    def test_a_search_past_its_own_bound_costs_its_own_rows_and_none_of_the_wait(self, monkeypatch):
        """Red before the bound was read: the search waited 3.0s and kept the slow rows."""
        clock = VirtualClock()
        monkeypatch.setattr(deadline, "time", clock)
        quick = z3950_row(source=CatalogueSource.LOC)
        slow = z3950_row(source=CatalogueSource.SBN, timeout_seconds=self._BOUND)
        delays = {quick.source: 0.1, slow.source: self._SLOWER_THAN_THE_BOUND}

        async def door(target, *_rest):
            await asyncio.sleep(delays[target.source])
            return [Record(title=target.source.value)]

        self._door(monkeypatch, door)

        async def fan_out():
            asked = [metadata._search_one(row, "gatsby", 5, "", credential=None) for row in (quick, slow)]
            return await metadata._within_deadline(asked, metadata.SEARCH_DEADLINE_SECONDS), clock.now

        tiers, elapsed = asyncio.run(fan_out(), loop_factory=clock.loop)

        assert tiers == [[Record(title="loc")], []]
        assert elapsed == pytest.approx(self._BOUND)

    def test_the_fan_outs_deadline_still_ends_a_search_whose_own_bound_is_longer(self, monkeypatch):
        """The ceiling half: a door that swallowed the fan out's cancellation would wait 6.0s here."""
        clock = VirtualClock()
        monkeypatch.setattr(deadline, "time", clock)
        row = z3950_row(timeout_seconds=10.0)

        async def door(target, *_rest):
            await asyncio.sleep(6.0)
            return [Record(title=target.source.value)]

        self._door(monkeypatch, door)

        async def fan_out():
            asked = [metadata._search_one(row, "gatsby", 5, "", credential=None)]
            return await metadata._within_deadline(asked, metadata.SEARCH_DEADLINE_SECONDS), clock.now

        tiers, elapsed = asyncio.run(fan_out(), loop_factory=clock.loop)

        assert tiers == []
        assert elapsed == pytest.approx(metadata.SEARCH_DEADLINE_SECONDS)

    def test_a_lookup_past_its_own_bound_is_unavailable(self, monkeypatch):
        clock = VirtualClock()
        monkeypatch.setattr(deadline, "time", clock)

        async def door(target, *_rest):
            await asyncio.sleep(self._SLOWER_THAN_THE_BOUND)
            return metadata.Lookup(Outcome.FOUND, source=target.source.value)

        self._door(monkeypatch, door)
        row = z3950_row(timeout_seconds=self._BOUND)

        async def ask():
            return await metadata._lookup_one(row, "9780743273565", "", credential=None), clock.now

        answer, elapsed = asyncio.run(ask(), loop_factory=clock.loop)

        assert answer.outcome is Outcome.UNAVAILABLE
        assert elapsed == pytest.approx(self._BOUND)

    def test_a_lookup_past_its_own_bound_logs_the_miss_as_an_event(self, monkeypatch, caplog):
        clock = VirtualClock()
        monkeypatch.setattr(deadline, "time", clock)

        async def door(target, *_rest):
            await asyncio.sleep(self._SLOWER_THAN_THE_BOUND)
            return metadata.Lookup(Outcome.FOUND, source=target.source.value)

        self._door(monkeypatch, door)
        row = z3950_row(timeout_seconds=self._BOUND)

        with caplog.at_level(logging.INFO):
            asyncio.run(metadata._lookup_one(row, ENGLISH_ISBN, "", credential=None), loop_factory=clock.loop)

        missed = [
            record.fields
            for record in caplog.records
            if getattr(record, "event", None) == "catalogue.deadline_missed"
        ]
        assert missed == [{"source": row.source.value, "bound": "source", "seconds": self._BOUND}]

    def test_a_timeout_error_that_is_not_the_bounds_own_is_raised_rather_than_read_as_a_miss(
        self, monkeypatch
    ):
        async def door(*_args):
            raise TimeoutError("somebody else's clock")

        self._door(monkeypatch, door)

        with pytest.raises(TimeoutError, match="somebody else's clock"):
            asyncio.run(
                metadata._lookup_one(
                    z3950_row(timeout_seconds=self._BOUND), "9780743273565", "", credential=None
                )
            )

    def test_the_z3950_door_opens_its_association_under_the_rows_bound(self, monkeypatch):
        """Red before: the client was opened under `z3950.TIMEOUT_SECONDS`, 10.0s."""
        monkeypatch.setattr(deadline, "time", VirtualClock())
        client = FakeClient(session=FakeSession(hits=0, records=[]))
        monkeypatch.setattr(z3950, "_default_client", lambda: client)

        asyncio.run(
            metadata._lookup_one(z3950_row(timeout_seconds=2.0), "9780743273565", "", credential=None)
        )

        assert [timeout for _target, timeout in client.opens] == [2.0]

    def test_the_sru_door_hands_every_form_the_same_deadline(self, monkeypatch):
        """One bound over the question: the ISBN-10 retry does not start a fresh one."""
        monkeypatch.setattr(deadline, "time", VirtualClock())
        handed: list[float | None] = []

        async def get_once(*_args: object, deadline: float | None, **_kwargs: object) -> httpx.Response:
            handed.append(deadline)
            return sru_response()

        monkeypatch.setattr(fetch.Admitted, "get_once", get_once)
        row = dataclasses.replace(
            targets.SEEDED[CatalogueSource.K10PLUS], timeout_seconds=2.0, retries_as_isbn10=True
        )

        asyncio.run(metadata._lookup_one(row, "9780743273565", "", credential=None))

        assert handed == [2.0, 2.0]


class TestEveryDoorThatNeedsALoginDeclaresOneAndEveryRouteSuppliesIt:
    """A login cannot be forgotten at a door or at a call site.

    **Both halves are compulsory now, and that is what retired the walk.** The
    access is keyword only with no default, so a call site that forgets it does
    not compile, which is
    `test_house_rules.py::TestEveryOutboundEntryPointTakesTheProviderList`. The
    part mypy could not see used to be **which** access, because
    `metadata.Access` defaulted `logins` to an empty mapping: a handler that
    assembled its own type checked and sent nothing. That was checked by an `ast`
    and `symtable` walk over the router, tracking which local a resolver had
    bound and whether anything had rebound it. `logins` is compulsory, so the
    same question is now a `mypy` error, and
    `test_the_logins_cannot_become_optional_again` below is what keeps it one.

    **Neither half would have been enough alone.** Compulsory logins stop a
    silent hand built access; they do not stop a handler resolving a correct one
    and reaching a door by a route nothing watches. That is
    `TestOnlyTheAccessDoorAsksACatalogue`, and the two together are what let the
    walk go.

    **They are not the only thing standing here.**
    `tests/routers/test_books.py::TestACatalogueLoginLeavesTheDeploymentWithItsRequest`
    puts a real login on the wire through `/lookup`, so a resolver gutted at its
    own site fails by name.

    **The subject is pinned, not derived from the fix.** The first version of
    this asked which entry points already take `logins` and checked those, which
    is an inclusion list wearing a derivation: removing the parameter from a door
    removed it from the guard's subject in the same edit, and the guard stayed
    green. Measured 2026-09-06, router sha256 identical before and after:
    dropping `logins` from `title_search` and from its call site left the walk
    reporting nothing missing. `DOORS` below is the same remedy
    `TestEveryOutboundEntryPointTakesTheProviderList` uses for the same class of
    hole, and `NO_LOGIN_NEEDED` is a mapping rather than a set so a door cannot
    join the exclusion without a reason beside it.
    """

    #: Every public entry point in `metadata.py` a login has to reach.
    DOORS = frozenset({"lookup", "search", "title_search", "candidates", "probe"})

    #: Every other public coroutine there, mapped to why a login is not its
    #: business. A door added and left out of either set fails the union arm.
    NO_LOGIN_NEEDED = {
        "editions": (
            "Open Library's edition cluster, which is bespoke and free: its "
            "adapter takes no login and there is none to hand it"
        ),
        "lookup_volume": (
            "one bespoke target, Google Books, whose secret is an API key in a "
            "query string rather than a sealed login. `carries_a_credential` "
            "answers False for every transport but SRU, so a `logins` mapping "
            "handed here would be dropped without a word, which is the shape "
            "that makes a caller believe a login was sent"
        ),
    }

    def _public_coroutines(self) -> set[str]:
        return {
            name
            for name, value in vars(metadata).items()
            if not name.startswith("_") and inspect.iscoroutinefunction(value)
        }

    def test_the_doors_are_the_ones_this_rule_was_written_against(self):
        """A door removed, renamed or added is a finding, not a quieter pass."""
        assert self._public_coroutines() == self.DOORS | set(self.NO_LOGIN_NEEDED)

    def test_every_door_that_needs_a_login_can_be_handed_one(self):
        """Through the access, which is the only thing that carries a mapping."""
        missing = {
            name
            for name in self.DOORS
            if "access" not in inspect.signature(getattr(metadata, name)).parameters
        }
        assert missing == set(), f"these reach a catalogue with no login: {sorted(missing)}"

    def test_the_access_is_keyword_only_wherever_it_is_taken(self):
        """Positional would let a caller supply it by accident, or an argument
        it added ahead of it silently become the access."""
        for name in self.DOORS:
            parameter = inspect.signature(getattr(metadata, name)).parameters["access"]
            assert parameter.kind is inspect.Parameter.KEYWORD_ONLY, name

    def test_the_logins_cannot_become_optional_again(self):
        """A default on `logins` is what a hand built access used to hide behind.

        The evasion itself is a `mypy` error, loudly, at every call site that
        omits the argument. This arm is what stops somebody quieting those
        errors by restoring the default, which is the one edit that would put
        the walk's whole job back with nothing else going red.
        """
        logins = next(field for field in dataclasses.fields(metadata.Access) if field.name == "logins")

        assert logins.default is dataclasses.MISSING, (
            "metadata.Access.logins has a default again, so an access assembled "
            "by hand type checks and sends no login"
        )
        assert logins.default_factory is dataclasses.MISSING, (
            "metadata.Access.logins has a default factory, which is the same hole spelled differently"
        )


class TestNoDoorTakesTheKeyAndThePlanApart:
    """The key, the plan and the logins reach a door as one value or not at all.

    **What this refuses is the shape it replaced**: six handlers assembling the
    same three values in the same order, each free to get them out of step, and
    each with a paragraph saying which of two mechanisms covered its own site.

    **An `ast` pass rather than `inspect`**, so a parameter reintroduced on a
    door nothing calls yet is reported: an unreachable door is exactly where a
    signature drifts back without anything going red.

    **`APART` is a mapping so a door cannot join it without a reason beside
    it**, which is the remedy
    `TestEveryDoorThatNeedsALoginDeclaresOneAndEveryRouteSuppliesIt` uses for the
    same class of hole. The door set itself is that class's, not restated here.
    """

    LOGINS = TestEveryDoorThatNeedsALoginDeclaresOneAndEveryRouteSuppliesIt

    #: The one public door that still takes the key and the plan apart, and why
    #: an `Access` there would be a wider door rather than a tidier one.
    APART = {
        "lookup_volume": (
            "Google Books alone answers a volume id, and its secret is a key in "
            "a query string rather than a sealed login. An `Access` here would "
            "be a keychain the door drops without a word, which is the shape "
            "that makes a caller believe a login was sent, and a resolution per "
            "request for a credential this path cannot send"
        )
    }

    def _doors(self) -> dict[str, set[str]]:
        """Every public coroutine, with **every** parameter however it is spelled.

        `ast.walk` over the whole `arguments` node rather than two of its five
        lists. Positional only, `*args` and `**kwargs` are the other three, and
        each was a one character evasion: `api_key` moved behind a `/`, or
        `**logins`, left both seats' mutations green on 2026-09-17.
        """
        tree = ast.parse((BACKEND / "metadata.py").read_text())
        return {
            node.name: {argument.arg for argument in ast.walk(node.args) if isinstance(argument, ast.arg)}
            for node in tree.body
            if isinstance(node, ast.AsyncFunctionDef) and not node.name.startswith("_")
        }

    def test_the_rule_is_asked_of_every_public_door(self):
        """Not of the ones that happen to fail it, which is how a walk goes
        vacuous on the day its subject is renamed."""
        assert set(self._doors()) == self.LOGINS.DOORS | set(self.LOGINS.NO_LOGIN_NEEDED)

    def test_every_exemption_names_a_door_that_is_still_there(self):
        """A stale exemption is an excuse nothing is using, and it reads as a
        rule with a hole in it."""
        assert set(self.APART) <= set(self._doors())

    def test_no_door_takes_the_key_apart_from_the_plan(self):
        """`api_key` alone, not `api_key` **and** `plan`.

        The conjunction was the first spelling and it refused the wrong thing: a
        door taking `api_key` beside an `access` passed it, which is the defect
        this class opens by naming. Both seats reached the same mutation from
        opposite ends on 2026-09-17.
        """
        apart = {
            name
            for name, parameters in self._doors().items()
            if "api_key" in parameters and name not in self.APART
        }
        assert apart == set(), (
            f"{sorted(apart)} take the key as a parameter of their own, so a "
            "caller can hand one door a key and another the plan it was never "
            "checked against"
        )

    def test_no_door_takes_the_logins_apart_from_the_plan_either(self):
        """The third of the three. It reaches a door inside the access or not at
        all, which is what makes one resolution the only resolution."""
        loose = {name for name, parameters in self._doors().items() if "logins" in parameters}
        assert loose == set(), f"{sorted(loose)} take a login beside the plan"

    def test_a_door_taking_an_access_takes_none_of_the_three_beside_it(self):
        """Said from the other side, and it needs no exemption.

        The arms above are about the three values; this is about the value that
        replaced them. A door taking an `access` **and** a `plan` resolves the
        roster question twice with nothing saying which answer it used, and
        neither exempt door takes an access at all, so nothing here has a reason
        to be excused. Found by the security seat on 2026-09-17, a `plan`
        defaulted to `None` beside `lookup`'s access: 39 arms, none red.
        """
        beside = {
            name: sorted({"plan", "api_key", "logins"} & parameters)
            for name, parameters in self._doors().items()
            if "access" in parameters and {"plan", "api_key", "logins"} & parameters
        }
        assert beside == {}, (
            f"{beside} take a value beside the access that already carries it, "
            "so one request can ask two different questions of one door"
        )


class TestAResolvedAccessCannotBeChanged:
    """Resolved once means resolved once, held by the type rather than by review.

    **The evasion this closes is not a parameter added back**, which the `ast`
    pass above already reports. It is `frozen=True` dropped and the plan narrowed
    in place between two outbound calls: `routers/books.py::enrich_book` reaches
    a catalogue up to three times off one of these, and the comment above its
    resolution says the three must not be able to ask different rosters. The
    signature never moves, so nothing else here would go red.
    """

    @pytest.mark.parametrize("field", ["plan", "api_key", "logins"])
    def test_no_field_can_be_reassigned_after_it_is_resolved(self, field):
        resolved = metadata.Access(plan=ALL_SOURCES, api_key="a-key", logins={})

        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(resolved, field, getattr(resolved, field))


class TestAnAccessPrintsNoSecret:
    """One `logger.exception` over a request carrying one of these is the case.

    The field rule is `credentials.Credential`'s and is stated there. What is
    asked here is of the **aggregate**, because a frozen dataclass prints every
    field it was not told to hide, and an aggregate is otherwise exactly as safe
    as whichever member somebody forgot.
    """

    KEY = "AIzaSyNotARealGoogleBooksKey"
    PASSWORD = "hunter2-not-a-real-password"

    def _access(self) -> metadata.Access:
        return metadata.Access(
            plan=ALL_SOURCES,
            api_key=self.KEY,
            logins={
                CatalogueSource.DNB: credentials.Credential("https://services.dnb.de", "alice", self.PASSWORD)
            },
        )

    #: Every rendering protocol Python has, which is the closed set
    #: `tests/test_credentials.py::TestACredentialIsNeverRendered` records:
    #: overriding one is invisible to the other two, and `%r` and `%s` are one
    #: character apart in a log call.
    SPELLINGS = [repr, str, format]

    @pytest.mark.parametrize("spelling", SPELLINGS)
    def test_the_api_key_reaches_no_spelling(self, spelling):
        assert self.KEY not in spelling(self._access())

    @pytest.mark.parametrize("spelling", SPELLINGS)
    def test_a_login_password_reaches_no_spelling(self, spelling):
        assert self.PASSWORD not in spelling(self._access())

    def test_the_narrow_spelling_is_not_the_dataclass_one(self):
        """Or `__str__` can be deleted and every arm above still passes.

        Asserted as a difference rather than against a copy of the format
        string: deleting the override makes `str` fall back to `repr`, and that
        is the whole of what this has to notice.
        """
        access = self._access()

        assert str(access) != repr(access)

    def test_the_key_would_otherwise_have_been_there(self):
        """The diagonal. Every arm above passes on a value that never held the
        key, which is what a test of an absence is always one edit away from."""
        assert self._access().api_key == self.KEY


class TestLookupVolume:
    """A Google volume id resolved, and the gate in front of it.

    One source and no chain: nothing but Google can resolve one of its own
    accession numbers, so what there is to pin here is the gate, the outcomes
    and that the record is built by the same adapter the ISBN path uses.
    """

    VOLUME_ID = "s7NIrgEACAAJ"

    def _volume(self) -> dict:
        return {
            "id": self.VOLUME_ID,
            "volumeInfo": {
                "title": "Dune",
                "authors": ["Frank Herbert"],
                "pageCount": 412,
                "industryIdentifiers": [{"type": "ISBN_13", "identifier": "9780441013593"}],
            },
        }

    async def test_resolves_to_a_record(self):
        with respx.mock(assert_all_called=False) as mock:
            mock.get(f"{GOOGLE_BOOKS}/{self.VOLUME_ID}").mock(
                return_value=httpx.Response(200, json=self._volume())
            )
            result = await lookup_volume(self.VOLUME_ID, "key")

        assert result.found
        assert result.record is not None
        assert result.record.source == "google_books"
        assert result.record.page_count == 412

    async def test_the_isbn_on_the_record_is_googles_own_parsed(self):
        """There is no ISBN to fall back on, which is the whole premise here.

        `_google_isbn13` is what stands between `industryIdentifiers` and a
        `BookLookup`, so the value on the record is one that passed a check
        digit rather than whatever the payload carried.
        """
        volume = self._volume()
        volume["volumeInfo"]["industryIdentifiers"] = [
            {"type": "ISBN_13", "identifier": "not an isbn at all"}
        ]
        with respx.mock(assert_all_called=False) as mock:
            mock.get(f"{GOOGLE_BOOKS}/{self.VOLUME_ID}").mock(return_value=httpx.Response(200, json=volume))
            result = await lookup_volume(self.VOLUME_ID, "key")

        assert result.found
        assert result.record is not None
        assert result.record.isbn is None

    async def test_a_library_that_does_not_ask_google_asks_nobody(self):
        """The gate, and it is a refusal rather than a quiet empty answer.

        `NO_SOURCES` is the outcome for that reason: a provider that cannot
        answer has to say so, where NOT_FOUND would be a claim about the book.
        """
        without_google = sources.Plan(
            tuple(
                sources.Preference(source, source is not CatalogueSource.GOOGLE_BOOKS)
                for source in sources.DEFAULT_ORDER
            )
        )
        with respx.mock(assert_all_called=False) as mock:
            route = mock.get(url__startswith=GOOGLE_BOOKS).mock(
                return_value=httpx.Response(200, json=self._volume())
            )
            result = await lookup_volume(self.VOLUME_ID, "key", plan=without_google)

        assert result.outcome is metadata.Outcome.NO_SOURCES
        assert route.call_count == 0

    async def test_a_volume_google_does_not_have_is_not_found(self):
        with respx.mock(assert_all_called=False) as mock:
            mock.get(f"{GOOGLE_BOOKS}/{self.VOLUME_ID}").mock(return_value=httpx.Response(404))
            result = await lookup_volume(self.VOLUME_ID, "key")

        assert result.outcome is metadata.Outcome.NOT_FOUND

    async def test_a_rate_limit_is_reported_as_one(self):
        with respx.mock(assert_all_called=False) as mock:
            mock.get(f"{GOOGLE_BOOKS}/{self.VOLUME_ID}").mock(return_value=httpx.Response(429))
            result = await lookup_volume(self.VOLUME_ID, "key")

        assert result.outcome is metadata.Outcome.RATE_LIMITED

    async def test_an_outage_is_reported_as_one(self):
        with respx.mock(assert_all_called=False) as mock:
            mock.get(f"{GOOGLE_BOOKS}/{self.VOLUME_ID}").mock(return_value=httpx.Response(503))
            result = await lookup_volume(self.VOLUME_ID, "key")

        assert result.outcome is metadata.Outcome.UNAVAILABLE

    async def test_a_transport_failure_is_an_outage_rather_than_an_exception(self):
        """`_google_volume` catches what `_google_books` catches, and no less.

        A `ResponseTooLarge` is an `httpx.HTTPError`, so the cap degrades to
        "unavailable" here exactly as it does on the ISBN path.
        """
        with respx.mock(assert_all_called=False) as mock:
            mock.get(f"{GOOGLE_BOOKS}/{self.VOLUME_ID}").mock(side_effect=httpx.ConnectError("no route"))
            result = await lookup_volume(self.VOLUME_ID, "key")

        assert result.outcome is metadata.Outcome.UNAVAILABLE

    async def test_a_body_nested_past_the_recursion_limit_is_an_outage(self):
        """The absorbing half of `test_google_books.py`'s raising half.

        `RecursionError` is a `RuntimeError`, so it was caught by neither arm of
        the adapter's `except` and reached the handler as a 500. On the backfill
        that is a fifty book batch lost to one bad response.
        """
        body = b'{"a":' * 100_000 + b"1" + b"}" * 100_000
        with respx.mock(assert_all_called=False) as mock:
            mock.get(f"{GOOGLE_BOOKS}/{self.VOLUME_ID}").mock(return_value=httpx.Response(200, content=body))
            result = await lookup_volume(self.VOLUME_ID, "key")

        assert result.outcome is metadata.Outcome.UNAVAILABLE

    async def test_the_search_door_absorbs_the_nested_body_too(self):
        """The **third** door into `google_books._object`, and the busiest.

        A fix that closed two of three would leave the hole on the path that
        serves `GET /api/books/search` and this route's own title branch, where
        `_within_deadline` re-raises through `task.result()` and one bad
        response is a 500 for the whole fan out rather than one source's rows.
        """
        body = b'{"a":' * 100_000 + b"1" + b"}" * 100_000
        google_only = sources.Plan(
            tuple(
                sources.Preference(source, source is CatalogueSource.GOOGLE_BOOKS)
                for source in sources.DEFAULT_ORDER
            )
        )
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=GOOGLE_BOOKS).mock(return_value=httpx.Response(200, content=body))
            assert await search("dune", "key", limit=1, plan=google_only) == []

    async def test_a_value_that_is_not_a_volume_id_is_never_requested(self):
        with respx.mock(assert_all_called=False) as mock:
            route = mock.get(url__startswith=GOOGLE_BOOKS).mock(
                return_value=httpx.Response(200, json=self._volume())
            )
            result = await lookup_volume("../../secret", "key")

        assert result.outcome is metadata.Outcome.NOT_FOUND
        assert route.call_count == 0


# ── UNIMARC ───────────────────────────────────────────────────────────────────

#: Captured 2026-11-16 over Z39.50 as ISO 2709 and rendered to MARCXML by
#: libyaz; each file's header names its target, its queries and the rendering.
PORBASE_UNIMARC: Final = BACKEND / "tests" / "fixtures" / "unimarc_porbase_2026_11_16.xml"
SBN_UNIMARC: Final = BACKEND / "tests" / "fixtures" / "unimarc_sbn_2026_11_16.xml"

_UNIMARC: Final = decoders.Decoding(source="porbase", reader=decoders.Reader.UNIMARC)


def _unimarc_book(leader: str, *fields: str) -> ElementTree.Element:
    """A UNIMARC record titled `Stoner`, with `fields` after the title."""
    return ElementTree.fromstring(
        f'<record xmlns="{marc_fields.NAMESPACE}"><leader>{leader}</leader>'
        '<datafield tag="200" ind1="1" ind2=" "><subfield code="a">Stoner</subfield></datafield>'
        f"{''.join(fields)}</record>"
    )


class TestAUnimarcRecordIsReadThroughTheCrosswalk:
    """`metadata._marc21_from_unimarc`, read by the MARC21 reader, on records
    from both catalogues measured to answer UNIMARC: one in ISO 5426, one in
    UTF-8. Each assertion is a field the crosswalk moves or respells."""

    def test_a_porbase_record_reads_as_the_book_it_describes(self):
        """The primary author is `700` and the translator a `702` with `$4 730`,
        which is not an author. `308, [3] p.` is ISBD's unnumbered sequence."""
        node = ElementTree.parse(PORBASE_UNIMARC).getroot()[0]

        record = metadata.READERS[decoders.Reader.UNIMARC](node, _UNIMARC)

        assert record is not None
        assert (record.isbn, record.title, record.author) == (
            "9789720036155",
            "Um homem chamado Ove",
            "Fredrik Backman",
        )
        assert (record.publisher, record.year, record.language, record.page_count) == (
            "Porto Editora",
            2023,
            "pt",
            308,
        )

    def test_an_sbn_record_loses_its_non_sorting_markers(self):
        """The SBN writes U+0088 and U+0089 around a leading article in UTF-8,
        which `marc_fields` does not strip unless the crosswalk respells them."""
        node = ElementTree.parse(SBN_UNIMARC).getroot()[0]

        record = metadata.READERS[decoders.Reader.UNIMARC](node, _UNIMARC)

        assert record is not None
        assert (record.title, record.subtitle, record.author) == (
            "La democrazia di Dio",
            "la religione americana nell'era dell'impero e del terrore",
            "Emilio Gentile",
        )
        assert record.subjects[0] == Subject("Religione e politica", "fi", None)
        assert [heading.number for heading in record.headings] == ["973.931"]

    def test_a_unimarc_contents_note_reads_as_the_505(self):
        """UNIMARC writes the contents note to `327`, which MARC21 spells `505`."""
        node = _unimarc_book(
            "00000nam  2200000   4500",
            '<datafield tag="327" ind1="1" ind2=" ">'
            '<subfield code="a">Stoner ; Augustus</subfield></datafield>',
        )

        record = metadata.READERS[decoders.Reader.UNIMARC](node, _UNIMARC)

        assert record is not None
        assert record.contents_note == "Stoner ; Augustus"

    @pytest.mark.parametrize(
        ("position", "why"),
        [(2, "a sound recording, leader/06 j"), (3, "an analytic, leader/07 a")],
    )
    def test_a_record_that_is_not_a_book_is_refused(self, position, why):
        node = ElementTree.parse(SBN_UNIMARC).getroot()[position]

        assert metadata.READERS[decoders.Reader.UNIMARC](node, _UNIMARC) is None, why

    @pytest.mark.parametrize(
        ("record_type", "is_a_book"),
        [
            # UNIMARC `m` is multimedia, which MARC21 spells `o` and admits.
            ("m", True),
            # UNIMARC `l` is computer media, which MARC21 spells `m` and refuses.
            ("l", False),
        ],
    )
    def test_the_record_type_is_respelled_before_it_is_read(self, record_type, is_a_book):
        node = _unimarc_book(f"00000n{record_type}m  2200000   4500")

        record = metadata.READERS[decoders.Reader.UNIMARC](node, _UNIMARC)

        assert (record is not None) is is_a_book

    def test_an_electronic_form_of_item_is_refused(self):
        """`106 $a s` reaches `008/23`, where MARC21's `s` is electronic too."""
        electronic = '<datafield tag="106" ind1=" " ind2=" "><subfield code="a">s</subfield></datafield>'

        read = metadata.READERS[decoders.Reader.UNIMARC]

        assert read(_unimarc_book("00000nam  2200000   4500"), _UNIMARC)
        assert read(_unimarc_book("00000nam  2200000   4500", electronic), _UNIMARC) is None

    def test_a_701_or_702_is_a_co_author_only_when_its_relator_is_070(self):
        """Relator `070` is what the crosswalk turns into `aut`, and a MARC21
        `700` with no author relator is not counted; the UNIMARC `700` becomes
        `100`, the main author. `730` is a translator."""
        credits = (
            '<datafield tag="700" ind1=" " ind2="1"><subfield code="a">Exemplo,</subfield>'
            '<subfield code="b">Ana</subfield></datafield>'
            '<datafield tag="701" ind1=" " ind2="1"><subfield code="a">Outra,</subfield>'
            '<subfield code="b">Bea</subfield><subfield code="4">070</subfield></datafield>'
            '<datafield tag="702" ind1=" " ind2="1"><subfield code="a">Terceira,</subfield>'
            '<subfield code="b">Cris</subfield><subfield code="4">070</subfield></datafield>'
            '<datafield tag="702" ind1=" " ind2="1"><subfield code="a">Tradutor,</subfield>'
            '<subfield code="b">Tom</subfield><subfield code="4">730</subfield></datafield>'
        )

        node = _unimarc_book("00000nam  2200000   4500", credits)

        record = metadata.READERS[decoders.Reader.UNIMARC](node, _UNIMARC)

        assert record is not None
        assert record.author == "Ana Exemplo, Bea Outra, Cris Terceira"

    @pytest.mark.parametrize(
        ("title", "expected"),
        [
            # `$h` and `$i` are the volume's number and name: `245 $n` and `$p`.
            (
                '<subfield code="a">Saga</subfield><subfield code="h">2</subfield>'
                '<subfield code="i">Il ritorno</subfield>',
                ("Il ritorno", None, "Saga", 2.0),
            ),
            # `$d`, a parallel title, becomes `245 $b`.
            (
                '<subfield code="a">Stoner</subfield><subfield code="d">Stoner in English</subfield>',
                ("Stoner", "Stoner in English", None, None),
            ),
        ],
    )
    def test_a_title_s_parts_reach_the_245_subfields_that_read_them(self, title, expected):
        node = ElementTree.fromstring(
            f'<record xmlns="{marc_fields.NAMESPACE}"><leader>00000nam  2200000   4500</leader>'
            f'<datafield tag="200" ind1="1" ind2=" ">{title}</datafield></record>'
        )

        record = metadata.READERS[decoders.Reader.UNIMARC](node, _UNIMARC)

        assert record is not None
        assert (record.title, record.subtitle, record.series_name, record.series_index) == expected

    def test_an_isbn_qualified_in_010_b_loses_to_one_stating_none(self):
        """`010 $b` is written inline after the number, the legacy qualifier."""
        isbns = (
            '<datafield tag="010" ind1=" " ind2=" "><subfield code="a">978-3-16-148410-0</subfield>'
            '<subfield code="b">broch.</subfield></datafield>'
            '<datafield tag="010" ind1=" " ind2=" ">'
            '<subfield code="a">978-0-306-40615-7</subfield></datafield>'
        )

        node = _unimarc_book("00000nam  2200000   4500", isbns)

        record = metadata.READERS[decoders.Reader.UNIMARC](node, _UNIMARC)

        assert record is not None
        assert record.isbn == "9780306406157"

    def test_a_lookup_finds_the_record_claiming_the_isbn_among_those_that_do_not(self):
        root = ElementTree.parse(SBN_UNIMARC).getroot()

        found = metadata._LOOKUP_READERS[decoders.Reader.UNIMARC](root, "9788845926839", _UNIMARC)

        assert found.outcome is Outcome.FOUND
        assert found.record is not None
        assert found.record.title == "Chiamate telefoniche"

    def test_a_search_answers_the_books_and_nothing_else(self):
        root = ElementTree.parse(SBN_UNIMARC).getroot()

        found = metadata._SEARCH_READERS[decoders.Reader.UNIMARC](root, _UNIMARC)

        assert [record.isbn for record in found] == ["9788842080510", "9788845926839"]


class TestTheDublinCoreCataloguesReadTheSharedFreeListRules:
    """The BnF reads `identifier`, `date` and `language` by `bibliographic`'s
    rules, the ones the harvester reads; the NKP reads `date` and `language` by
    them and stamps the ISBN it was asked for."""

    @staticmethod
    def _bnf(*elements: str) -> Any:
        return metadata._bnf_record(
            ElementTree.fromstring(
                '<record xmlns:dc="http://purl.org/dc/elements/1.1/">'
                "<dc:title>Un livre</dc:title><dc:type>text</dc:type>"
                "<dc:format>200 p.</dc:format>" + "".join(elements) + "</record>"
            ),
            source="bnf",
        )

    def test_a_bare_ten_digits_is_not_the_bnf_record_s_isbn(self):
        record = self._bnf("<dc:identifier>0441172717</dc:identifier>")

        assert record is not None
        assert record.isbn is None

    def test_the_nkp_record_s_year_is_its_earliest_date(self):
        record = metadata._nkp_record(
            ElementTree.fromstring(
                "<dc-record><title>Kniha</title><type>text</type><format>200 s.</format>"
                "<date>2003</date><date>©2002</date></dc-record>"
            ),
            "9788072033034",
            source="nkp",
        )

        assert record is not None
        assert record.year == 2002

    def test_a_language_tag_is_read_from_a_bnf_record(self):
        record = self._bnf("<dc:language>en-GB</dc:language>")

        assert record is not None
        assert record.language == "en"


#: An SRU reply holding no record: the target answered, and held nothing.
_SRU_NO_RECORDS = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<searchRetrieveResponse xmlns="http://www.loc.gov/zing/srw/">'
    "<version>1.2</version><numberOfRecords>0</numberOfRecords>"
    "</searchRetrieveResponse>"
)


class TestProbe:
    """`metadata.probe` through the scan's own SRU door, with what each reply reads as.

    A registry entry is the target, because it is what the test action asks
    with no login: an Alma SRU server in the profile every entry shares.
    """

    TARGET = registry.ENTRIES[RegisteredCatalogue.NLS].target
    ISBN = registry.ENTRIES[RegisteredCatalogue.NLS].evidence.isbn

    async def _probed(self, reply: httpx.Response | Exception) -> Disposition:
        with respx.mock(assert_all_called=True) as mock:
            mock.get(url__startswith=self.TARGET.base_url).mock(side_effect=[reply])
            return await metadata.probe(self.TARGET, self.ISBN, access=access())

    async def test_a_reply_holding_no_record_is_answered_nothing(self):
        disposition = await self._probed(httpx.Response(200, text=_SRU_NO_RECORDS))
        assert disposition is Disposition.ANSWERED_NOTHING

    async def test_a_diagnostic_is_a_refusal(self):
        disposition = await self._probed(httpx.Response(200, text=BNA_UNAUTHENTICATED))
        assert disposition is Disposition.REFUSED

    async def test_an_error_status_is_a_refusal(self):
        disposition = await self._probed(httpx.Response(500, text="no"))
        assert disposition is Disposition.REFUSED

    async def test_a_connection_that_fails_is_unreachable(self):
        disposition = await self._probed(httpx.ConnectError("refused"))
        assert disposition is Disposition.UNREACHABLE

    async def test_a_rate_limit_is_a_refusal(self):
        disposition = await self._probed(httpx.Response(429, text="slow down"))
        assert disposition is Disposition.REFUSED

    async def test_a_reply_that_is_not_xml_is_a_refusal(self):
        disposition = await self._probed(httpx.Response(200, text="<html><p>Service page"))
        assert disposition is Disposition.REFUSED

    @pytest.mark.parametrize(
        "refusal",
        [fetch.ResponseTooLarge, fetch.RedirectedOffHost, fetch.TooManyRedirects, fetch.UnrequestedEncoding],
    )
    async def test_a_reply_fetch_refuses_to_read_is_a_refusal(self, refusal):
        disposition = await self._probed(refusal("refused"))
        assert disposition is Disposition.REFUSED

    async def test_a_missed_deadline_is_unreachable(self):
        disposition = await self._probed(fetch.DeadlineExceeded("late"))
        assert disposition is Disposition.UNREACHABLE

    async def test_a_login_reaches_a_seeded_sources_door_from_the_access(self):
        target = dataclasses.replace(self.TARGET, source=CatalogueSource.DNB)
        login = credentials.Credential(credentials.origin_of(target.base_url), "alice", "hunter2")
        with respx.mock(assert_all_called=True) as mock:
            route = mock.get(url__startswith=target.base_url).mock(
                side_effect=[httpx.Response(200, text=_SRU_NO_RECORDS)]
            )
            await metadata.probe(target, self.ISBN, access=access(logins={CatalogueSource.DNB: login}))
            assert "authorization" in route.calls.last.request.headers


@dataclass
class _SearchRaises(FakeSession):
    """A Z39.50 target whose every search fails with `failure`."""

    failure: Exception = field(default_factory=lambda: z3950.Refused(101, "Access-control failure"))

    def search(self, pqf: str) -> int:
        super().search(pqf)
        raise self.failure


class TestProbeAtTheOtherDoors:
    """The refused and unreachable split where it is not the SRU door's: Z39.50 and the web APIs."""

    ISBN = "9780743273565"

    @pytest.mark.parametrize(
        ("failure", "disposition"),
        [
            (z3950.Refused(101, "Access-control failure"), Disposition.REFUSED),
            (z3950.Unrenderable("no syntax it can render"), Disposition.REFUSED),
            (z3950.ResponseTooLarge("past the cap"), Disposition.REFUSED),
            (UnicodeDecodeError("utf-8", b"\xff", 0, 1, "not UTF-8"), Disposition.REFUSED),
            (z3950.Unreachable("no route"), Disposition.UNREACHABLE),
            (z3950.DeadlineExceeded("late"), Disposition.UNREACHABLE),
            (z3950.Closed("hung up"), Disposition.UNREACHABLE),
        ],
    )
    async def test_a_z3950_failure_reads_as_what_it_was(self, monkeypatch, failure, disposition):
        client = FakeClient(session=_SearchRaises(failure=failure))
        monkeypatch.setattr(z3950, "_default_client", lambda: client)
        assert await metadata.probe(z3950_row(), self.ISBN, access=access()) is disposition

    @pytest.mark.parametrize(
        ("reply", "disposition"),
        [
            (httpx.Response(403, json={}), Disposition.REFUSED),
            (fetch.ResponseTooLarge("past the cap"), Disposition.REFUSED),
            (httpx.ConnectError("refused"), Disposition.UNREACHABLE),
        ],
    )
    async def test_a_google_books_failure_reads_as_what_it_was(self, reply, disposition):
        target = targets.SEEDED[CatalogueSource.GOOGLE_BOOKS]
        with respx.mock(assert_all_called=True) as mock:
            mock.get(url__startswith=target.base_url).mock(side_effect=[reply])
            assert await metadata.probe(target, self.ISBN, access=access(api_key="a-key")) is disposition

    @pytest.mark.parametrize(
        ("reply", "disposition"),
        [
            (httpx.Response(500, text="no"), Disposition.REFUSED),
            (httpx.Response(200, text="not json"), Disposition.REFUSED),
            (fetch.ResponseTooLarge("past the cap"), Disposition.REFUSED),
            (httpx.ConnectError("refused"), Disposition.UNREACHABLE),
        ],
    )
    async def test_an_open_library_failure_reads_as_what_it_was(self, reply, disposition):
        target = targets.SEEDED[CatalogueSource.OPEN_LIBRARY]
        with respx.mock(assert_all_called=True) as mock:
            mock.get(url__startswith=target.base_url).mock(side_effect=[reply])
            assert await metadata.probe(target, self.ISBN, access=access()) is disposition


class TestAPickedEntryIsAskedAtTheTail:
    """`sources.Plan.picked` through `metadata.lookup`: after every seeded source, and only then."""

    NLS = registry.ENTRIES[RegisteredCatalogue.NLS].target
    #: English, so outside every remit and the whole seeded tail is asked.
    ISBN = "9780306406157"

    @staticmethod
    def _asking(monkeypatch: pytest.MonkeyPatch, holder: str) -> list[tuple[str, Any]]:
        """Stand one door in front of every catalogue, where only `holder` has the book.

        Returns what was asked, in order, with the login each request carried.
        """
        asked: list[tuple[str, Any]] = []

        async def door(target: Any, isbn: str, api_key: str, *, credential: Any = None) -> metadata.Lookup:
            name = target.source.value
            asked.append((name, credential))
            if name != holder:
                return metadata.Lookup(metadata.Outcome.NOT_FOUND)
            record = Record(source=name, isbn=isbn, title="Held here")
            return metadata.Lookup(metadata.Outcome.FOUND, record=record, source=name)

        async def no_cover(
            raw_isbn: str, supplied: str | None = None, deadline: float | None = None
        ) -> str | None:
            return None

        monkeypatch.setattr(metadata, "_lookup_one", door)
        monkeypatch.setattr(covers, "resolve", no_cover)
        metadata.clear_cache()
        return asked

    def _picked(self, plan: sources.Plan = ALL_SOURCES) -> sources.Plan:
        return dataclasses.replace(plan, picked=(self.NLS,))

    async def test_a_pick_answers_once_every_seeded_source_missed(self, monkeypatch):
        asked = self._asking(monkeypatch, "nls")
        plan = self._picked()
        result = await metadata.lookup(self.ISBN, access=access(plan))

        assert result.outcome is metadata.Outcome.FOUND
        assert result.source == "nls"
        seeded = (*plan.lookup_together, *plan.lookup_in_turn(registration_group(self.ISBN)))
        assert [name for name, _ in asked] == [*seeded, "nls"]

    async def test_a_pick_is_not_asked_when_a_seeded_source_answers(self, monkeypatch):
        asked = self._asking(monkeypatch, ALL_SOURCES.lookup_in_turn(registration_group(self.ISBN))[-1])
        result = await metadata.lookup(self.ISBN, access=access(self._picked()))

        assert result.outcome is metadata.Outcome.FOUND
        assert "nls" not in [name for name, _ in asked]

    async def test_a_pick_carries_no_login(self, monkeypatch):
        asked = self._asking(monkeypatch, "nls")
        login = credentials.Credential(credentials.origin_of(self.NLS.base_url), "alice", "hunter2")
        logins = dict.fromkeys(sources.LOOKUP_SOURCES, login)
        await metadata.lookup(self.ISBN, access=access(self._picked(), logins=logins))

        assert asked[-1] == ("nls", None)

    async def test_a_library_asking_only_a_pick_misses_as_not_found(self, monkeypatch):
        # NO_SOURCES tells an admin to switch a catalogue back on, and this
        # library has one to ask.
        asked = self._asking(monkeypatch, "nobody")
        plan = self._picked(sources.in_force(ALL_SOURCES, frozenset()))
        result = await metadata.lookup(self.ISBN, access=access(plan))

        assert result.outcome is metadata.Outcome.NOT_FOUND
        assert asked == [("nls", None)]

    async def test_a_miss_cached_before_a_pick_does_not_answer_after_it(self, monkeypatch):
        self._asking(monkeypatch, "nls")
        before = await metadata.lookup(self.ISBN, access=access(ALL_SOURCES))
        after = await metadata.lookup(self.ISBN, access=access(self._picked()))

        assert before.outcome is metadata.Outcome.NOT_FOUND
        assert after.outcome is metadata.Outcome.FOUND

    @pytest.mark.parametrize(
        ("held", "outcome"),
        [("9783701716678", metadata.Outcome.NOT_FOUND), (ISBN, metadata.Outcome.FOUND)],
        ids=["another-isbn-is-refused", "this-isbn-is-found"],
    )
    async def test_a_pick_is_held_to_the_isbn_it_was_asked(self, held, outcome):
        """Through the real SRU door: a pick's record naming another ISBN is a miss.

        The found arm shows the reply is read at all, so the miss is the identity check's.
        """
        plan = self._picked(sources.in_force(ALL_SOURCES, frozenset()))
        reply = _oenb_envelope(_marc_record(isbn=held))
        with respx.mock(assert_all_called=False) as mock:
            silence_covers(mock)
            route = mock.get(url__startswith=self.NLS.base_url).mock(return_value=_xml(reply))
            result = await metadata.lookup(self.ISBN, access=access(plan))

        assert route.called
        assert result.outcome is outcome
        assert ("nls", outcome) in result.attempts


class TestAForkAndATypedRowReachTheLookup:
    """`sources.Plan.forked` and `.added` through `metadata.lookup`."""

    TYPED = dataclasses.replace(
        targets.SEEDED[CatalogueSource.K10PLUS],
        source=targets.AddedCatalogue("added_0123abcd"),
        answers_search=False,
    )
    ISBN = TestAPickedEntryIsAskedAtTheTail.ISBN

    async def test_a_typed_row_is_asked_after_the_picks_and_carries_no_login(self, monkeypatch):
        asked = TestAPickedEntryIsAskedAtTheTail._asking(monkeypatch, "added_0123abcd")
        login = credentials.Credential(credentials.origin_of(self.TYPED.base_url), "alice", "hunter2")
        logins = dict.fromkeys(sources.LOOKUP_SOURCES, login)
        plan = dataclasses.replace(
            ALL_SOURCES, picked=(TestAPickedEntryIsAskedAtTheTail.NLS,), added=(self.TYPED,)
        )
        result = await metadata.lookup(self.ISBN, access=access(plan, logins=logins))

        assert result.source == "added_0123abcd"
        assert [name for name, _ in asked][-2:] == ["nls", "added_0123abcd"]
        assert asked[-1] == ("added_0123abcd", None)

    async def test_a_forked_source_is_asked_as_its_fork_in_either_tier(self, monkeypatch):
        asked: list[Any] = []

        async def door(target: Any, isbn: str, api_key: str, *, credential: Any = None) -> metadata.Lookup:
            asked.append(target)
            return metadata.Lookup(metadata.Outcome.NOT_FOUND)

        monkeypatch.setattr(metadata, "_lookup_one", door)
        metadata.clear_cache()
        first = ALL_SOURCES.lookup_together[0]
        tail = ALL_SOURCES.lookup_in_turn(registration_group(self.ISBN))[0]
        forks = {
            name: dataclasses.replace(targets.SEEDED[name], timeout_seconds=1.5) for name in (first, tail)
        }
        plan = dataclasses.replace(ALL_SOURCES, forked=forks)
        await metadata.lookup(self.ISBN, access=access(plan))

        asked_for = {target.source: target for target in asked}
        assert asked_for[first] is forks[first]
        assert asked_for[tail] is forks[tail]

    @staticmethod
    def _resolving(monkeypatch: pytest.MonkeyPatch, address: str) -> list[tuple[str, int]]:
        """Answer every name the typed door asks about with `address`, and record each ask."""
        asked: list[tuple[str, int]] = []

        async def resolver(host: str, port: int) -> tuple[str, ...]:
            asked.append((host, port))
            return (address,)

        monkeypatch.setattr(fetch, "system_resolver", resolver)
        return asked

    async def test_a_typed_sru_row_is_asked_at_the_address_its_door_classified(self, monkeypatch):
        asked = self._resolving(monkeypatch, "93.184.216.34")

        with respx.mock(assert_all_called=False) as mock:
            route = mock.get(host="93.184.216.34").respond(500)
            result = await metadata._lookup_one(self.TYPED, self.ISBN, "", credential=None)

        assert route.called
        assert route.calls.last.request.headers["host"] == "sru.k10plus.de"
        assert set(asked) == {("sru.k10plus.de", 443)}
        assert result.outcome is metadata.Outcome.UNAVAILABLE

    async def test_a_typed_z3950_row_at_a_private_address_opens_no_association(self, monkeypatch):
        asked = self._resolving(monkeypatch, "10.0.0.1")
        typed = dataclasses.replace(_Z3950_LOOKUPS[0], source=targets.AddedCatalogue("added_0123abcd"))
        opened: list[bool] = []
        monkeypatch.setattr(z3950, "_default_client", lambda: opened.append(True))

        result = await metadata._lookup_one(typed, self.ISBN, "", credential=None)

        assert result.outcome is metadata.Outcome.UNAVAILABLE
        assert asked == [(typed.z3950_target.host, typed.z3950_target.port)]
        assert opened == []

    async def test_a_typed_reply_that_redirects_is_unavailable_and_refused(self, monkeypatch):
        # A redirect is a reply, so the source is reported as refusing rather than as silent.
        self._resolving(monkeypatch, "93.184.216.34")

        with respx.mock(assert_all_called=False) as mock:
            mock.get(host="93.184.216.34").respond(
                302, headers={"location": "https://sru.k10plus.de/elsewhere"}
            )
            result = await metadata._lookup_one(self.TYPED, self.ISBN, "", credential=None)

        assert (result.outcome, result.refused) == (metadata.Outcome.UNAVAILABLE, True)
