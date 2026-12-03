"""#1134: every amended act's short title, from its pinned Lovtidend enacting member only.

Owner decision 2026-12-03: an act-named list item binds through the short title the act's own
enacting member declares (``Lov om straff (straffeloven).``), read the same way for every act
the amending law changes, whichever act is replayed. Never from gjeldende-lover or any
consolidation, a Lovdata note, or the amending law's "Endringer i følgende lover" list.

A title is recorded only when it is certain; otherwise the act stays untitled with the reason
(fail closed): no pinned Lovtidend enacting member (every act before 2001), several, one that
could not be read, one whose title declares no short title, or any pinned amender changing the
act's title. A retitling is never dated against the decision: any one leaves the act untitled.
"""

import re
from collections.abc import Iterable

from lovspor.legaltime.document import Document, Frozen
from lovspor.legaltime.errors import LegalTimeError
from lovspor.legaltime.instructions import interpret
from lovspor.legaltime.scopes import short_title

_LOVTIDEND = re.compile(r"lti/\d{4}/nl-\d{8}-\d{3,4}\.xml")
_ACT = re.compile(r"lov/(\d{4})-(\d{2})-(\d{2})-(\d+)")
_RETITLE = re.compile(
    r"\b(?:lovens|lovas|lova\s+sin|loven\s+sin)\s+(?:kort)?tittel\b|\bkorttittel(?:en)?\b"
    r"|\b(?:endres|endrast|endrer|endrar)\s+tittelen\b|\btittelen\s+(?:endres|endrast|skal\s+lyde)\b",
    re.I,
)
NO_MEMBER = "no pinned Lovtidend enacting member"
SEVERAL = "several pinned Lovtidend members claim the act"
UNREADABLE = "an unreadable pinned member may be the act's enacting member"
NO_SHORT_TITLE = "the enacting title declares no short title"
RETITLED = "a pinned amender changes the act's title: "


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
    """Whether any sentence of the member reads as changing an act's title (index flag)."""
    return any(_RETITLE.search(node.text) for part in document.parts for node in part.nodes)


def retitled_acts(document: Document) -> set[str]:
    """The acts the member retitles; every act it changes when a retitling is not attributed."""
    try:
        operations = interpret(document).operations
    except LegalTimeError:
        return set(document.header.changes_to_documents)
    named = [op.act for op in operations if _RETITLE.search(op.instruction)]
    sentences = sum(1 for p in document.parts for n in p.nodes if _RETITLE.search(n.text))
    if None in named or sentences > len(named):
        return {*(act for act in named if act), *document.header.changes_to_documents}
    return {act for act in named if act}


def title_of(
    act: str, claims: list[Claim], unreadable: Iterable[str], retitled: list[str]
) -> ShortTitle:
    """The act's short title from its one Lovtidend enacting member, or why it has none."""
    if own_member(act) in set(unreadable):
        return ShortTitle(act=act, refusal=UNREADABLE)
    if not claims:
        return ShortTitle(act=act, refusal=NO_MEMBER)
    if len(claims) > 1:
        return ShortTitle(act=act, refusal=SEVERAL)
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
