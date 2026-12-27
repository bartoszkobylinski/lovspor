"""Link an Innst. L to its case, proposal, votes and Lovvedtak, offline (#1373, D10 C5).

**Binding.** A case belongs to the Innst. only through a typed ``innstilling``
reference whose ``eksport_id`` is the publication id, whose ``lenke_url`` names
that id and whose link text states the same Innst. (ADR-0017: ``henvisning`` is
never a link). No case, several cases or a reference that contradicts itself
leave the link empty: the Innst. is still published, its adoption ``ikke
fastslått``. Nothing here chooses between candidates.

**Adoption (C5).** Read only from the votes and the typed references, never from
the case status alone. The decisive votes are "Innstillingens tilråding" and
"Lovens overskrift og loven i sin helhet":

1. ``vedtatt``: every decisive vote passed and the case has a typed Lovvedtak;
2. ``delvis vedtatt``: the same, but the record shows a departure: the
   vedtakstekst "... med avvik/tillegg", a typed Lovanmerkning, or an adopted
   proposal ("Forslag nr. ... på vegne av ...");
3. ``ikke fulgt``: every decisive vote failed, there is no Lovvedtak, and the
   vedtakstekst does not say the decision followed the Innst.;
4. ``ikke fastslått``: anything else, including no decisive vote at all.

**Page (C2).** The Innst.'s page on www.stortinget.no is the bound reference's
``lenke_url`` as given, ``https:`` added to a scheme-relative link, and only when
it is the Storting's Innstillinger page of this session and id; otherwise none.

**Evidence.** Whatever the state, the adoption lists every vote of the case with
how it counted, and every fact of the case record (vedtakstekst, Lovvedtak,
Lovanmerkning), each with the digest of the body it was read from. An adopted
proposal is a departure from the tilråding whether it was a minority proposal of
the Innst. or made in the chamber: its number is not the number of a minority
proposal in the Innst., so it is cited by vote id and theme, never mapped to one.
"""

import re
from collections.abc import Sequence

from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.innst_case_reader import url_names
from lovspor.forarbeider.innst_link_models import (
    Adoption,
    AdoptionState,
    CaseBinding,
    CaseRecord,
    CaseVotes,
    InnstillingLink,
    LinkSource,
    LovvedtakText,
    ProposalKind,
    ProposalRef,
    PublicationReference,
    RecordEvidence,
    VoteEvidence,
    VoteRecord,
    VoteRole,
)
from lovspor.forarbeider.stortinget_identity import parse_publication_id, require_agreement

_DECISIVE = (
    "innstillingens tilråding",
    "lovens overskrift og loven i sin helhet",
    "lovenes overskrift og loven i sin helhet",
)
_DEPARTURE = "med avvik/tillegg"
_FOLLOWED = "i samsvar med innstillingen"
_EN_DASH = "\u2013"
_PAGE = (
    "https://www.stortinget.no/no/Saker-og-publikasjoner/Publikasjoner/Innstillinger/Stortinget/"
)


_PROPOSAL = re.compile(r"forslag nr\. .+ på vegne av ", re.IGNORECASE)
_SOURCE_ORDER = ("sak", "voteringer", "lovvedtak")


def _role(vote: VoteRecord) -> VoteRole:
    theme = " ".join(vote.tema.split())
    if theme.rstrip(".").lower() in _DECISIVE:
        return "decisive"
    if _PROPOSAL.match(theme):
        return "adopted proposal" if vote.vedtatt else "rejected proposal"
    return "not decisive"


def _vote_evidence(record: CaseVotes | None) -> tuple[VoteEvidence, ...]:
    if record is None:
        return ()
    return tuple(
        VoteEvidence(
            votering_id=vote.votering_id,
            tema=vote.tema,
            vedtatt=vote.vedtatt,
            role=_role(vote),
            source=record.sha256,
        )
        for vote in record.votes
    )


def _remarks(case: CaseRecord) -> tuple[str, ...]:
    return tuple(
        ref.export_id for ref in case.references if ref.type == "lovanmerkning" and ref.export_id
    )


def _text_sources(export_id: str, lovvedtak: Sequence[LovvedtakText]) -> tuple[str, ...]:
    return tuple(sorted({text.sha256 for text in lovvedtak if text.export_id == export_id}))


def _record_evidence(
    case: CaseRecord, lovvedtak: Sequence[LovvedtakText]
) -> tuple[RecordEvidence, ...]:
    text = case.decision_text
    stated = (
        ()
        if text is None
        else (RecordEvidence(kind="vedtakstekst", value=text, source=case.sha256),)
    )
    laws = tuple(
        RecordEvidence(
            kind="lovvedtak",
            value=decision.export_id,
            source=case.sha256,
            text_sources=_text_sources(decision.export_id, lovvedtak),
        )
        for decision in case.law_decisions
    )
    remarks = tuple(
        RecordEvidence(kind="lovanmerkning", value=remark, source=case.sha256)
        for remark in _remarks(case)
    )
    return stated + laws + remarks


def _state(case: CaseRecord, votes: Sequence[VoteEvidence]) -> AdoptionState:
    outcomes = {vote.vedtatt for vote in votes if vote.role == "decisive"}
    text = case.decision_text or ""
    if outcomes == {False} and not case.law_decisions and _FOLLOWED not in text:
        return "ikke fulgt"
    if outcomes != {True} or not case.law_decisions:
        return "ikke fastslått"
    adopted = any(vote.role == "adopted proposal" for vote in votes)
    departed = _DEPARTURE in text or bool(_remarks(case)) or adopted
    return "delvis vedtatt" if departed else "vedtatt"


def adoption(
    case: CaseRecord, record: CaseVotes | None, lovvedtak: Sequence[LovvedtakText] = ()
) -> Adoption:
    """The C5 state of the case's decision, with every vote and fact it was read from."""
    votes = _vote_evidence(record)
    state = _state(case, votes)
    laws = tuple(decision.export_id for decision in case.law_decisions)
    adopted = state in {"vedtatt", "delvis vedtatt"}
    return Adoption(
        state=state,
        vote_ids=tuple(vote.votering_id for vote in votes if vote.role == "decisive"),
        references=laws + (_remarks(case) if adopted else ()),
        departure_stated=_DEPARTURE in (case.decision_text or ""),
        votes=votes,
        record=_record_evidence(case, lovvedtak),
    )


def _states_innstilling(ref: PublicationReference, publication_id: str) -> bool:
    try:
        require_agreement(publication_id, ref.text)
    except ForarbeiderRefusedError:
        return False
    return url_names(ref.url, publication_id)


def _naming(case: CaseRecord, publication_id: str) -> tuple[PublicationReference, ...]:
    return tuple(
        ref
        for ref in case.references
        if ref.type == "innstilling" and ref.export_id == publication_id
    )


def _bind(
    publication_id: str, cases: Sequence[CaseRecord]
) -> tuple[CaseBinding, CaseRecord | None]:
    found = {case.sak_id: case for case in cases if _naming(case, publication_id)}
    if not found:
        return "no_case", None
    if len(found) > 1:
        return "several_cases", None
    case = next(iter(found.values()))
    if not all(_states_innstilling(ref, publication_id) for ref in _naming(case, publication_id)):
        return "inconsistent_reference", None
    return "bound", case


def _page_url(case: CaseRecord, publication_id: str) -> str | None:
    """The one Storting page the case's typed references give the Innst. (C2), or ``None``."""
    session = parse_publication_id(publication_id).session
    page = re.compile(re.escape(f"{_PAGE}{session}/{publication_id}") + "/?")
    given = {
        f"https:{url}" if url.startswith("//") else url
        for ref in _naming(case, publication_id)
        if (url := ref.url) is not None
    }
    found = [url for url in given if page.fullmatch(url)]
    return found[0] if len(given) == 1 and found else None


def _citation(text: str) -> str:
    """The session's separator as the corpus cites a Prop.: an en dash (identity.citation)."""
    head, separator, session = text.rpartition("(")
    return head + separator + session.replace("-", _EN_DASH) if separator else text


def _proposal(ref: PublicationReference) -> ProposalRef | None:
    kind: ProposalKind
    if ref.type == "regjering" and ref.subtype == "proposisjon":
        kind = "proposisjon"
    elif ref.type == "dok8":
        kind = "representantforslag"
    else:
        return None
    return ProposalRef(
        kind=kind, citation=_citation(ref.text), url=ref.url, export_id=ref.export_id
    )


def _case_votes(case: CaseRecord, votes: Sequence[CaseVotes]) -> CaseVotes | None:
    """The case's one vote record; none, or two to choose between, give none."""
    matching = [record for record in votes if record.sak_id == case.sak_id]
    return matching[0] if len(matching) == 1 else None


def _named(case: CaseRecord, lovvedtak: Sequence[LovvedtakText]) -> tuple[LovvedtakText, ...]:
    named = {decision.export_id for decision in case.law_decisions}
    return tuple(text for text in lovvedtak if text.export_id in named)


def _amended_acts(case: CaseRecord, lovvedtak: Sequence[LovvedtakText]) -> tuple[str, ...]:
    return tuple(sorted({act for text in _named(case, lovvedtak) for act in text.amended_acts}))


def _sources(
    case: CaseRecord, record: CaseVotes | None, lovvedtak: Sequence[LovvedtakText]
) -> tuple[LinkSource, ...]:
    """Every body the link was read from, by kind, identifier and digest, sorted."""
    found = [LinkSource(kind="sak", identifier=str(case.sak_id), sha256=case.sha256)]
    if record is not None:
        found.append(
            LinkSource(kind="voteringer", identifier=str(record.sak_id), sha256=record.sha256)
        )
    found += [
        LinkSource(kind="lovvedtak", identifier=text.export_id, sha256=text.sha256)
        for text in _named(case, lovvedtak)
    ]
    unique = {(_SOURCE_ORDER.index(s.kind), s.identifier, s.sha256): s for s in found}
    return tuple(unique[key] for key in sorted(unique))


def link_innstilling(
    publication_id: str,
    cases: Sequence[CaseRecord],
    votes: Sequence[CaseVotes],
    lovvedtak: Sequence[LovvedtakText],
) -> InnstillingLink:
    """The link record of one Innst. L; an unbound Innst. gets an empty one.

    Raises:
        ForarbeiderRefusedError: ``publication_id`` is not an Innst. L id.
    """
    parse_publication_id(publication_id)
    binding, case = _bind(publication_id, cases)
    if case is None:
        return InnstillingLink(publication_id=publication_id, case_binding=binding)
    case_votes = _case_votes(case, votes)
    proposals = (_proposal(ref) for ref in case.references)
    return InnstillingLink(
        publication_id=publication_id,
        case_binding=binding,
        parliamentary_case=case.sak_id,
        committee=case.committee,
        proposals=tuple(proposal for proposal in proposals if proposal is not None),
        law_decisions=case.law_decisions,
        law_remarks=_remarks(case),
        votes=() if case_votes is None else case_votes.votes,
        adoption=adoption(case, case_votes, lovvedtak),
        amended_acts=_amended_acts(case, lovvedtak),
        stortinget_page_url=_page_url(case, publication_id),
        sources=_sources(case, case_votes, lovvedtak),
    )
