"""#1134 R2: an act's short title as of a decision's date, from a pinned amending law's intro.

Owner ruling R2 (2026-12-05, recorded on #1134): an authoritative Lovtidend amending-law
introduction that expressly identifies the amended act by date, number and parenthesised short
title ("I lov 22. mai 1981 nr. 25 om rettergangsmåten i straffesaker (straffeprosessloven)
gjøres følgende endringer:") establishes that identity at its publication date. Identity only:
it dates no provision, gives no historical text and no pre-2001 baseline.

The static map (``titles``) stays decision-date-independent. This is a separate, date-scoped
model, used only for an act the static map leaves without a pinned enacting member. Per
(act, decision) it reads the latest qualifying intro published before the decision's day and
refuses (fail closed) when none is, when two intros published by then give different short
titles, or when any pinned law published from the evidence's day through the decision's day
retitles the act under rule A (``retitle.retitled_acts``, unattributed retitlings included) or
is unreadable. An intro counts only in a pinned Lovtidend law (never a regulation, gjeldende-lover
or a consolidation) whose header lists the act as changed and whose operations in the intro's
part the reader attributes to that act; never the "Endringer i følgende lover" list, a heading
or a note. Every input is the pinned archives, so every replay reads one decision alike.
"""

import hashlib
import re
from collections.abc import Iterable
from datetime import date, datetime

from lovspor.legaltime.document import Document, Frozen, Node
from lovspor.legaltime.instructions import interpret
from lovspor.legaltime.text import ACT_CITATION, MONTHS, act_refid, collapse

_MONTH = "|".join(sorted(MONTHS, key=len, reverse=True))
_INTRO = re.compile(
    rf"(?:\d{{1,3}}\.\s*)?I\s+lov\s+\d{{1,2}}\.\s*(?:{_MONTH})\s+\d{{4}}\s+nr\.\s*\d+\s+"
    r"(?:om|for)\s+(?P<long>[^():]+?)\s+\((?P<name>[A-Za-zÆØÅæøå-]+)\)\s+"
    r"(?:gjøres|gjerast|skal|blir|vert)\b[^():]*:"
)
_INTRO_KINDS = frozenset({"paragraph", "ledd"})
_DECISION = re.compile(r"forskrift/(\d{4})-(\d{2})-(\d{2})-\d+")
_MEMBER_DAY = re.compile(r"-(\d{4})(\d{2})(\d{2})-\d+\.xml$")
NO_DECISION_DATE = "the decision states no date"
NO_EVIDENCE = "no pinned amending-law intro names the act by date, number and short title"
CONFLICT = "pinned amending-law intros give the act different short titles: "
BLOCKED = "a pinned law from the evidence to the decision may change the act's title: "
RETITLES = "retitles the act"
UNREADABLE = "unreadable"


class IdentityClause(Frozen):
    """One qualifying intro: the short title it gives the act, where and when it was published.
    The sentence itself is carried as a digest only."""

    member: str
    member_sha256: str
    archive: str
    archive_sha256: str
    published: datetime
    name: str
    clause_sha256: str


class Blocker(Frozen):
    """A pinned law that retitles the act, or an unreadable member; ``day`` None is undated."""

    member: str
    day: date | None
    reason: str


class DatedTitle(Frozen):
    """Every identity clause and every possible retitling of one act without an enacting member."""

    act: str
    clauses: tuple[IdentityClause, ...] = ()
    blockers: tuple[Blocker, ...] = ()


class DatedReading(Frozen):
    """The act's short title as of one decision, or why there is none."""

    act: str
    decision: str
    name: str | None = None
    evidence: IdentityClause | None = None
    refusal: str | None = None


def intro_name(text: str, act: str) -> str | None:
    """The short title an amending-law intro gives ``act``; None unless it names it in full."""
    match = _INTRO.match(collapse(text))
    if match is None or ACT_CITATION.search(match.group("long")) is not None:
        return None
    return match.group("name").lower() if act_refid(match.group(0)) == act else None


def intro_names(document: Document, act: str) -> list[tuple[str, str]]:
    """(short title, clause digest) of every qualifying intro of ``act`` in an amending law."""
    if act not in document.header.changes_to_documents:
        return []
    named = [
        (part.label, name, hashlib.sha256(collapse(node.text).encode()).hexdigest())
        for part in document.parts
        for node in part.nodes
        if (name := _node_name(node, act)) is not None
    ]
    if not named:
        return []  # the reader runs only on a law that has a candidate intro
    parts = {op.part for op in interpret(document).operations if op.act == act}
    return [(name, digest) for label, name, digest in named if label in parts]


def _node_name(node: Node, act: str) -> str | None:
    return intro_name(node.text, act) if node.kind in _INTRO_KINDS else None


def member_day(member: str) -> date | None:
    """The day a Lovtidend member path carries (``nl-20200424-033.xml``); None when none."""
    match = _MEMBER_DAY.search(member)
    return _day(*match.groups()) if match else None


def _day(year: str, month: str, day: str) -> date | None:
    try:
        return date(int(year), int(month), int(day))
    except ValueError:
        return None


def decision_day(decision: Document) -> date | None:
    """The decision's date: the earlier of its refid's date and its publication day."""
    match = _DECISION.fullmatch(decision.header.refid)
    days = [_day(*match.groups()) if match else None]
    published = decision.header.published_at
    days.append(published.date() if published else None)
    known = [d for d in days if d is not None]
    return min(known) if known else None


def _published_by(clause: IdentityClause, day: date) -> bool:
    """Never evidence published after the decision: only a day before the decision's counts.

    On the decision's own day the order is unknown (the decision was made at an unstated
    hour, and members before 2010 carry midnight for a time), so a same-day intro never counts.
    """
    return clause.published.date() < day


def reading(record: DatedTitle, decision: Document) -> DatedReading:
    """The act's short title as of the decision, or the refusal (fail closed)."""
    found = DatedReading(act=record.act, decision=decision.member)
    day = decision_day(decision)
    if day is None:
        return found.model_copy(update={"refusal": NO_DECISION_DATE})
    usable = [c for c in record.clauses if _published_by(c, day)]
    if not usable:
        return found.model_copy(update={"refusal": NO_EVIDENCE})
    names = sorted({c.name for c in usable})
    if len(names) > 1:
        return found.model_copy(update={"refusal": CONFLICT + ", ".join(names)})
    evidence = max(usable, key=lambda c: (c.published, c.member))
    found = found.model_copy(update={"evidence": evidence})
    blocking = _blocking(record.blockers, evidence.published.date(), day)
    if blocking:
        return found.model_copy(update={"refusal": BLOCKED + ", ".join(blocking)})
    return found.model_copy(update={"name": evidence.name})


def _blocking(blockers: Iterable[Blocker], since: date, day: date) -> list[str]:
    """Every blocker from the evidence's day through the decision's, both days included."""
    return sorted({b.member for b in blockers if b.day is None or since <= b.day <= day})


def titles_at(
    static: dict[str, str], dated: Iterable[DatedTitle], decision: Document
) -> dict[str, str]:
    """The static titles plus each untitled act's short title as of the decision."""
    titles = dict(static)
    for record in dated:
        name = reading(record, decision).name
        if record.act not in titles and name is not None:
            titles[record.act] = name
    return titles
