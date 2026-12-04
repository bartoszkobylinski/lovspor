"""#1134: every amended act's short title, from its pinned Lovtidend enacting member only.

Owner decision 2026-12-03: an act-named list item binds through the short title the act's own
enacting member declares (``Lov om straff (straffeloven).``), read the same way for every act
the amending law changes, whichever act is replayed. Never from gjeldende-lover or any
consolidation, a Lovdata note, or the amending law's "Endringer i følgende lover" list.

A title is recorded only when it is certain; otherwise the act stays untitled with the reason
(fail closed): no pinned Lovtidend enacting member (every act before 2001), several, one at a
path that is not the act's own, one that could not be read, one whose title declares no short
title, or any pinned amender that may change the act's title. A retitling is never dated
against the decision: any one leaves the act untitled.

Retitlings are found broadly (review of PR #1137): any sentence touching a title (``tit+e?l``:
"Tittelen til lova", "Lovtittelen", "korte tittel", section titles too), any heading
(``overskrift``: "Lovens overskrift", "Overskrifta til lova") or a law's name ("Lovens navn skal
endres til") untitles the acts its part amends, and every act the law changes when the
part's operations name no act or one attributed to none. Section-title noise costs coverage only.
"""

import hashlib
import re
from collections.abc import Iterable

from lovspor.legaltime.document import Document, Frozen, Part
from lovspor.legaltime.instructions import interpret
from lovspor.legaltime.scopes import short_title

_LOVTIDEND = re.compile(r"lti/\d{4}/nl-\d{8}-\d{3,4}\.xml")
_ACT = re.compile(r"lov/(\d{4})-(\d{2})-(\d{2})-(\d+)")
RETITLE = re.compile(
    r"tit+e?l|overskrift|\b(?:lovens|lovas|loven\s+sin|lova\s+sin|lova\s+sitt)\s+n(?:av|am)n"
    r"|\bn(?:av|am)net\s+(?:på|til)\s+lov",
    re.I,
)
# The index caches each member's flag: its version carries this digest (archive.INDEX_VERSION).
RETITLE_DIGEST = hashlib.sha256(f"{RETITLE.pattern}\x1f{RETITLE.flags}".encode()).hexdigest()
NO_MEMBER = "no pinned Lovtidend enacting member"
SEVERAL = "several pinned Lovtidend members claim the act"
UNREADABLE = "an unreadable pinned member may be the act's enacting member"
NO_SHORT_TITLE = "the enacting title declares no short title"
RETITLED = "a pinned amender changes the act's title: "
MISPLACED = "the enacting member's path is not the act's own"


class IdentityProvenance(Frozen):
    """A title bound from a reviewed pre-2001 identity record (``historical_identity``), kept
    apart from the pinned Lovtidend member fields: never legal-time evidence."""

    record: str
    record_sha256: str
    reviewer: str


class ShortTitle(Frozen):
    """One amended act's short title and the pinned bytes it was read from; ``name`` None is
    an untitled act, with the ``refusal`` saying why."""

    act: str
    name: str | None = None
    member: str | None = None
    member_sha256: str | None = None
    archive: str | None = None
    archive_sha256: str | None = None
    refusal: str | None = None
    identity: IdentityProvenance | None = None  # set only by a reviewed identity record


class Claim(Frozen):
    """A pinned Lovtidend member whose header names the act: where a title can come from."""

    member: str
    member_sha256: str
    archive: str
    archive_sha256: str
    title: str


def is_lovtidend_law(member: str) -> bool:
    """A Lovtidend avd. I law member path; gjeldende-lover's ``nl/…`` never matches."""
    return _LOVTIDEND.fullmatch(member) is not None


def own_member(act: str) -> str | None:
    """The Lovtidend member path an act's enacting text is published under."""
    match = _ACT.fullmatch(act)
    if match is None:
        return None
    year, month, day, number = match.groups()
    return f"lti/{year}/nl-{year}{month}{day}-{int(number):03d}.xml"


def mentions_retitling(document: Document) -> bool:
    """Whether any sentence of the member may change an act's title (the index flag)."""
    return any(_touches_title(part) for part in document.parts)


def _touches_title(part: Part) -> bool:
    return any(RETITLE.search(node.text) for node in part.nodes)


def retitled_acts(document: Document) -> set[str]:
    """Every act a title-touching sentence of the member may retitle: the acts its part's
    operations amend, or every act the law changes when the part names none or an unknown one."""
    acts: dict[str, set[str | None]] = {}
    for op in interpret(document).operations:
        acts.setdefault(op.part, set()).add(op.act)
    every = set(document.header.changes_to_documents)
    found: set[str] = set()
    for part in document.parts:
        if _touches_title(part):
            found |= _named(acts.get(part.label, set()), every)
    return found


def _named(acts: set[str | None], every: set[str]) -> set[str]:
    named = {act for act in acts if act is not None}
    return every | named if None in acts or not named else named


def _member_refusal(act: str, claims: list[Claim], unreadable: Iterable[str]) -> str | None:
    """Why no single pinned member at the act's own path can give its title; None when one can."""
    if own_member(act) in set(unreadable):
        return UNREADABLE
    if not claims:
        return NO_MEMBER
    if len(claims) > 1:
        return SEVERAL
    return MISPLACED if claims[0].member != own_member(act) else None


def title_of(
    act: str, claims: list[Claim], unreadable: Iterable[str], retitled: list[str]
) -> ShortTitle:
    """The act's short title from its one Lovtidend enacting member, or why it has none."""
    refusal = _member_refusal(act, claims, unreadable)
    if refusal is not None:
        return ShortTitle(act=act, refusal=refusal)
    claim = claims[0]
    found = ShortTitle(
        act=act, member=claim.member, member_sha256=claim.member_sha256,
        archive=claim.archive, archive_sha256=claim.archive_sha256,
    )  # fmt: skip
    name = short_title(claim.title)
    if name is None:
        return found.model_copy(update={"refusal": NO_SHORT_TITLE})
    if retitled:
        return found.model_copy(update={"refusal": RETITLED + ", ".join(sorted(retitled))})
    return found.model_copy(update={"name": name})
