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
2. ``delvis vedtatt``: the same, but the record states a departure: the
   vedtakstekst "... med avvik/tillegg", or a typed Lovanmerkning;
3. ``ikke fulgt``: every decisive vote failed, there is no Lovvedtak, and the
   vedtakstekst does not say the decision followed the Innst.;
4. ``ikke fastslått``: anything else, including no decisive vote at all.

**Page (C2).** The Innst.'s page on www.stortinget.no is the bound reference's
``lenke_url`` as given, ``https:`` added to a scheme-relative link, and only when
it is the Storting's Innstillinger page of this session and id; otherwise none.

Plenary proposals ("Forslag nr. N") are kept as votes only. Their number is not
the number of a minority proposal in the Innst., so no vote is mapped to one.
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
    LovvedtakText,
    ProposalKind,
    ProposalRef,
    PublicationReference,
    VoteRecord,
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


def _decisive(votes: Sequence[VoteRecord]) -> tuple[VoteRecord, ...]:
    return tuple(v for v in votes if " ".join(v.tema.split()).rstrip(".").lower() in _DECISIVE)


def _remarks(case: CaseRecord) -> tuple[str, ...]:
    return tuple(
        ref.export_id for ref in case.references if ref.type == "lovanmerkning" and ref.export_id
    )


def adoption(case: CaseRecord, votes: Sequence[VoteRecord]) -> Adoption:
    """The C5 state of the case's decision, with the evidence it rests on."""
    decisive = _decisive(votes)
    outcomes = {vote.vedtatt for vote in decisive}
    vote_ids = tuple(vote.votering_id for vote in decisive)
    laws = tuple(decision.export_id for decision in case.law_decisions)
    text = case.decision_text or ""
    departure = _DEPARTURE in text
    if outcomes == {False} and not laws and _FOLLOWED not in text:
        return Adoption(state="ikke fulgt", vote_ids=vote_ids)
    if outcomes != {True} or not laws:
        return Adoption(
            state="ikke fastslått", vote_ids=vote_ids, references=laws, departure_stated=departure
        )
    remarks = _remarks(case)
    state: AdoptionState = "delvis vedtatt" if departure or remarks else "vedtatt"
    return Adoption(
        state=state, vote_ids=vote_ids, references=laws + remarks, departure_stated=departure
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


def _case_votes(case: CaseRecord, votes: Sequence[CaseVotes]) -> tuple[VoteRecord, ...]:
    """The case's one vote record; none, or two to choose between, give no votes."""
    matching = [record for record in votes if record.sak_id == case.sak_id]
    return matching[0].votes if len(matching) == 1 else ()


def _amended_acts(case: CaseRecord, lovvedtak: Sequence[LovvedtakText]) -> tuple[str, ...]:
    named = {decision.export_id for decision in case.law_decisions}
    acts = {act for text in lovvedtak if text.export_id in named for act in text.amended_acts}
    return tuple(sorted(acts))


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
        votes=case_votes,
        adoption=adoption(case, case_votes),
        amended_acts=_amended_acts(case, lovvedtak),
        stortinget_page_url=_page_url(case, publication_id),
    )
