"""Read a Storting case and its votes from the API's XML, offline (#1373, ADR-0017).

The bodies are the ones the Stortinget fetcher stored (``sak?sakid=``,
``voteringer?sakid=``). Nothing is fetched. The case's Lovvedtak come from
:func:`lovspor.stortinget_case_source.parse_sak`, the crosswalk's own reader: a
typed ``lovvedtak`` reference whose link text, session and ``eksport_id`` agree.
This module adds one check that reader leaves out: ``lenke_url`` must name the
same ``eksport_id``. Free text (``henvisning``, titles, ``kortvedtak``) is never
read as a link. Only the vote fields D10 C6 allows are read; the president and
every per-member record are never looked at. Each record carries the SHA-256 of
the exact bytes it was read from, so a link names its inputs by digest.
"""

from datetime import UTC, datetime
from hashlib import sha256

from lxml import etree

from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.innst_link_models import (
    CaseRecord,
    CaseVotes,
    Committee,
    LawDecisionRef,
    PublicationReference,
    VoteRecord,
)
from lovspor.parsing.xml_normalizer import safe_parser
from lovspor.stortinget_case_source import CaseSnapshot, LawDecision, parse_sak
from lovspor.stortinget_discovery import export_id

_NS = "{http://data.stortinget.no}"
_EN_DASH = "\u2013"
#: parse_sak reads the body, the id and the digest; the observation fields are not its input.
_UNOBSERVED = datetime(1970, 1, 1, tzinfo=UTC)


def digest(body: bytes) -> str:
    """The SHA-256 of the bytes as given: a source is named by what was read."""
    return sha256(body).hexdigest()


def _refuse(detail: str) -> ForarbeiderRefusedError:
    return ForarbeiderRefusedError(RefusalReason.INPUT_UNREADABLE, detail)


def parse_root(body: bytes, tag: str) -> etree._Element:
    """The document element, when the body is well-formed, DTD-free and ``tag``."""
    if b"<!DOCTYPE" in body.upper():
        raise _refuse("XML DTD")
    try:
        root = etree.fromstring(body, parser=safe_parser())
    except etree.XMLSyntaxError as exc:
        raise _refuse("XML not well-formed") from exc
    if root.getroottree().docinfo.internalDTD is not None:
        raise _refuse("XML DTD")
    if root.tag != tag:
        raise _refuse(f"root {root.tag!r}")
    return root


def _text(element: etree._Element, name: str) -> str | None:
    value = (element.findtext(f"{_NS}{name}") or "").strip()
    return value or None


def _integer(element: etree._Element, name: str) -> int:
    try:
        return int(_text(element, name) or "")
    except ValueError as exc:
        raise _refuse(name) from exc


def _reference(element: etree._Element) -> PublicationReference:
    return PublicationReference(
        type=_text(element, "type") or "",
        subtype=_text(element, "undertype"),
        export_id=_text(element, "eksport_id"),
        text=_text(element, "lenke_tekst") or "",
        url=_text(element, "lenke_url"),
    )


def url_names(url: str | None, publication_id: str) -> bool:
    """True when the link's last path segment is the publication id itself."""
    if url is None:
        return False
    path = url.split("#", 1)[0].split("?", 1)[0]
    segments = [segment for segment in path.split("/") if segment]
    return bool(segments) and segments[-1] == publication_id


def _decision_ref(
    decision: LawDecision, references: tuple[PublicationReference, ...]
) -> LawDecisionRef | None:
    """The decision, when every typed reference to it links to its own id."""
    identity = export_id(decision)
    citation = f"Lovvedtak {decision.number} ({decision.session_id})"
    naming = [ref for ref in references if ref.type == "lovvedtak" and ref.text == citation]
    if not naming or not all(url_names(ref.url, identity) for ref in naming):
        return None
    return LawDecisionRef(export_id=identity, citation=citation.replace("-", _EN_DASH))


def _law_decisions(
    body: bytes, sak_id: int, references: tuple[PublicationReference, ...]
) -> tuple[LawDecisionRef, ...]:
    snapshot = CaseSnapshot(sak_id, "", _UNOBSERVED, "application/xml", digest(body), body)
    try:
        decisions = parse_sak(snapshot).lovvedtak
    except ValueError as exc:
        raise _refuse("case") from exc
    found = (_decision_ref(decision, references) for decision in decisions)
    return tuple(ref for ref in found if ref is not None)


def _committee(root: etree._Element) -> Committee | None:
    element = root.find(f"{_NS}komite")
    if element is None:
        return None
    identity, name = _text(element, "id"), _text(element, "navn")
    return Committee(id=identity, name=name) if identity and name else None


def read_case(body: bytes) -> CaseRecord:
    """The case's id, session, committee, vedtakstekst and typed references.

    Raises:
        ForarbeiderRefusedError: the body is not a readable ``detaljert_sak``.
    """
    root = parse_root(body, f"{_NS}detaljert_sak")
    sak_id = _integer(root, "id")
    path = f"{_NS}publikasjon_referanse_liste/{_NS}publikasjon_referanse"
    references = tuple(_reference(element) for element in root.findall(path))
    return CaseRecord(
        sak_id=sak_id,
        sha256=digest(body),
        session=_text(root, "sak_sesjon") or "",
        committee=_committee(root),
        decision_text=_text(root, "vedtakstekst"),
        references=references,
        law_decisions=_law_decisions(body, sak_id, references),
    )


def _flag(element: etree._Element, name: str) -> bool:
    value = _text(element, name)
    if value not in {"true", "false"}:
        raise _refuse(name)
    return value == "true"


def _vote(element: etree._Element) -> VoteRecord:
    return VoteRecord(
        votering_id=_integer(element, "votering_id"),
        tema=_text(element, "votering_tema") or "",
        vedtatt=_flag(element, "vedtatt"),
        antall_for=_integer(element, "antall_for"),
        antall_mot=_integer(element, "antall_mot"),
        tid=_text(element, "votering_tid") or "",
        result=_text(element, "votering_resultat_type_tekst"),
    )


def read_votes(body: bytes) -> CaseVotes:
    """The case's votes in record order, with only the C6 fields.

    Raises:
        ForarbeiderRefusedError: the body is not a readable ``sak_votering_oversikt``.
    """
    root = parse_root(body, f"{_NS}sak_votering_oversikt")
    path = f"{_NS}sak_votering_liste/{_NS}sak_votering"
    votes = tuple(_vote(element) for element in root.findall(path))
    return CaseVotes(sak_id=_integer(root, "sak_id"), sha256=digest(body), votes=votes)
