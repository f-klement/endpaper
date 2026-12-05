"""Money: which currencies a library may charge in, and how many decimals each carries.

**Integer minor units everywhere, and nothing else stored.** An amount is an
`Integer` column named `*_minor`, cents for the euro and yen for the yen, so no
sum ever rounds. The API takes and answers minor units; reading what an admin
typed, and showing an amount, are the frontend's (`lib/money.ts`), from the
code and the exponent this module answers.
"""

import re
from collections.abc import Iterable, Mapping
from types import MappingProxyType
from typing import Final


class UnknownCurrency(ValueError):
    """A code `EXPONENTS` does not hold."""


#: The widest exponent a code may carry. ISO 4217 has two codes with four, CLF
#: and UYW, both units of account rather than money a patron hands over.
EXPONENT_MAX: Final = 3


def exponent_table(pairs: Iterable[tuple[str, int]]) -> Mapping[str, int]:
    """The code to exponent table, refused where a code repeats, is not three
    capital letters, or carries an exponent outside 0 to `EXPONENT_MAX`.

    Raised at import for the vendored list below, so an edit that pastes a
    code twice fails the first test that imports this module rather than
    quietly keeping whichever came second.
    """
    table: dict[str, int] = {}
    for code, exponent in pairs:
        if code in table:
            raise ValueError(f"currency {code} is listed twice")
        if not re.fullmatch(r"[A-Z]{3}", code) or not 0 <= exponent <= EXPONENT_MAX:
            raise ValueError(f"currency {code} with exponent {exponent} cannot be stored")
        table[code] = exponent
    return MappingProxyType(table)


def _each(exponent: int, codes: str) -> list[tuple[str, int]]:
    """One pair per code in a space separated run, all with one exponent."""
    return [(code, exponent) for code in codes.split()]


#: The currencies of ISO 4217 list one, typed by hand rather than fetched, so a
#: code ISO adds or withdraws is changed here by hand: XCG is in and ANG, which
#: it replaces, is out. No fund code, precious metal, testing or "no currency"
#: code, and neither four decimal unit of account. A withdrawn code is left
#: out, since no library starts charging in one.
EXPONENTS: Final = exponent_table(
    (
        *_each(0, "BIF CLP DJF GNF ISK JPY KMF KRW PYG RWF UGX VND VUV XAF XOF XPF"),
        *_each(3, "BHD IQD JOD KWD LYD OMR TND"),
        *_each(
            2,
            "AED AFN ALL AMD AOA ARS AUD AWG AZN BAM BBD BDT BGN BMD BND BOB BRL BSD BTN BWP "
            "BYN BZD CAD CDF CHF CNY COP CRC CUP CVE CZK DKK DOP DZD EGP ERN ETB EUR FJD FKP "
            "GBP GEL GHS GIP GMD GTQ GYD HKD HNL HTG HUF IDR ILS INR IRR JMD KES KGS KHR KPW "
            "KYD KZT LAK LBP LKR LRD LSL MAD MDL MGA MKD MMK MNT MOP MRU MUR MVR MWK MXN MYR "
            "MZN NAD NGN NIO NOK NPR NZD PAB PEN PGK PHP PKR PLN QAR RON RSD RUB SAR SBD SCR "
            "SDG SEK SGD SHP SLE SOS SRD SSP STN SVC SYP SZL THB TJS TMT TOP TRY TTD TWD TZS "
            "UAH USD UYU UZS VED VES WST XCD XCG YER ZAR ZMW ZWG",
        ),
    )
)


def exponent(code: str) -> int:
    """How many decimals `code` carries, or `UnknownCurrency`."""
    try:
        return EXPONENTS[code]
    except KeyError:
        raise UnknownCurrency(f"{code!r} is not a currency this library may charge in") from None
