"""Besl. O. discovery from Stortinget's own case records (E18, rulings P2-P4).

A Besl. O. decision's identity comes only from the act's Lovtidend header. The
saker listing's free-text `henvisning` proposes candidate cases through the exact
Innst. O. reference the same header names: a hint, never a link. A case is accepted
only when its own export carries a typed `vedtak`/`odelsting` reference whose link
text names exactly that decision; a `lenke_url`, when present, must name the same
decision. The URL is read, never fetched: it is a consistency check on the same
publisher, not an independent source. Several confirmations, a contradiction, a
candidate not read or no candidate at all are refusals, never a choice.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Literal

from lxml import etree

from lovspor.parsing.xml_normalizer import safe_parser
from lovspor.stortinget_case_source import CaseSnapshot, LawDecision
from lovspor.stortinget_discovery import SakHint, parse_case

BESL_O_DISCOVERY_PARSER_VERSION = "besl-o-discovery-4"
# #1405: the 2.0.0-rc reading proposes a sak whose henvisning names the Innst. O.
# or the Besl. O. anywhere in its text, not only as a whole comma-separated item.
# Another candidate set is another parsed identity, so it is another version; the
# research build keeps version 4 and its bytes.
BESL_O_COMPETITOR_PARSER_VERSION = "besl-o-discovery-5"
BESL_O_CASE_PARSER_VERSION = "sak-besl-o-1"
_NS = "http://data.stortinget.no"
_LINK = re.compile(
    r"(?:https:)?//www\.stortinget\.no/no/Saker-og-publikasjoner/Vedtak/Beslutninger/"
    r"Odelstinget/(\d{4})-(\d{4})/beso-(\d{4})(\d{2})-(\d{3})/?"
)

BeslOOutcome = Literal[
    "discovered", "not_found", "ambiguous", "incomplete", "contradicted", "no_hint"
]
Verdict = Literal["confirmed", "contradicted", "absent"]


@dataclass(frozen=True)
class TypedBeslO:
    text: str
    url: str


@dataclass(frozen=True)
class BeslODiscovery:
    """`sak_ids` are the typed confirmations; `candidates` only what the hint proposed."""

    decision: LawDecision
    outcome: BeslOOutcome
    sak_ids: tuple[int, ...]
    candidates: tuple[int, ...]
    failed: tuple[int, ...]


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\u2013", "-")).strip()


def _compact(text: str) -> str:
    return re.sub(r"[\s.]", "", _norm(text)).lower()


def innst_o_text(innst: LawDecision) -> str:
    return f"Innst. O. nr. {innst.number} ({innst.session_id})"


def besl_o_text(decision: LawDecision) -> str:
    return f"Besl. O. nr. {decision.number} ({decision.session_id})"


def innst_o_candidates(hints: Iterable[SakHint], innst: LawDecision) -> tuple[int, ...]:
    """Saker whose henvisning names exactly this Innst. O. as one of its items."""
    wanted = _compact(innst_o_text(innst))
    named = {h.sak_id for h in hints if wanted in {_compact(p) for p in h.henvisning.split(",")}}
    return tuple(sorted(named))


def _named_anywhere(henvisning: str, texts: Iterable[str]) -> bool:
    found = _compact(henvisning)
    return any(_compact(text) in found for text in texts)


def _decision_texts(decision: LawDecision) -> tuple[str, str]:
    """The Besl. O. as Stortinget's listings write it, and as the header writes it."""
    return f"beslutning. O. nr. {decision.number} ({decision.session_id})", besl_o_text(decision)


def competing_candidates(
    hints: Iterable[SakHint], innst: Iterable[LawDecision], decision: LawDecision
) -> tuple[int, ...]:
    """Saker whose henvisning names one of these Innst. O. or the Besl. O. anywhere (#1405).

    The compacted reference ends in its session in brackets, so a longer number
    (nr. 300 for nr. 30) or another session never matches; a wider match only
    proposes more candidates, and an unread or unconfirmed one refuses the chain.
    """
    texts = (*(innst_o_text(i) for i in innst), *_decision_texts(decision))
    return tuple(sorted({h.sak_id for h in hints if _named_anywhere(h.henvisning, texts)}))


def _field(element: etree._Element, name: str) -> str:
    return (element.findtext(f"{{{_NS}}}{name}") or "").strip()


def typed_besl_o(snapshot: CaseSnapshot) -> tuple[TypedBeslO, ...]:
    """The case's direct, typed Odelsting decisions; the case must parse as a case first."""
    parse_case(snapshot)
    root = etree.fromstring(snapshot.body, parser=safe_parser())
    path = f"{{{_NS}}}publikasjon_referanse_liste/{{{_NS}}}publikasjon_referanse"
    refs = [
        r
        for r in root.findall(path)
        if (_field(r, "type"), _field(r, "undertype")) == ("vedtak", "odelsting")
    ]
    return tuple(TypedBeslO(_norm(_field(r, "lenke_tekst")), _field(r, "lenke_url")) for r in refs)


def link_names(url: str, decision: LawDecision) -> bool:
    """True when a Besl. O. link names this decision by session folder and beso id."""
    match = _LINK.fullmatch(url)
    if match is None:
        return False
    first, last, beso_first, beso_last, number = match.groups()
    session = f"{first}-{last}"
    beso = beso_first == first and beso_last == last[2:]
    return beso and session == decision.session_id and int(number) == decision.number


def case_verdict(snapshot: CaseSnapshot, decision: LawDecision) -> Verdict:
    """Confirmed by the exact typed text; contradicted when text and link disagree."""
    wanted = besl_o_text(decision)
    refs = typed_besl_o(snapshot)
    exact = [r for r in refs if r.text == wanted]
    if any(r.url and not link_names(r.url, decision) for r in exact):
        return "contradicted"
    if exact:
        return "confirmed"
    if any(r.url and link_names(r.url, decision) for r in refs):
        return "contradicted"
    return "absent"


def _outcome(confirmed: Sequence[int], contradicted: bool, unread: Sequence[int]) -> BeslOOutcome:
    if contradicted:
        return "contradicted"
    if len(confirmed) > 1:
        return "ambiguous"
    if unread:
        return "incomplete"
    return "discovered" if confirmed else "not_found"


def discover_besl_o(
    decision: LawDecision, cases: Sequence[CaseSnapshot], failed: Iterable[int] = ()
) -> BeslODiscovery:
    """Exactly one confirmation discovers; any contradiction or doubt refuses."""
    unread = tuple(sorted(set(failed)))
    candidates = tuple(sorted({case.sak_id for case in cases} | set(unread)))
    if not candidates:
        return BeslODiscovery(decision, "no_hint", (), (), ())
    verdicts = {case.sak_id: case_verdict(case, decision) for case in cases}
    confirmed = tuple(sorted(s for s, v in verdicts.items() if v == "confirmed"))
    outcome = _outcome(confirmed, "contradicted" in verdicts.values(), unread)
    return BeslODiscovery(decision, outcome, confirmed, candidates, unread)
