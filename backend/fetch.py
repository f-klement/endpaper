"""One door for the catalogue requests this app makes, and every bound on them.

`metadata.py` and `google_books.py` ask the third party catalogue sources for records,
most of them over HTTP. Every one of those HTTP requests used to be built by
hand: nine `httpx.AsyncClient(...)` constructions in `metadata.py` and one in
`google_books.py`, each repeating the
timeout, each following redirects anywhere, and none of them bounding the bytes
read or the seconds spent. This module is the single definition of all four.

**Covers are deliberately not a caller of `get`, and that is the answer to "why
is there not one outbound policy for the whole app".** `covers.py` answers a
different question: `cover_url` arrives on `BookCreate` from any signed in
member, so the host is chosen by an attacker and has to be tested against an
allowlist (`covers.is_fetchable`) on every hop. Folding them together would mean
adding every catalogue host to `COVER_HOSTS`, and `COVER_HOSTS` is what the
CSP's `img-src` is generated from: the merge would widen the browser policy to
pay for a fetch policy. What the two do share is the *shape* of the read loop,
and both now have it: refuse a hop the door's own rule does not admit, count raw
bytes, stop at a deadline. **Not the same rule**, which the paragraph after next
is about. See `docs/security.md`.

**That argument is about the allowlist and says nothing about the address policy
this module also holds**, which touches neither `COVER_HOSTS` nor the CSP. So
`covers.py` takes the policy without taking the read loop: it builds its clients
with `pinned_client(PUBLIC_ADDRESSES, ...)` and walks its own hops. Its hop rule
is the reason the read loop could not come with it. `_same_host_hop` refuses a
redirect that changes host, and the Open Library chain **is** a change of host,
`covers.openlibrary.org` to `archive.org` to `ia<n>.us.archive.org`, so a shared
walk would mean this module accepting a hop rule from its caller: a widening of
every door here to buy one elsewhere.

**"There is no allowlist here because the host is a module constant" is true of
`metadata.py` and `google_books.py` and is no longer true of this module's
callers as a set.** Within `metadata.py` it holds for the targets that go out
through `Door.SHIPPED`: the seeded roster, a fork of it, which stores only its
edits and never an address, and a registry pick, whose address is in the build.
A catalogue an admin typed is `Door.TYPED`: its address is the row's, so it is
resolved, refused unless public, pinned, held to `typed_port` and refused any
redirect. Every catalogue client and every Z39.50 address comes from what `admit`
returns, so no request reaches a catalogue without naming a door.

`opds.py` is the third caller, and its address is typed by an admin, which is
#131's concession 1 arriving. It is admitted here rather than given a fourth
read loop because a fourth copy of these four bounds is how one of them comes
to be missing, and because it brings its own admission rule and its own origin
pin and applies both **before** every call into this module: no byte of any
response it reads may move the address of the next request.

What this module contributes to that is two things. The hop guard, which refuses
a redirect off the host whoever the caller is. And **the address policy**:
`pinned_client` resolves the name once, classifies every address it answers
with, and connects to the literal that passed, so the address a policy refused
is one no lookup afterwards can restore. That is resolve-then-pin, and it is
what makes an address range refusal worth writing down: on the URL text alone it
would be a bound that a name resolving into the range walks straight past.
**Which classes a door admits is the door's own decision** and the two policies
here differ: read `opds.py`'s docstring for what a household server may be at.
"""

import asyncio
import ipaddress
import json as jsonlib
import logging
import re
import socket
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import Enum, StrEnum
from pathlib import Path
from typing import Any, BinaryIO, Final, Protocol, assert_never
from urllib.parse import SplitResult, urljoin, urlsplit

import httpx

import logs
from deadline import in_, left

logger = logging.getLogger("endpaper.fetch")

#: The wall clock budget for **one whole request**, redirects and body included.
#:
#: **Not a per-operation timeout, and the distinction is the whole point.**
#: httpx applies `timeout=` to each read separately, so a server trickling one
#: chunk just under the limit holds the connection forever: measured on httpx
#: 0.28.1, twenty bytes at 0.9s apiece completed in 18.0s under a 1.0s timeout.
#: At a 2 MiB cap and 10 second reads that is about 109 days for one request,
#: which is exactly the worker-holding this constant is meant to prevent.
#:
#: **Enforced by `asyncio.timeout` around the whole walk, and nothing weaker
#: works.** Shrinking each read's own timeout and testing the clock between
#: chunks was the first attempt and it overshot by a full budget, because the
#: per-read value is fixed before the stream opens and the clock is only
#: consulted once a chunk has already arrived: measured, a 1.0 second budget
#: returned after 1.982s. `get` has the numbers.
#:
#: 10 seconds is generous against the measurements: the largest honest body,
#: 687,481 bytes of MARC from K10plus, arrived in 0.60s.
TIMEOUT_SECONDS: Final = 10

#: How many redirects a catalogue may spend, per request.
#:
#: Two, matching `covers.MAX_REDIRECTS`. Measured live 2026-08-27 with
#: redirects **off**, exactly one source redirects at all: Open Library answers
#: `/isbn/{isbn}.json` with a single 302 to `/books/{key}.json` on its own host.
#: Nothing here needs a chain.
MAX_REDIRECTS: Final = 2

#: The most a catalogue may answer with, counted on the wire.
#:
#: **2 MiB rather than the 1 MB an earlier round proposed, because that number
#: was sampling the tail rather than bounding it.** `docs/decisions.md` measured
#: the largest honest body at 587,810 bytes on 2026-08-24; widening the query
#: sample two days later found 687,481 (K10plus, `pica.all=geschichte
#: deutschland`, 50 records), and nothing says a third sample would not find
#: more. 1 MB was 1.52x the second figure and 1.78x the first, which is a margin
#: that moved when somebody looked harder. This is 3.05x.
#:
#: What it defends: a hostile or broken source filling a pod limited to 512Mi,
#: where a 1.8 GB peak has already caused an OOMKill once. `metadata.search`
#: asks every search source at once and parsing retains a measured 15.28x the
#: wire bytes, so the worst case this admits is the search sources x 2 MiB x
#: 15.28.
#:
#: **Which makes the ceiling sixteen concurrent sources.** 536,870,912 divided
#: by (2,097,152 x 15.28) is 16.75, so a seventeenth search source exceeds the
#: pod outright, and `tests/test_fetch.py::test_the_default_cap_fits_the_pod_it_runs_in`
#: fails first. **What counts against it is the sources a search asks at once,
#: and not the roster**: a lookup asks the leading pair together and the rest
#: one at a time, so a source that answers lookups only does not move this. The
#: provider list (`sources.py`) lets a library switch
#: sources **off**, never on beyond the roster, so nothing a household does
#: moves this: the bound is the size of the search roster, which is why
#: `tests/test_fetch.py::_concurrent_search_sources` counts
#: `sources.SEARCH_SOURCES` rather than whatever is enabled.
#: Eight *honest* worst cases is about 5.07 MiB on the wire and about 81 MB
#: parsed. The eighth is the NLG, and the figure is its **largest** measured
#: page, 604,964 bytes (`dc.title=history`, 50 records, 2026-08-31), not the
#: 287,736 a Greek language query happened to cost. The seventh was the ÖNB, at
#: 516,771 bytes (`alma.publisher=Zsolnay`, 2026-08-27). Picking the smaller
#: page each time would be this comment's own version of sampling the tail
#: rather than bounding it, which is the mistake the paragraph above exists to
#: record.
#:
#: **That 5.07 is two measured pages added to a base that was already rounded**,
#: the "4 MiB" the six-source version of this sentence carried, whose per source
#: bodies were not written down. So it is exact in its two newest terms and
#: rounded in the rest, and anyone re-deriving it from six live responses should
#: expect to land near rather than on it.
#:
#: **Going over is not an error the reader sees.** Every caller already treats a
#: transport failure as "this source is unavailable" and answers from the
#: others, so a cap set slightly low costs one source's rows on one search
#: rather than the request. The `logger.warning` in `get` is the only signal
#: that it ever bit, and there is no metric on it.
MAX_RESPONSE_BYTES: Final = 2_097_152

#: Sent on every request, and the reason is a defect this module shipped with.
#:
#: The first version counted `aiter_bytes()`, which yields the body **after**
#: content decoding. httpx hands the decoder a whole raw chunk and the
#: decompressed allocation therefore happens before the count is compared to the
#: cap, so the cap did not cap. Measured on httpx 0.28.1: a 65,250 byte gzip of
#: 64 MiB of `x` counted 67,108,864 bytes against an 8,192 byte limit, with a
#: 215.8 MB traced peak. `aiter_raw()` on the identical response counted 65,250.
#:
#: So the bytes are counted raw, and compression is not requested, which keeps
#: "the wire bytes" and "the memory" the same number. Measured live, all seventeen
#: sources answer under `identity`: DNB, the BnF, Google Books, the ÖNB, the
#: BNE, the BN_PL, LIBRIS, the Royal Danish Library and BIBSYS gzip when
#: offered and honour this. K10plus, Open Library, the Library of Congress, the
#: NLG, the NKP, the BNA, the BNU and Melinda never compressed anyway, the BNA
#: measured 2026-09-07 over 53 requests, the BNU 2026-11-07, 900 bytes under both
#: `gzip` and `identity` with no `content-encoding` on either, and Melinda
#: 2026-11-16, 10,226 bytes under both. The BN_PL, LIBRIS, the Royal Danish Library and
#: BIBSYS answered 11,573, 14,660, 7,134 and 8,662 bytes under `identity`
#: against 1,917, 2,651, 1,334 and 1,457 under `gzip` on 2026-11-16.
#: The one that would cost most, K10plus at 687,481 bytes, is uncompressed today
#: either way.
#:
#: **The two newest were each measured both ways rather than assumed**, because
#: a source that ignored the header would put a decompressed body past the cap.
#: The ÖNB was the seventh: one `alma.title=wien` page at `maximumRecords=50` is
#: **295,821 bytes** under `accept-encoding: identity` and **25,934** under
#: `gzip, deflate, br`, both 2026-08-27, so it honours the header. The NLG is
#: the eighth: `dc.title=history` at 50 records is **604,964 bytes under both**,
#: with no `content-encoding` on either reply, 2026-08-31, so it compresses
#: nothing to begin with. The NKP is the ninth and behaves the same way, 7,362
#: bytes under both with no `content-encoding`, 2026-08-31.
#:
#: **The lookup only sources do not enter the arithmetic below**, and that is
#: the one place this file's counts and the roster's diverge. The bound is on
#: what `metadata.search` asks **concurrently**, which is
#: `sources.SEARCH_SOURCES`, and none of the NKP, the BNE, the BNA, the BNU, the
#: BN_PL, LIBRIS and the three Nordic catalogues answers a title search: the NKP's,
#: the BNA's and the BNU's servers render one populated record per response
#: whatever page size is asked for, and the search gain of the others was never
#: measured. So the fan out is still
#: eight and every figure below is unchanged.
_IDENTITY: Final = {"accept-encoding": "identity"}


class Credential(Protocol):
    """What this module needs of a credential, which is one method.

    **A protocol rather than an import, and the reason is a dependency
    direction.** `credentials.Credential` is the implementation and it lives in
    a module that reaches the ORM; this is the outbound door, and the door
    knowing about the database would put SQLAlchemy behind every catalogue
    request. So the door states what it needs and the store satisfies it, the
    same shape `z3950.py` uses for its client.

    The method takes the URL of the hop about to be made and answers the headers
    that may go on it, which for anything but the origin the credential was set
    for is nothing at all.
    """

    def header_for(self, url: str) -> dict[str, str]: ...


class FetchRefused(httpx.HTTPError):
    """This module declined to finish a request, on its own rules.

    **An `httpx.HTTPError` on purpose, and that is what made these bounds cost
    nothing at the call sites.** Every caller in `metadata.py` and
    `google_books.py` already catches `httpx.HTTPError` and degrades to
    `Outcome.UNAVAILABLE` or an empty list, so a refusal lands in the handler a
    timeout already lands in. A separate hierarchy would have needed an `except`
    clause added at ten sites, which is ten chances to miss one and turn a
    hostile response into a 500. Same reasoning as `metadata._parsed`, which
    raises `ParseError` because its eleven callers already caught that. Eleven,
    counted 2026-09-03 and not eight: there are three functions named `_parsed`
    in this backend, and `marc.py` defines and calls its own despite importing
    `metadata`, so counting the name across the tree gives sixteen and counting
    the callers of the one named here gives eleven.
    """


class ResponseTooLarge(FetchRefused):
    """More than `MAX_RESPONSE_BYTES` on the wire."""


class DeadlineExceeded(FetchRefused):
    """More than `TIMEOUT_SECONDS` of wall clock for one request."""


class RedirectedOffHost(FetchRefused):
    """A catalogue tried to send this server somewhere else.

    **This is the SSRF for the catalogue callers.** There the first host is a
    module constant, so an attacker cannot pick it; a redirect is how they would
    pick the second. For `opds.py` the first host is an admin's and a redirect
    is one of two ways a response could pick the second, the other being a
    paging link, which that module refuses against the same origin this does.

    `targets.SEEDED[CatalogueSource.LOC].base_url` is plaintext
    `http://lx2.loc.gov:210`
    by necessity, so anyone on the path, or anyone answering DNS for the pod,
    can forge a 302 and turn a member's search into a GET at any address the pod
    can reach, cluster ClusterIPs and 169.254.169.254 included, with up to the
    cap reflected into the results if it parses as MODS.

    Refusing costs nothing measurable. Measured live 2026-08-27 with redirects
    off, one source redirects at all and it redirects to itself.
    """


class TooManyRedirects(FetchRefused):
    """A same-host chain longer than `MAX_REDIRECTS`."""


class UnrequestedEncoding(FetchRefused):
    """A body compressed with something this request did not ask for.

    The braces to `_IDENTITY`'s belt. Raw bytes are never expanded, so a server
    ignoring `identity` cannot get past the cap; without this it would instead
    get past the *parser*, as mojibake or a `JSONDecodeError`, which is a
    stranger failure to debug than a source reported unavailable.
    """


class AddressRefused(FetchRefused):
    """The address this name resolved to is not one the caller's policy admits.

    **Not a statement that the host is hostile.** It says the address this
    server was about to open a connection to is in a range the door refuses,
    which is as much as any address policy ever knows. A port `Door.TYPED`
    refuses is refused with this too: it never reached the host either.
    """


class RedirectRefused(FetchRefused):
    """A host on `Door.TYPED` answered with a redirect, which that door never follows.

    **Raised by the transport, so no caller can walk the hop.** A typed host is
    checked where it resolves; the host a `Location` names is chosen by whoever
    answers, so following one would be a request to an address nobody checked
    at write time. A reply rather than silence: `metadata._FETCH_REPLIES` holds it.
    """


class AddressClass(Enum):
    """What kind of address this is, as an outbound policy has to decide it.

    **Seven values, and the seventh is a fallback rather than a range.**
    `RESERVED` is everything the other six did not name: 6to4, Teredo, the
    documentation and benchmarking ranges all land there, and a policy admits
    classes it names rather than whatever was left over. Enumerating what is
    **admitted** is the direction `opds.HOLDING_RELS` gives the reason for.

    **But the fallthrough is not the backstop it reads as, and the difference is
    a measurement.** `classify` reaches it through `is_global`, which on IPv6 is
    defined as `not is_private`, so a range `ipaddress` has not been taught is
    `PUBLIC` here and not `RESERVED`: `fec0::a9fe:a9fe` was admitted by both
    policies until `_NOT_GLOBALLY_REACHABLE` named it. What actually keeps this
    current is the interpreter, and that tuple is the seam for a range it has
    not caught up with.
    """

    UNSPECIFIED = "unspecified"
    LOOPBACK = "loopback"
    LINK_LOCAL = "link-local"
    MULTICAST = "multicast"
    PRIVATE = "private"
    RESERVED = "reserved"
    PUBLIC = "public"


#: The ranges `AddressClass.PRIVATE` means, written out rather than asked for.
#:
#: **`ipaddress.is_private` is not this question and admits things a policy
#: naming private space must not.** Measured on Python 3.14: it answers True for
#: `2001:db8::1`, for `198.18.0.1`, for `203.0.113.5`, for the whole of 6to4 and
#: for Teredo, so a household policy admitting "private" through that property
#: would admit `2002:a9fe:a9fe::1`, whose embedded address is the cloud metadata
#: endpoint. These five are the ranges a machine on somebody's own network
#: actually has.
#:
#: 100.64/10 is here because a household behind a carrier grade NAT has one, and
#: refusing it would refuse that household's own server.
#:
#: **RFC 1918's third block is spelled as an integer, and that is not
#: obfuscation.** The publish pipeline fails on that block's dotted form in any
#: file it publishes, which this one is, so written out it would stop a release
#: rather than fail a test. The guard is untouched by this and still catches
#: somebody writing that address in prose, which is what it is for; this is the
#: one place in the tree that legitimately needs the range itself.
#: `tests/test_fetch.py::TestWhichClassAnAddressIsIn` checks the block is the one
#: intended, by its integer, since a test carrying the dotted form would not
#: publish either.
_PRIVATE_NETWORKS: Final = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.IPv4Network((0xC0A80000, 16)),
    ipaddress.ip_network("100.64.0.0/10"),
    ipaddress.ip_network("fc00::/7"),
)

#: Ranges `ipaddress` does not know are unreachable, refused as `RESERVED`.
#:
#: **`IPv6Address.is_global` is defined as `not is_private`**, so on that family
#: the `RESERVED` fallthrough catches only what the interpreter already refuses,
#: and any v6 range Python's list is missing comes out `PUBLIC` rather than
#: reserved. Measured on Python 3.14: `fec0::a9fe:a9fe` classified `public` and
#: `PUBLIC_ADDRESSES` admitted it.
#:
#: So the freshness of this classification is the interpreter's rather than this
#: file's, and this tuple is where a range it has not caught up with goes.
#: `fec0::/10` is site local, deprecated by RFC 3879 and never a household's own
#: server; `5f00::/16` is the SRv6 block RFC 9602 marks not globally reachable.
_NOT_GLOBALLY_REACHABLE: Final = (
    ipaddress.ip_network("fec0::/10"),
    ipaddress.ip_network("5f00::/16"),
)

#: IPv6 prefixes that carry an IPv4 address in their low 32 bits.
#:
#: **Unwrapped before classification, because two of the three are `is_global`
#: and would otherwise be `PUBLIC`.** Measured on Python 3.14:
#: `::169.254.169.254` (the deprecated IPv4 compatible form) and
#: `64:ff9b::a9fe:a9fe` (the well known NAT64 prefix, which a host with NAT64
#: translates straight back to the v4 address) both answer `is_global=True`,
#: and `::ffff:169.254.169.254` is the mapped form every v4 only check is
#: written round.
#:
#: **6to4 and Teredo are deliberately not unwrapped.** They carry a v4 address
#: too, and both fall to `RESERVED` on their own, so unwrapping would move them
#: from refused-by-every-policy to refused-by-most. Refusing the whole prefix is
#: the stronger answer and the shorter one.
_EMBEDDED_V4: Final = (
    ipaddress.ip_network("::ffff:0:0/96"),
    ipaddress.ip_network("::/96"),
    ipaddress.ip_network("64:ff9b::/96"),
)


def _embedded_ipv4(address: ipaddress.IPv6Address) -> ipaddress.IPv4Address | None:
    """The IPv4 address inside a v6 one, where the prefix carries one.

    **The mapped form is `_EMBEDDED_V4`'s first prefix, and only there**:
    `address.ipv4_mapped` answers exactly what that entry does, so a branch
    for it would be one no test could tell from its absence.
    """
    for network in _EMBEDDED_V4:
        if address in network:
            return ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)
    return None


def classify(address: str | ipaddress.IPv4Address | ipaddress.IPv6Address) -> AddressClass:
    """Which `AddressClass` an address is in. Raises `ValueError` on a non-address.

    **The order is load bearing at the top and at the bottom.** Unspecified and
    loopback are decided before the v4 unwrap, because `::1` and `::` are inside
    `::/96` and unwrapping them first would call `::1` whatever `0.0.0.1` is.
    `is_global` is consulted last, because it is True for multicast on both
    families, measured: `224.0.0.1` and `ff02::1` are both global and neither is
    a host this server has any business connecting to.

    The recursion terminates on the first step: what comes back from
    `_embedded_ipv4` is an `IPv4Address`, and an IPv4 address embeds nothing.
    """
    parsed = ipaddress.ip_address(address)
    if parsed.is_unspecified:
        return AddressClass.UNSPECIFIED
    if parsed.is_loopback:
        return AddressClass.LOOPBACK
    if isinstance(parsed, ipaddress.IPv6Address):
        inner = _embedded_ipv4(parsed)
        if inner is not None:
            return classify(inner)
    return _class_past_the_unwrap(parsed)


def _class_past_the_unwrap(parsed: ipaddress.IPv4Address | ipaddress.IPv6Address) -> AddressClass:
    """`classify`'s bottom half, for an address embedding no IPv4 one.

    In `classify`'s order, which is load bearing for the reason its docstring
    gives: `is_global` last, because it is True for multicast.
    """
    if parsed.is_link_local:
        return AddressClass.LINK_LOCAL
    if parsed.is_multicast:
        return AddressClass.MULTICAST
    if any(parsed in network for network in _PRIVATE_NETWORKS):
        return AddressClass.PRIVATE
    if any(parsed in network for network in _NOT_GLOBALLY_REACHABLE):
        return AddressClass.RESERVED
    if parsed.is_global:
        return AddressClass.PUBLIC
    return AddressClass.RESERVED


@dataclass(frozen=True)
class AddressPolicy:
    """Which classes of address one door will open a connection to.

    **A policy per door rather than one for the application**, because the doors
    do not reach the same places and a single policy would have to be the looser
    of the two: a household's own OPDS server is at `10.0.0.10` or `localhost`,
    so refusing private space there refuses the feature, and a catalogue
    somebody typed has no business at any address inside this cluster.

    `name` is for the log line, so a refusal says which door refused.

    `every_answer` refuses a name when any one of its answers is outside
    `admits`, rather than connecting to the answers inside it. A name nobody
    vouches for that answers both a public and a private address is itself the
    signal; skipping the private answer would still hand that name a door.
    """

    name: str
    admits: frozenset[AddressClass]
    every_answer: bool = False

    def permits(self, address: str) -> bool:
        """Whether this policy will connect to this address.

        Anything that does not parse as an address is refused, which is the same
        answer `covers.is_fetchable` gives a URL it cannot parse: a resolver
        answering something unreadable is not a reason to connect to it.
        """
        try:
            return classify(address) in self.admits
        except ValueError:
            return False


#: The policy for a server on the household's own network, which is `opds.py`.
#:
#: **Loopback and private space are admitted deliberately and that is the whole
#: shape of this row.** A household library server is on the household's own
#: network, so `http://10.0.0.10:8083` and `http://localhost:8083` are the
#: ordinary case rather than the attack.
#:
#: **Link local is refused, and it is the one private range that is never a
#: household's own server.** It is where the cloud metadata endpoint sits, and
#: refusing it is the owner's decision of 2026-09-07 on the OPDS link local
#: ticket: not the literal, which guards the accident and not the attacker, but
#: the resolved address, which is what `PinnedTransport` makes possible.
HOUSEHOLD_ADDRESSES: Final = AddressPolicy(
    name="household",
    admits=frozenset({AddressClass.LOOPBACK, AddressClass.PRIVATE, AddressClass.PUBLIC}),
)

#: The policy for a host on the internet.
#:
#: **Public addresses only**: a cover service or a catalogue an admin names
#: is on the internet, and every other class of address is either this
#: pod's own network or a range no catalogue is served from.
#:
#: **Its caller is `covers.py`**: every image service on `covers.COVER_HOSTS` is
#: on the internet, so this is the set exactly. `Door.TYPED` uses
#: `TYPED_ADDRESSES` below, and adds what neither constant carries: no redirect
#: at all and `typed_port`. A registry pick stays on the shipped door, since
#: its address ships with the build and this policy would refuse one whose
#: address is not public.
PUBLIC_ADDRESSES: Final = AddressPolicy(name="public", admits=frozenset({AddressClass.PUBLIC}))

#: The policy of `Door.TYPED`: `PUBLIC_ADDRESSES`, refusing a name unless every
#: answer is public. **Removing `every_answer` admits a typed name answering
#: `93.184.216.34` and `10.0.0.1`**: the connection would still go to the
#: public literal, but a name whose owner can point it inside this cluster is
#: one whose next answer is a rebinding attempt, and an admin learns that at the
#: form rather than from a request that happened to pass. `covers.py` keeps the looser
#: `PUBLIC_ADDRESSES`, since its hosts ship with the build.
TYPED_ADDRESSES: Final = AddressPolicy(
    name="typed", admits=frozenset({AddressClass.PUBLIC}), every_answer=True
)


class Resolver(Protocol):
    """A name to addresses, asked once per request. The seam tests replace.

    A protocol rather than a function type so a double can be a class with
    state, which is what a rebinding test needs: the second call answers
    differently from the first.
    """

    async def __call__(self, host: str, port: int) -> Sequence[str]: ...


async def system_resolver(host: str, port: int) -> Sequence[str]:
    """Every address this host resolves to, in the order the resolver gave them.

    `loop.getaddrinfo` rather than `socket.getaddrinfo`, because the second
    blocks the event loop for the length of a DNS lookup, which a hostile or
    merely broken nameserver chooses.

    Duplicates are dropped and the order is kept: `dict.fromkeys` is the idiom
    for that, and the order matters because the first admitted address is the
    one connected to.
    """
    infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return tuple(dict.fromkeys(str(info[4][0]) for info in infos))


#: Any UTF-16 surrogate, which in a decoded `str` is always a lone one: a valid
#: pair decodes to the one code point it encodes. See `Fetched.text`.
_LONE_SURROGATE: Final = re.compile("[\ud800-\udfff]")

#: Everything in a JSON body's text that can parse to a surrogate: one already
#: in the text, which `json.loads` lets through by decoding with
#: `surrogatepass`, and an escape whose first two hex digits name one. JSON
#: spells an escape with a lower case `u` only; its hex digits take either case.
#:
#: **A superset, and only that is load bearing.** An escaped backslash before
#: `ud800` and a valid escaped pair both match and cost a walk that changes
#: nothing; a spelling this misses is a surrogate left in the answer, which is
#: a 500. `tests/test_fetch.py` holds each spelling.
_MAY_PARSE_TO_A_SURROGATE: Final = re.compile(r"[\ud800-\udfff]|\\u[dD][89a-fA-F]")


def _without_lone_surrogates(value: Any) -> Any:
    """A parsed JSON value with every lone surrogate in it, key or string, replaced.

    **Walked with a stack, never by recursion**: the value is as deep as the
    parser allowed, which is deeper than this function's own stack would be.
    Containers are repaired in place, since nothing else holds them yet.
    """
    if isinstance(value, str):
        return _LONE_SURROGATE.sub("\N{REPLACEMENT CHARACTER}", value)
    stack = [value]
    while stack:
        node = stack.pop()
        if isinstance(node, list):
            _repair_list(node, stack)
        elif isinstance(node, dict):
            _repair_dict(node, stack)
    return value


def _repair_list(node: list[Any], stack: list[Any]) -> None:
    """Repairs a list's strings in place and pushes its containers onto `stack`."""
    for index, item in enumerate(node):
        if isinstance(item, str):
            node[index] = _LONE_SURROGATE.sub("\N{REPLACEMENT CHARACTER}", item)
        elif isinstance(item, list | dict):
            stack.append(item)


def _repair_dict(node: dict[str, Any], stack: list[Any]) -> None:
    """Repairs a dict's keys and string values in place and pushes its containers onto `stack`."""
    for key, item in list(node.items()):
        if isinstance(item, str):
            item = _LONE_SURROGATE.sub("\N{REPLACEMENT CHARACTER}", item)
        elif isinstance(item, list | dict):
            stack.append(item)
        repaired = _LONE_SURROGATE.sub("\N{REPLACEMENT CHARACTER}", key)
        if repaired != key:
            del node[key]
        node[repaired] = item


@dataclass(frozen=True)
class Fetched:
    """A response whose body has already been read, and bounded.

    Not an `httpx.Response`, because the body here is read inside the client's
    own context manager and several callers touch `.text` after that context
    has closed: an `httpx.Response` streamed and not read raises
    `ResponseNotRead` there. The three attributes callers use keep the names
    httpx gives them, so a call site changes only in how it gets the object.
    """

    status_code: int
    content: bytes
    #: The charset from the `Content-Type` header, or None where it named none.
    encoding: str | None = None

    @property
    def text(self) -> str:
        """The body as text, decoded the way `httpx.Response.text` decodes it.

        `errors="replace"` matches httpx, and the `LookupError` arm stands in
        for its `_is_known_encoding` guard: a catalogue is free to name a
        charset Python has never heard of, and that must cost mojibake rather
        than an exception no caller expects. **`ValueError` is the same
        answer, by base type rather than by member**: `idna` refuses every
        error handler with `UnicodeError`, found by drawing the charset from the
        codec registry, and a name holding a NUL refuses with a plain
        `ValueError`, which the transport does not let through today. Either was
        a `ValueError` past every caller's `ParseError` arm.

        **A lone surrogate is replaced too, because `errors="replace"` does not
        stop four codecs producing one.** `utf_7`, `punycode`,
        `unicode_escape` and `raw_unicode_escape` decode a body such as `+2AA-`
        to a surrogate with no partner, which no XML parser takes:
        `ElementTree.fromstring` raises `UnicodeEncodeError`, a `ValueError`,
        where the catalogue lookups catch `ParseError`. So one source naming
        one of those charsets was a 500 that dropped every other source's
        answer. Replaced here rather than caught at each parse, for the reason
        `json` gives below: every `str` door is covered by construction.
        """
        try:
            text = self.content.decode(self.encoding or "utf-8", errors="replace")
        except LookupError, ValueError:
            text = self.content.decode("utf-8", errors="replace")
        return _LONE_SURROGATE.sub("\N{REPLACEMENT CHARACTER}", text)

    def json(self) -> Any:
        """The body as JSON. Raises `ValueError` on anything else, as httpx does.

        **A body nested deeply enough raises `RecursionError`, and it is
        converted here rather than at each caller.** `json.loads` overflows the
        stack long before the body overflows `MAX_RESPONSE_BYTES`: measured,
        `'{"a":' * 100000 + "1" + "}" * 100000` is 600,001 bytes, under a third
        of the cap, and raises `RecursionError: Stack overflow while decoding a
        JSON object`. `RecursionError` is a `RuntimeError`, so it passes every
        `except ValueError` a reader has and escapes as a 500.

        **Converted here because the alternative is an enumeration.** Adding
        `RecursionError` to each caller's except tuple is a list that has to
        stay complete, and a fix that closed three of seven doors shipped once
        already. Every caller that already handles a body it cannot parse now
        handles this one by construction, and a door written tomorrow is
        covered before it exists. `tests/test_fetch.py` pins the conversion and
        `tests/test_house_rules.py` pins this being the only place a response
        body is parsed.

        **Every string in the answer has its lone surrogates replaced, as
        `text` does.** `json.loads` decodes a `\\ud800` escape to a surrogate
        with no partner, and a response model carrying one fails to serialise:
        one source's title made the lookup answer 500.

        **The repair walks only a body whose text could parse to one**, because
        the walk runs on the event loop and visits every value of a body that
        almost never carries one. The text checked is the one `json.loads`
        decodes bytes to, by the same call.
        """
        try:
            parsed = jsonlib.loads(self.content)
        except RecursionError as failure:
            # Not `raise ValueError(...) from failure` with the original
            # message: `json.loads` phrases this as a stack overflow, which
            # describes this process rather than the body that caused it.
            raise ValueError("Body is nested too deeply to parse as JSON") from failure
        text = self.content.decode(jsonlib.detect_encoding(self.content), "surrogatepass")
        if _MAY_PARSE_TO_A_SURROGATE.search(text) is None:
            return parsed
        return _without_lone_surrogates(parsed)


#: Who this is, for the services being asked.
#:
#: **Set because a source asked for it in writing.** lobid's usage policy asks
#: for "a meaningful, recurring string" so the hbz can tell one caller from
#: another in its statistics, and asks that it stay the same for the life of a
#: project. It costs nothing and it is the only thing any of these services has
#: asked of this app in return for answering without a key.
#:
#: **No version number and no contact address.** A version would change with
#: every release, which is the opposite of what was asked for, and an address
#: here would be one in every published image. The project's own name is the
#: whole of the identification, and it names software rather than a person.
#:
#: Set on the client rather than per request, like `_IDENTITY` and for the same
#: reason: it holds for anything this client is used for.
_AGENT: Final = {"user-agent": "endpaper"}


class Door(Enum):
    """Which catalogue client a target's requests go out through.

    **`targets.Target.door` derives it from the target's identity type and
    nothing else**, so no column, flag or archive can make an admin typed host
    claim the shipped door's same host redirects and unpinned resolution.
    `admit` turns a door into the only handle a request can be made with.
    """

    #: The seeded roster, a fork of it, and a registry pick: every address is in
    #: the build, so the shipped client and its same host hop rule hold.
    SHIPPED = "shipped"
    #: A catalogue an admin typed, `targets.AddedCatalogue`: its host is chosen
    #: at runtime, so its requests are pinned to a public address, on a port
    #: `typed_port` admits, and follow no redirect.
    TYPED = "typed"


#: The privileged ports `Door.TYPED` still opens: HTTP, HTTPS and Z39.50.
_TYPED_PRIVILEGED_PORTS: Final = frozenset({80, 443, 210})


def typed_port(port: int) -> bool:
    """Whether `Door.TYPED` may connect to `port`: 80, 443, 210, or 1024 to 65535 (owner, Q216).

    **Every other privileged port is refused** because each is a service that is
    not a catalogue, mail among them, and a request this server sends to one is a
    foothold in another protocol. An unusual port above 1023 stays open, because a
    regional catalogue on one is who a typed catalogue exists for. `docs/security.md`
    names an egress network policy as the bound outside this one.
    """
    return port in _TYPED_PRIVILEGED_PORTS or 1024 <= port <= 65535


class AddressFault(StrEnum):
    """Why `typed_address` refuses a typed SRU address. The values are what an admin is told."""

    UNPARSEABLE = "unparseable"
    SCHEME = "scheme"
    CREDENTIALS = "credentials"
    QUERY = "query"
    PORT = "port"


#: What no typed address may hold anywhere: whitespace, a control character, or
#: anything outside ASCII. A host name outside ASCII is typed in its punycode form.
_NOT_IN_AN_ADDRESS: Final = re.compile(r"[^\x21-\x7e]")


def typed_address(url: str) -> AddressFault | None:
    """What is wrong with `url` as a typed SRU catalogue's address, or None.

    **Text only; it asks nothing of the network.** Where the host resolves is
    `Admitted.literal`'s question at write time and `PinnedTransport`'s on every
    request. Refused: a scheme other than http or https; any userinfo, since
    `https://catalogue.dnb.de@evil.test/sru` reaches `evil.test`; any query or
    fragment, since the door builds the query from the row's index and a typed
    one would be a second, unchecked spelling of it; a port `typed_port` refuses;
    and a string `urlsplit` and httpx read as different hosts.
    """
    if _NOT_IN_AN_ADDRESS.search(url):
        return AddressFault.UNPARSEABLE
    try:
        parts = urlsplit(url)
        parsed = httpx.URL(url)
        parts.port  # noqa: B018  # a port out of range or not a number raises only when read
    except ValueError, httpx.InvalidURL:
        return AddressFault.UNPARSEABLE
    return _fault_in(url, parts, parsed)


def _fault_in(url: str, parts: SplitResult, parsed: httpx.URL) -> AddressFault | None:
    """`typed_address`'s checks on an address that parsed, the first that fails."""
    # `raw_host`, the punycode form `PinnedTransport` resolves, and not `host`,
    # which httpx decodes to unicode: compared with that, every punycode name
    # `_NOT_IN_AN_ADDRESS` tells an admin to type reads as a disagreement.
    checks = (
        (parts.scheme in ("http", "https"), AddressFault.SCHEME),
        ("@" not in parts.netloc, AddressFault.CREDENTIALS),
        ("?" not in url and "#" not in url, AddressFault.QUERY),
        (
            bool(parts.hostname) and parsed.raw_host == (parts.hostname or "").encode(),
            AddressFault.UNPARSEABLE,
        ),
        (typed_port(_port(parsed)), AddressFault.PORT),
    )
    return next((fault for holds, fault in checks if not holds), None)


class Admitted:
    """A door's leave to reach a catalogue, and the catalogue door's source of a client.

    **`admit` is how a catalogue request reaches the door**: `async with
    fetch.admit(door) as client`, `admit(door).get_once(...)`, and
    `z3950.association`, which takes an `Admitted` and asks it for the address
    to connect to. For Z39.50 that is structural: there is no address without
    one. For HTTP it is not: `pinned_client` is public for `covers.py`, `get`
    takes any client, and what keeps a module from building its own is the
    rule in `tests/test_fetch.py` over httpx constructions, a text guard.
    What a caller chooses is the door it names: a target names its own,
    `targets.Target.door`, and a target sent through `Door.SHIPPED` instead is
    seen by no check here. `tests/test_fetch.py` counts the sites naming
    `Door.SHIPPED` per module, so a new one fails until somebody has read it.

    One client per `async with`, closed on the way out; entering a second while
    one is open is refused, since it would replace the first.
    """

    __slots__ = ("_open", "_resolver", "door")

    def __init__(self, door: Door, resolver: Resolver | None) -> None:
        self.door = door
        self._resolver = resolver
        self._open: httpx.AsyncClient | None = None

    def _resolving(self) -> Resolver:
        # Read at call time rather than bound as a default, so a resolver a
        # test puts in place of `system_resolver` reaches every typed request.
        return self._resolver or system_resolver

    def _new_client(self) -> httpx.AsyncClient:
        match self.door:
            case Door.SHIPPED:
                return _client()
            case Door.TYPED:
                transport = PinnedTransport(
                    TYPED_ADDRESSES, resolver=self._resolving(), follows=False, ports=typed_port
                )
                return _client(transport=transport, trust_env=False)
            case _:
                assert_never(self.door)

    async def __aenter__(self) -> httpx.AsyncClient:
        if self._open is not None:
            raise RuntimeError("this admission's client is already open")
        self._open = self._new_client()
        return await self._open.__aenter__()

    async def __aexit__(self, *exc_info: Any) -> None:
        client, self._open = self._open, None
        if client is not None:
            await client.__aexit__(*exc_info)

    async def get_once(
        self,
        url: str,
        *,
        params: Mapping[str, str] | None = None,
        limit: int | None = None,
        deadline: float | None = None,
        credential: Credential | None = None,
    ) -> Fetched:
        """One bounded GET through this door, with a client of its own. See `get`."""
        async with self._new_client() as client:
            return await get(
                client, url, params=params, limit=limit, deadline=deadline, credential=credential
            )

    async def literal(self, host: str, port: int) -> str:
        """The address a transport with no httpx client connects to for `host`.

        Shipped: `host` itself, resolved by whoever connects, since a shipped host
        is in the build. Typed: resolved here once, every answer classified under
        `TYPED_ADDRESSES`, and the first one returned, so what is connected to is
        what was classified (`z3950.pinned`). Raises `AddressRefused` for a port
        `typed_port` refuses or any answer that is not public, and
        `httpx.ConnectError` for a name nobody answers for.
        """
        if self.door is Door.SHIPPED:
            return host
        _refuse_a_port(host, port, typed_port)
        return (await _admitted(TYPED_ADDRESSES, self._resolving(), host, port))[0]


def admit(door: Door, *, resolver: Resolver | None = None) -> Admitted:
    """The handle every SRU and Z39.50 request through `door` is made with.

    `resolver` is for a test; left out, a typed request asks `system_resolver`.
    """
    return Admitted(door, resolver)


def _refuse_a_port(name: str, port: int, ports: Callable[[int], bool]) -> None:
    if not ports(port):
        logger.warning(
            "Refused %s: port %d is not one this door opens",
            name[:200],
            port,
            extra=logs.event("outbound_request.refused", reason="port", host=name[:200], port=port),
        )
        raise AddressRefused(f"{name[:200]} on port {port} is not a port this server will connect to")


class PinnedTransport(httpx.AsyncBaseTransport):
    """Resolve the name, refuse the address, connect to that same address.

    **This is resolve-then-pin, and the pin is the half that is not a check.**
    Classifying the address a name resolves to is worth nothing on its own: the
    connection does its own lookup, the second answer may differ from the first,
    and that gap is DNS rebinding. So the name is resolved here, once **per
    request** and not once per caller, every address it answered with is
    classified, and the request handed to httpcore carries the **literal
    address** that passed, with the `Host` header and the TLS server name still
    carrying the name. httpcore resolves a literal to itself, so there is no
    second lookup left to move. A two hundred page walk therefore resolves two
    hundred times and classifies each answer, which is the property that makes a
    rebinding attempt land on a refusal rather than on a stale pin.

    **The caller's own request object is never rewritten**, and that is not
    tidiness. `httpx.AsyncClient` sets `response.request` to the object it was
    given, and `_same_host_hop` compares a `Location` against
    `response.request.url`: rewriting in place would make that comparison read
    the pinned literal, so a catalogue redirecting to its own name would be
    refused as a redirect off host and a relative `Location` would be walked as
    an address with no name attached. A second `httpx.Request` carrying the same
    stream and headers is what keeps both halves honest.

    **One inner transport per TLS server name**, and this is the subtle one.
    httpcore keys its connection pool on the request's origin, which is the
    pinned literal here, so two different names pinned to one address and port
    would share a pooled connection: the second name's request would travel on a
    TLS connection authenticated for the first name's certificate, since a
    reused connection does no handshake. Keying the pool by name removes that by
    construction rather than by nobody having done it yet.

    **What this does not stop**, none of which is narrowed by having it:

    * **Most of what an address policy is usually bought for, under
      `HOUSEHOLD_ADDRESSES`.** That policy admits loopback and RFC 1918 because
      a household server is there, so a name an admin types still reaches this
      pod's own loopback, every ClusterIP in the cluster and the router's
      administration page. **One range changed.** Read this as a link local
      refusal that a name cannot walk past, and not as request forgery having
      been closed at that door: what limits the rest is that configuration is
      admin only.
    * **A host at an admitted address that is itself the attack.** A name that
      resolves to a public address and proxies inward reaches whatever it likes,
      and no address policy anywhere can see that. This refuses addresses, not
      hosts.
    * **A name answering with both admitted and refused addresses.** The
      admitted ones are tried in turn, one per connect failure, and the refused
      ones are never used at all, so such a name is pinned rather than refused.
      The alternative, refusing the whole answer, refuses a household server
      whose name also carries a link local address, which mDNS routinely gives
      one.
    * **Anything about the response but its status.** The bytes are `get`'s
      problem: the cap, the deadline and the hop guard are unchanged and still
      do all of that. With `follows=False`, which is `Door.TYPED`, a redirect is
      refused here with `RedirectRefused`, so the hop never reaches `_walk_hops`.
    * **`z3950.py`, which is not HTTP at all** and so is not wired to this. A
      typed Z39.50 target is pinned through `Admitted.literal` instead, which
      shares `_admitted` with this. `covers.py` **is** wired to this, through
      `_client`, and keeps its own read loop and its own host allowlist for the
      reason the module docstring gives.
    * **A proxy.** An egress proxy would take the connection out of this
      transport's hands entirely, which is why `pinned_client` refuses to read
      one from the environment. A deployment that needs one needs this decision
      re-taken rather than the variable set.
    """

    def __init__(
        self,
        policy: AddressPolicy,
        *,
        resolver: Resolver = system_resolver,
        inner: Callable[[], httpx.AsyncBaseTransport] = httpx.AsyncHTTPTransport,
        follows: bool = True,
        ports: Callable[[int], bool] | None = None,
    ) -> None:
        self._policy = policy
        self._resolve = resolver
        self._inner_factory = inner
        self._inner: dict[str, httpx.AsyncBaseTransport] = {}
        #: False on `Door.TYPED`: a redirect is refused rather than handed back.
        self._follows = follows
        #: The ports this door opens, or None for every port.
        self._ports = ports

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        # The punycode form, not `url.host`, which is the unicode one: it is
        # what goes on the wire as `Host`, what a certificate is checked
        # against, and what the resolver is asked about.
        name = request.url.raw_host.decode("ascii")
        port = _port(request.url)
        if self._ports is not None:
            _refuse_a_port(name, port, self._ports)
        # Refused before a pool is opened for the name, rather than after.
        addresses = await _admitted(self._policy, self._resolve, name, port)
        response = await self._sent(request, name, addresses)
        if not self._follows and httpx.codes.is_redirect(response.status_code):
            await response.aclose()
            logger.warning(
                "Refused a redirect from %s on a door that follows none",
                name[:200],
                extra=logs.event("outbound_request.refused", reason="redirect", host=name[:200]),
            )
            shown = _shown(str(request.url))
            raise RedirectRefused(f"{shown} answered with a redirect, which is not followed")
        return response

    async def _sent(self, request: httpx.Request, name: str, addresses: tuple[str, ...]) -> httpx.Response:
        """The request, made to each admitted address in turn until one connects."""
        transport = self._transport_for(name)

        # **Only a connect failure moves on**, and that is pinned by
        # `test_only_a_connect_failure_moves_on_to_the_next_address` rather than
        # stated here: widening this to `httpx.HTTPError` was caught by nothing
        # until that test existed, and what it admits is a request replayed
        # against a second address after bytes, and this door's `Authorization`
        # header, have already gone out.
        #
        # **A second address is only for a request with no body.** A stream is
        # read once, so replaying one would send an empty body to the second
        # address and look like a request the caller made. Every caller of this
        # door makes a GET; this is here so the first one that does not is not
        # silently given that.
        if request.method not in ("GET", "HEAD"):
            addresses = addresses[:1]

        # **Every admitted address in turn, and this is a reachability rule
        # rather than a security one.** Pinning removes the happy eyeballs walk
        # anyio does over `getaddrinfo`'s whole answer, so a dual stack
        # household name whose first address is an unroutable ULA would fail
        # here where it worked before, reported as a server that did not answer.
        # Only a **connect** failure moves on: nothing has been sent at that
        # point, so the next address is a first attempt rather than a replay.
        #
        # The last address is outside the loop rather than inside it, so its
        # failure is raised as it stands and there is no arm for a case
        # `_admitted` has already refused: it raises rather than answering with
        # nothing, so this is never empty.
        for address in addresses[:-1]:
            try:
                return await transport.handle_async_request(self._pinned(request, name, address))
            except httpx.ConnectError, httpx.ConnectTimeout:
                logger.info(
                    "%s did not answer at %s, trying the next",
                    name,
                    address,
                    extra=logs.event("outbound_request.address_skipped", host=name, ip=address),
                )
        return await transport.handle_async_request(self._pinned(request, name, addresses[-1]))

    def _pinned(self, request: httpx.Request, name: str, address: str) -> httpx.Request:
        """The same request, addressed to a literal, still speaking as the name.

        A second request rather than a rewrite of the caller's, because
        `httpx.AsyncClient` sets `response.request` to the object it was given
        and `_same_host_hop` compares a `Location` against that URL.
        """
        return httpx.Request(
            request.method,
            request.url.copy_with(host=address),
            headers=request.headers,
            # `stream=` rather than `content=`, because it is the arm of
            # `httpx.Request.__init__` that populates no headers of its own: the
            # `Host` this carries is the one built from the name, and rebuilding
            # it from the pinned URL is exactly what must not happen.
            stream=request.stream,
            extensions={**request.extensions, "sni_hostname": name},
        )

    def _transport_for(self, name: str) -> httpx.AsyncBaseTransport:
        """The pool for one server name. See the class docstring for why per name."""
        transport = self._inner.get(name)
        if transport is None:
            transport = self._inner[name] = self._inner_factory()
        return transport

    async def aclose(self) -> None:
        for transport in self._inner.values():
            await transport.aclose()
        self._inner.clear()


async def _admitted(policy: AddressPolicy, resolver: Resolver, name: str, port: int) -> tuple[str, ...]:
    """The addresses this request may be made to, in order. Refuses if none,
    and under a policy with `every_answer`, if any answer is refused.

    **Resolved here and nowhere else**, for `PinnedTransport` and for
    `Admitted.literal`. What this returns goes into the URL as a literal, and
    httpcore resolves a literal to itself, so the answer
    classified is the answer connected to.
    """
    try:
        ipaddress.ip_address(name)
    except ValueError:
        candidates = await _lookup(resolver, name, port)
    else:
        # A literal reaches no resolver, in this transport or in httpcore,
        # so it is classified as it stands. Without this arm every literal
        # address would go to `getaddrinfo`, which answers it back, at the
        # cost of a syscall and of a code path that is not the one read.
        candidates = (name,)

    admitted = tuple(address for address in candidates if policy.permits(address))
    if not admitted or (policy.every_answer and len(admitted) < len(candidates)):
        logger.warning(
            "Refused %s under the %s address policy: %s",
            name,
            policy.name,
            ", ".join(candidates) or "no address",
            extra=logs.event(
                "outbound_request.refused",
                reason="address",
                host=name,
                policy=policy.name,
                ips=list(candidates),
            ),
        )
        raise AddressRefused(f"{name[:200]} answers at an address this server will not connect to")
    return admitted


async def _lookup(resolver: Resolver, name: str, port: int) -> tuple[str, ...]:
    """The resolver's answer, with a lookup failure kept inside `httpx`.

    **`OSError` is caught because `socket.gaierror` is not an
    `httpx.HTTPError`.** Resolution used to happen inside
    `httpx.AsyncHTTPTransport`, under `map_httpcore_exceptions`, which
    turned a name that does not resolve into a `ConnectError`; doing it here
    moved it outside every handler in this tree, so a typo in a settings
    field became a 500 rather than "that server did not answer". Same shape
    as the `UnicodeError` `_walk_hops` records, and found the same way.

    Raised as the error httpx itself would have raised, so a lookup failure
    stays distinguishable from a refusal: `AddressRefused` means an admin's
    address is one this door will not open, and this means nobody answered
    for the name.
    """
    try:
        return tuple(await resolver(name, port))
    except OSError as unresolvable:
        raise httpx.ConnectError(f"{name[:200]} could not be resolved") from unresolvable
    except UnicodeError as unencodable:
        # A name with an empty label or one over 63 characters passes every
        # text rule and fails only here, as IDNA encoding inside `getaddrinfo`:
        # a `ValueError`, which no caller catches, so the add form answered 500.
        raise httpx.ConnectError(f"{name[:200]} is not a name that can be looked up") from unencodable


def pinned_client(policy: AddressPolicy, *, resolver: Resolver = system_resolver) -> httpx.AsyncClient:
    """A catalogue client that resolves, refuses by address class, and pins.

    Every bound the shipped door's client carries, plus `PinnedTransport`. Use it for a
    door whose host is configuration rather than a module constant.

    **`trust_env=False`, and it is the difference between a pin and a
    suggestion.** With it on, httpx reads `HTTP_PROXY`, `HTTPS_PROXY` and
    `ALL_PROXY` from the environment and mounts a proxy transport **in front of
    the one passed here**, so every request would leave through the proxy with
    the name unresolved and none of this would run. It also stops a `.netrc`
    putting credentials on a request this door makes.

    **The belt is httpx's own `allow_env_proxies = trust_env and transport is
    None`**, which already refuses an environment proxy for any client given a
    transport. This flag is the brace, and it is the half that survives somebody
    dropping the explicit `transport=` in a refactor. Both are here because
    either alone is one edit from nothing.

    **So no test can see this flag move, and that is measured rather than
    assumed.** Flipping it to `True` was caught by nothing, including the test
    named for it, because that test asserts the property (the request still
    leaves through this transport with a proxy set in the environment) and the
    belt alone satisfies it. The flag sits at the "stated" rung deliberately: a
    test that could tell it apart would have to assert the argument rather than
    the behaviour, which is a guard on an implementation detail of httpx.

    **This says nothing about the app's other outbound doors.**
    The shipped door's client trusts the environment, so the seeded catalogues
    still honour a proxy variable, which is the right answer for a host that is
    a module constant.
    """
    return _client(transport=PinnedTransport(policy, resolver=resolver), trust_env=False)


def _client(
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    trust_env: bool = True,
) -> httpx.AsyncClient:
    """The settings both clients share, in one place so they cannot drift."""
    return httpx.AsyncClient(
        timeout=TIMEOUT_SECONDS,
        follow_redirects=False,
        headers=_IDENTITY | _AGENT,
        transport=transport,
        trust_env=trust_env,
    )


def _port(url: httpx.URL) -> int:
    """The port a URL reaches, filled in from the scheme where it is implicit.

    `httpx.URL.port` is None for a default port, so comparing it raw would
    read `https://host` and `https://host:443` as two different places and
    refuse a redirect between them.
    """
    return url.port or (443 if url.scheme == "https" else 80)


def _shown(url: str) -> str:
    """A URL as an error message may name it: no login, no query, no fragment, 200 characters.

    **The query and the login are where a credential rides**, the Google Books key or an
    OPDS feed's `?apikey=` among them, and a caller logs the message again. Split with
    `urlsplit`, which is string handling only and asks nothing of the host. A log record
    names the host alone, through `logs.host`: a path can carry what a member asked for.
    """
    parts = urlsplit(url)
    return parts._replace(netloc=parts.netloc.rpartition("@")[2], query="", fragment="").geturl()[:200]


def _same_host_hop(response: httpx.Response) -> str:
    """The URL of the next hop, if it is on the same host. Raises if it is not.

    Scheme, host and port all have to match. The scheme matters on its own
    because `https` to `http` on the same name is a downgrade to a channel
    somebody on the path can rewrite, which is the position `targets.SEEDED[CatalogueSource.LOC].base_url` is
    already in and the one this refuses to be moved into.
    """
    location = response.headers.get("location")
    if not location:
        raise RedirectedOffHost("A redirect carried no Location header")
    here = response.request.url
    there = httpx.URL(urljoin(str(here), location))
    if (
        (there.host or "").lower() != (here.host or "").lower()
        or there.scheme != here.scheme
        or _port(there) != _port(here)
    ):
        logger.warning(
            "Refused a catalogue redirect off %s to %s",
            here.host,
            there.host,
            extra=logs.event(
                "outbound_request.refused", reason="off_host", host=here.host, to_host=there.host
            ),
        )
        raise RedirectedOffHost(f"{here.host} tried to redirect to {_shown(str(there))}")
    return str(there)


async def _read_capped(response: httpx.Response, url: str, cap: int) -> Fetched:
    """The body of a final answer, refused past `cap` bytes or in an encoding nobody asked for.

    Read raw, so `cap` bounds the bytes on the wire, and refused the moment the
    running total passes it rather than after the whole body has arrived.
    """
    encoding = response.headers.get("content-encoding", "").strip().lower()
    if encoding not in ("", "identity"):
        raise UnrequestedEncoding(f"{_shown(url)} answered with {encoding!r}")

    total = 0
    chunks: list[bytes] = []
    async for chunk in response.aiter_raw():
        total += len(chunk)
        if total > cap:
            logger.warning(
                "Refused a catalogue answer over %d bytes from %s",
                cap,
                logs.host(url),
                extra=logs.event(
                    "outbound_request.refused", reason="too_large", host=logs.host(url), cap=cap
                ),
            )
            raise ResponseTooLarge(f"{_shown(url)} answered with more than {cap} bytes")
        chunks.append(chunk)
    return Fetched(response.status_code, b"".join(chunks), response.charset_encoding)


async def _walk_hops(
    client: httpx.AsyncClient,
    url: str,
    params: Mapping[str, str] | None,
    cap: int,
    credential: Credential | None,
) -> Fetched:
    """The redirect walk and the capped read. Time is `get`'s problem, not this.

    Split out so the budget is enforced in exactly one place, around this whole
    call, rather than recomputed at each step. Recomputing was the bug: see
    `get`.

    **The credential is asked for a header per hop, never carried on the
    client.** `_same_host_hop` already refuses a hop that leaves the host, so on
    this module's own rules the question never arises; it is asked anyway
    because the two guards defend different losses. A redirect that leaks a page
    is an information leak, and that is this module's to refuse. A redirect that
    carries an `Authorization` header off host is account theft, and
    `Credential.header_for` refuses it whatever happens here: set on the client
    the header would be attached by httpx to whatever the client is next used
    for, which is precisely the arrangement neither guard could see.
    """
    target = url
    query = params

    for _ in range(MAX_REDIRECTS + 1):
        headers = credential.header_for(target) if credential is not None else {}
        try:
            async with client.stream("GET", target, params=query, headers=headers) as response:
                if response.is_redirect:
                    target = _same_host_hop(response)
                    # The Location carries the whole URL, so re-appending the
                    # original query string would duplicate every parameter.
                    query = None
                    continue
                return await _read_capped(response, url, cap)
        except UnicodeError as error:
            # **A malformed `Location` host raises here, not in `_same_host_hop`,
            # and the hop guard never runs.** httpx builds the redirect request
            # inside `send()` even with `follow_redirects=False`, to populate
            # `response.next_request`: `_send_handling_redirects` ->
            # `_build_redirect_request` -> `_redirect_url` -> `URL.host` ->
            # `idna.decode`. `idna.IDNAError` is a `UnicodeError`, so a plain
            # ASCII `location: http://xn--a.gov/x` came out as a `ValueError`
            # from `client.stream`.
            #
            # That is not cosmetic. Eight of the thirteen `try` blocks wrapping
            # a call into this module catch `(httpx.HTTPError,
            # ElementTree.ParseError)` and would have let it through: one
            # hostile source 500s the whole `GET /api/books/search` instead of
            # being dropped, and `targets.SEEDED[CatalogueSource.LOC].base_url` is
            # plaintext HTTP, so forging it
            # needs no TLS.
            #
            # **The unit is the `try` block, not the call**, because the handler
            # is what decides whether this escapes. Thirteen blocks, all in
            # `metadata.py`, wrap fourteen of the sixteen call expressions
            # across `metadata.py` and `google_books.py`; the other two are
            # covered by a `gather` and by a caller. Counted by walking both
            # trees, 2026-08-27.
            #
            # Neither uncovered call is exposed. `_open_library_author_names`
            # runs its `fetch.get` inside `asyncio.gather(...,
            # return_exceptions=True)` and drops a `BaseException` result, so
            # one author record failing costs that author's name.
            # `google_books.py`'s single call is caught a frame up, by
            # `metadata._google_books`'s handler around `lookup_by_isbn`.
            #
            # The pair this replaced said "six of the ten": a pre-change
            # denominator under a post-change numerator, with no unit stated
            # either way.
            #
            # Wrapping `httpx.URL(...)` in `_same_host_hop` does **not** fix
            # this: `URL()` constructs fine and `.host` is what raises, by which
            # point `stream` has already raised. Measured both ways.
            logger.warning(
                "Refused a catalogue redirect from %s naming an unusable host",
                logs.host(url),
                extra=logs.event("outbound_request.refused", reason="unusable_host", host=logs.host(url)),
            )
            raise RedirectedOffHost(f"{_shown(target)} sent a Location naming an unusable host") from error

    raise TooManyRedirects(f"{_shown(url)} redirected more than {MAX_REDIRECTS} times")


async def get(
    client: httpx.AsyncClient,
    url: str,
    *,
    params: Mapping[str, str] | None = None,
    limit: int | None = None,
    deadline: float | None = None,
    credential: Credential | None = None,
) -> Fetched:
    """GET a catalogue, bounded four ways.

    At most `limit` bytes, at most `MAX_REDIRECTS` hops, none of them leaving
    the host, and all of it inside `deadline`.

    **`credential` is offered to every hop and attached by none of them but its
    own.** It is a login at a catalogue this deployment holds on an
    institution's behalf, and the rule that it never leaves the origin it was
    set for is the secret's rather than this module's: see
    `credentials.Credential.header_for`, and `_walk_hops` for why both guards
    exist.

    **`aiter_raw`, not `aiter_bytes`.** The second decodes the content encoding
    first, so the allocation this cap exists to prevent happens before the cap
    is consulted. See `_IDENTITY` for the measurement.

    **`asyncio.timeout` around the whole walk, and that is the only shape that
    holds.** The first version passed `min(TIMEOUT_SECONDS, time left)` to each
    read and tested the clock after each chunk. Both are too late: the timeout
    is fixed before the stream opens, and the test runs only once a chunk has
    already arrived, so the read in flight may run a full budget past the
    deadline. Measured on httpx 0.28.1 with chunks arriving at 0.98x of budget,
    a 1.0 second budget returned after **1.982s**; with this wrapper, 1.018s.
    The same applies per hop, which is why the wrapper is outside the loop
    rather than inside it. `notifications.post_digest` uses the same shape.

    `limit` and `deadline` default to None and resolve here rather than in the
    signature, so `MAX_RESPONSE_BYTES` stays the single value: bound as a
    default argument it would be read once at import and a test could not reach
    it.

    Takes the client rather than making one, for the call sites that make
    several requests to the same host and want the connection back. Use
    `get_once` for the ones that make one.
    """
    cap = MAX_RESPONSE_BYTES if limit is None else limit
    ends = in_(TIMEOUT_SECONDS) if deadline is None else deadline
    remaining = left(ends)
    if remaining <= 0:
        raise DeadlineExceeded(f"{_shown(url)} ran out of time before answering")

    try:
        async with asyncio.timeout(remaining):
            return await _walk_hops(client, url, params, cap, credential)
    except TimeoutError:
        # `from None`: the cancellation is machinery, and every caller catches
        # `httpx.HTTPError` rather than reading a chain.
        raise DeadlineExceeded(f"{_shown(url)} was still sending at the deadline") from None


async def get_once(
    url: str,
    *,
    params: Mapping[str, str] | None = None,
    limit: int | None = None,
    deadline: float | None = None,
    credential: Credential | None = None,
    door: Door,
) -> Fetched:
    """`admit(door).get_once(...)`: one bounded GET, with a client of its own.

    **A catalogue target passes its own `targets.Target.door`**, so a typed one
    goes out pinned and following no redirect. **`door` has no default**, so
    a caller whose host is a module constant names `Door.SHIPPED`, and a new call
    for a target that forgets its own door is a type error rather than a typed
    host riding the shipped client.
    """
    return await admit(door).get_once(
        url, params=params, limit=limit, deadline=deadline, credential=credential
    )


async def send(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    params: Mapping[str, str] | None = None,
    body: Any = None,
    credential: Credential | None = None,
    limit: int | None = None,
    deadline: float | None = None,
    media_type: str | None = None,
) -> Fetched:
    """One request of any method, `body` sent as JSON, bounded as `get` bounds a GET.

    For a door that writes as well as reads, `lcp.py`'s and `openathens.py`'s.
    **A redirect is answered as it came, never followed**: following would
    repeat a write, and the request carries a login. Its status is the
    caller's to refuse. `credential` is asked for the one hop there is, as
    `_walk_hops` asks it. `media_type` replaces `application/json` as the
    body's `Content-Type`, for a server that names its own JSON type.
    """
    cap = MAX_RESPONSE_BYTES if limit is None else limit
    remaining = left(in_(TIMEOUT_SECONDS) if deadline is None else deadline)
    if remaining <= 0:
        raise DeadlineExceeded(f"{_shown(url)} ran out of time before answering")
    headers = credential.header_for(url) if credential is not None else {}
    if media_type is not None:
        # httpx sets `application/json` for `json=` only where no Content-Type is given.
        headers = headers | {"Content-Type": media_type}
    try:
        async with (
            asyncio.timeout(remaining),
            client.stream(method, url, params=params, json=body, headers=headers) as response,
        ):
            return await _read_capped(response, _shown(url), cap)
    except TimeoutError:
        raise DeadlineExceeded(f"{_shown(url)} was still sending at the deadline") from None
    except UnicodeError as error:
        # A malformed `Location` raises inside `stream` even unfollowed: see `_walk_hops`.
        raise RedirectedOffHost(f"{_shown(url)} sent a Location naming an unusable host") from error


# ── A published file, to disk ────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class Downloaded:
    """What `download` wrote: its length, and the `Last-Modified` it was sent with."""

    length: int
    last_modified: str | None


def _https_hop(response: httpx.Response) -> str:
    """The URL of the next hop of a download, if it stays on https. Raises if it does not.

    **Any host, unlike `_same_host_hop`**, because the one release this was
    written for leaves its host: measured 2026-11-20, `id.loc.gov` answers its
    LCSH release with a 303 to `lds-downloads.s3.amazonaws.com`. A download's
    first URL is shipped configuration rather than anybody's input, so a hop is
    chosen by the publisher, and what it may not do is move the bytes onto a
    channel somebody on the path can rewrite: nothing else checks them but the
    gzip CRC, which whoever writes the stream also writes.

    **Nor is a hop held to a public address**: `download` uses `_client`, not
    `pinned_client`, so a compromised publisher could aim one at an https
    service inside the cluster. Accepted because the first URL is shipped
    configuration; what comes back must still survive gzip and conversion,
    and only `_shown` of the URL reaches an error.
    """
    location = response.headers.get("location")
    if not location:
        raise RedirectedOffHost("A redirect carried no Location header")
    there = httpx.URL(urljoin(str(response.request.url), location))
    if there.scheme != "https":
        raise RedirectedOffHost(f"{response.request.url.host} tried to redirect to {_shown(str(there))}")
    return str(there)


def _declared_length(response: httpx.Response) -> int | None:
    raw = response.headers.get("content-length", "")
    return int(raw) if raw.isascii() and raw.isdigit() else None


async def _write_capped(
    response: httpx.Response, out: BinaryIO, cap: int, progress: Callable[[int, int | None], None]
) -> int:
    """`_read_capped` to a file: raw bytes, refused the moment they pass `cap`.

    Each chunk is written on a worker thread, so a disk slow to take one
    stalls this download and not the event loop it shares.
    """
    encoding = response.headers.get("content-encoding", "").strip().lower()
    if encoding not in ("", "identity"):
        raise UnrequestedEncoding(f"{_shown(str(response.request.url))} answered with {encoding!r}")
    declared = _declared_length(response)
    total = 0
    async for chunk in response.aiter_raw():
        total += len(chunk)
        if total > cap:
            raise ResponseTooLarge(f"{_shown(str(response.request.url))} answered with more than {cap} bytes")
        await asyncio.to_thread(out.write, chunk)
        progress(total, declared)
    return total


async def _opened(path: Path) -> BinaryIO:
    """`path` opened for writing on a worker thread.

    A cancel cannot stop that thread, which opens the file whatever the cancel
    says, so the open is shielded and a cancelled caller leaves it a callback
    that closes the file it opened. Without one, the handle stays open until
    collection and is reported then as a `ResourceWarning`.
    """
    opening = asyncio.ensure_future(asyncio.to_thread(path.open, "wb"))
    try:
        return await asyncio.shield(opening)
    except asyncio.CancelledError:
        opening.add_done_callback(_close_opened)
        raise


def _close_opened[F: BinaryIO](opening: asyncio.Future[F]) -> None:
    """Close what `_opened` opened after its caller was cancelled, if it opened anything."""
    if not opening.cancelled() and opening.exception() is None:
        opening.result().close()


async def _download_hops(
    client: httpx.AsyncClient, url: str, path: Path, cap: int, progress: Callable[[int, int | None], None]
) -> Downloaded:
    """`_walk_hops` for a download: the hop rule is `_https_hop`, and only a 200 is written.

    `path` is opened at the 200 and not before, so a download refused before
    a 200 creates no file. It also keeps the thread that opens it from being
    in flight while only the deadline is: a test loop that moves its clock
    when idle would otherwise jump to the deadline past the open.
    """
    target = url
    for _ in range(MAX_REDIRECTS + 1):
        try:
            async with client.stream("GET", target) as response:
                if response.is_redirect:
                    target = _https_hop(response)
                    continue
                if response.status_code != httpx.codes.OK:
                    raise FetchRefused(f"{_shown(target)} answered {response.status_code}")
                out = await _opened(path)
                try:
                    length = await _write_capped(response, out, cap, progress)
                finally:
                    await asyncio.to_thread(out.close)
                return Downloaded(length, response.headers.get("last-modified"))
        except UnicodeError as error:
            # A `Location` naming an unusable host raises inside `stream`, for
            # the reason at the same arm in `_walk_hops`.
            raise RedirectedOffHost(f"{_shown(target)} sent a Location naming an unusable host") from error
    raise TooManyRedirects(f"{_shown(url)} redirected more than {MAX_REDIRECTS} times")


async def download(
    url: str,
    path: Path,
    *,
    limit: int,
    seconds: float,
    progress: Callable[[int, int | None], None] = lambda _done, _total: None,
) -> Downloaded:
    """GET a published file over https into `path`, bounded the way `get` is.

    At most `limit` bytes counted raw, at most `MAX_REDIRECTS` hops, every one
    of them https (`_https_hop`), and all of it inside `seconds`. `progress` is
    told the bytes so far and the length the answer declared, or None.

    **To a file and not into memory**, which is the whole difference from `get`:
    a subject vocabulary's release is tens of megabytes compressed, past
    `MAX_RESPONSE_BYTES` by an order of magnitude and past what a pod limited to
    512Mi should hold as one `bytes`. **The deadline is the whole download's**,
    by the `asyncio.timeout` `get` measured, so a source that trickles a byte
    just inside each read's timeout is still stopped. What `path` holds after a
    refusal is the caller's to remove.
    """
    try:
        async with asyncio.timeout(seconds), _client() as client:
            return await _download_hops(client, url, path, limit, progress)
    except TimeoutError:
        raise DeadlineExceeded(f"{_shown(url)} was still sending after {seconds} seconds") from None
