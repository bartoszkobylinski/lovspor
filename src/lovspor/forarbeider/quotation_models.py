"""The sources a quotation in an Innst. L is checked against, and the proof of a match (#1391).

FC5 for an Innst. L (:mod:`lovspor.forarbeider.span_assessment_innst`) omits a
quotation whose origin it cannot prove. A quotation of a statute, or of an
official document lovverk already publishes, is admitted only when its text is
found, word for word after a fixed normalisation, in that source as it read at
the right time (:mod:`lovspor.forarbeider.quotation_verify`). The source text
is never taken from the document: it comes from the lovverk corpus, gathered by
:mod:`lovspor.forarbeider.quotation_corpus` into one record per document,
:class:`QuotationSources`, staged as ``quotations.json``.

- :class:`StatuteVersion` is one committed version of an act in lovverk: the
  corpus commit and path it was read from, the act's names, Lovdata's date of
  the last change in force (``lastChangeInForce``) and the date the text was
  retrieved. That version's text was in force on every day from the first to
  the second, and on no other day can it be shown to have been;
- :class:`OfficialDocument` is one forarbeid lovverk publishes: its citation
  ("Prop. 9 L (2024-2025)", an en dash), the commit and path, its ``version_id`` and its
  published text, which holds only what its own policy cleared.

A :class:`QuotationProof` is what an admitted quotation carries: rule
:data:`QUOTATION_RULE`, the source's id, the provision or ``document``, the
version, the digest of the exact source text compared and whether the quote
is the whole of it. Nothing is fetched, written or published here.
"""

import hashlib
from datetime import date
from typing import Annotated, Final, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from lovspor.forarbeider.corpus_models import _loaded
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.version_models import canonical_text

#: The quotation rule; a change to it is the D10 re-assessment trigger R5.
QUOTATION_RULE: Final = "verified-quotation/1"

_Text = Annotated[str, Field(pattern=r"\S")]
_Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
_Commit = Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]
#: A provision's number as the act writes it, spaces removed: ``18``, ``1-1``, ``18a``.
_Section = Annotated[str, Field(pattern=r"^\d+(?:-\d+)?[a-zæøå]?$")]
_Name = Annotated[str, Field(pattern=r"^[a-zæøå][a-zæøå.-]*$")]
#: A citation in one written form, the years joined by an en dash: "Prop. 9 L (2024-2025)".
_Citation = Annotated[str, Field(pattern=r"^(?:Prop|Innst)\. \d+ L \(\d{4}\u2013\d{4}\)$")]


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Provision(_Frozen):
    """One provision of a version, as lovverk renders it: its heading and its text."""

    section: _Section
    text: _Text


class StatuteVersion(_Frozen):
    """One committed version of an act, and the days its text is shown to have been in force."""

    act_id: _Text
    ref_id: _Text
    names: tuple[_Name, ...] = Field(min_length=1)
    corpus_commit: _Commit
    path: _Text
    in_force_from: date
    recorded_on: date
    provisions: tuple[Provision, ...]

    @model_validator(mode="after")
    def _one_window(self) -> Self:
        if self.in_force_from > self.recorded_on:
            raise ValueError("a version is in force from before it was recorded")
        sections = [item.section for item in self.provisions]
        if len(sections) != len(set(sections)):
            raise ValueError("a provision is listed twice")
        return self


class OfficialDocument(_Frozen):
    """One forarbeid lovverk publishes: its citation, version and published text."""

    document_id: _Text
    citation: _Citation
    corpus_commit: _Commit
    path: _Text
    version_id: _Digest
    text: _Text


class QuotationSources(_Frozen):
    """Every source the quotations of one Innst. L may be checked against."""

    record_type: Literal["forarbeider_quotation_sources"] = "forarbeider_quotation_sources"
    schema_version: Literal[1] = 1
    corpus: Literal["lovverk"] = "lovverk"
    document_id: _Text
    statutes: tuple[StatuteVersion, ...]
    documents: tuple[OfficialDocument, ...]


class QuotationProof(_Frozen):
    """Why one quotation is admitted: the source, its version and the text compared."""

    rule: Literal["verified-quotation/1"] = QUOTATION_RULE
    kind: Literal["statute", "official_document"]
    source_document_id: _Text
    locator: _Text
    source_version: _Text
    source_text_sha256: _Digest
    valid_on: date | None
    match: Literal["full", "partial"]


def sources_text(sources: QuotationSources) -> str:
    return canonical_text(sources)


def parse_sources(raw: bytes) -> QuotationSources:
    """The record in ``raw``, which must be its canonical bytes and nothing more.

    Raises:
        ForarbeiderRefusedError: ``schema_invalid`` for anything else.
    """
    try:
        sources = QuotationSources.model_validate(_loaded(raw))
    except (ValidationError, ForarbeiderRefusedError) as error:
        raise ForarbeiderRefusedError(RefusalReason.SCHEMA_INVALID, "quotations") from error
    if sources_text(sources).encode() != raw:
        raise ForarbeiderRefusedError(RefusalReason.SCHEMA_INVALID, "quotations")
    return sources
