"""The data an Innst. L links to: its case, proposal, votes and Lovvedtak (#1373, D10 C5/C6).

Only what D10 C6 allows is kept: the case id, publication ids, types and link
texts, the committee, the vote theme, result, ``vedtatt``, the counts and the
time, and the Lovvedtak id. No model here has a field for per-member vote data
or for any MP metadata (name, date of birth, gender, county, party), so such
data cannot be carried even by mistake.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict

AdoptionState = Literal["vedtatt", "delvis vedtatt", "ikke fulgt", "ikke fastslått"]
CaseBinding = Literal["bound", "no_case", "several_cases", "inconsistent_reference"]
ProposalKind = Literal["proposisjon", "representantforslag"]


class _Record(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Committee(_Record):
    id: str
    name: str


class PublicationReference(_Record):
    """One typed ``publikasjon_referanse`` of a case, every field as the Storting gives it."""

    type: str
    subtype: str | None
    export_id: str | None
    text: str
    url: str | None


class LawDecisionRef(_Record):
    export_id: str
    citation: str


class CaseRecord(_Record):
    sak_id: int
    session: str
    committee: Committee | None
    decision_text: str | None
    references: tuple[PublicationReference, ...]
    law_decisions: tuple[LawDecisionRef, ...]


class VoteRecord(_Record):
    votering_id: int
    tema: str
    vedtatt: bool
    antall_for: int
    antall_mot: int
    tid: str
    result: str | None


class CaseVotes(_Record):
    sak_id: int
    votes: tuple[VoteRecord, ...]


class LovvedtakText(_Record):
    """A Lovvedtak as its own document names it, and the acts its text names."""

    export_id: str
    amended_acts: tuple[str, ...]


class ProposalRef(_Record):
    """Named by citation and official URL as given, never fetched (D10 C10)."""

    kind: ProposalKind
    citation: str
    url: str | None
    export_id: str | None


class Adoption(_Record):
    """A C5 state and the record it rests on: vote ids, typed references, the vedtakstekst."""

    state: AdoptionState
    vote_ids: tuple[int, ...] = ()
    references: tuple[str, ...] = ()
    departure_stated: bool = False


class InnstillingLink(_Record):
    """``amended_acts`` are LOV-id candidates read from Lovvedtak text, never checked here.

    ``stortinget_page_url`` is the Innst.'s page on www.stortinget.no exactly as the bound
    typed reference's ``lenke_url`` gives it, with ``https:`` before a scheme-relative link
    (D10 C2); ``None`` when no reference gives one. It is never built from the id.
    """

    publication_id: str
    case_binding: CaseBinding
    parliamentary_case: int | None = None
    committee: Committee | None = None
    proposals: tuple[ProposalRef, ...] = ()
    law_decisions: tuple[LawDecisionRef, ...] = ()
    law_remarks: tuple[str, ...] = ()
    votes: tuple[VoteRecord, ...] = ()
    adoption: Adoption = Adoption(state="ikke fastslått")
    amended_acts: tuple[str, ...] = ()
    stortinget_page_url: str | None = None
