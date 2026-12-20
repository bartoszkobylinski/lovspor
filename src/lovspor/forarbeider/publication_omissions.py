"""What a published document leaves out, and why: completeness metadata (#1311, #1373).

The owner decision of 2026-12-15 (#1311, D10 conditions C11 and C12.2)
publishes the permitted text of a document with visible markers in place of
what it may not or cannot reproduce, instead of refusing the document:

- **extraction**: an entry the extractor could not shape (a gap: a table, an
  unsupported or malformed structure) inside a fetched part. Never screened as
  text nor classed by FC5, so it is never published;
- **rights**: a span the FC7 decision does not allow (``deny`` or
  ``unresolved``), and a whole annex part, which this path never renders.

Each omission is recorded by its part, its location (the entry id, or
``part`` for a whole part), its reason and its size: the characters of the
omitted source text, never the text. The omitted share is counted over the
main text, every part's spans and gap texts; the document's vedlegg are
references, not main text. Above 30 % it is a coverage warning, never a
refusal. A privacy hit or a page not fetched is no omission: the gate refuses
those before anything here is computed, unless the owner's signed clearance
lists the hit (#1373), and then the span is published, not omitted.
"""

from collections.abc import Iterator
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from lovspor.forarbeider.document_models import DocumentExtraction, Gap, Part

OmissionReason = Literal["extraction", "rights"]
#: The markers that stand in the text for an omission; they reproduce nothing of it.
MARKERS: dict[OmissionReason, str] = {
    "extraction": "[innhold ikke gjengitt — se kilden]",
    "rights": "[innhold utelatt — se kilden]",
}
WHOLE_PART = "part"
#: Above this share (in percent) of the main text omitted, the document carries a warning.
COVERAGE_WARNING_PERCENT = 30


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Omission(_Frozen):
    """One omitted entry or part: where it sits, why, and its size in the source."""

    part: str = Field(pattern=r"\S")
    location: str = Field(pattern=r"\S")
    reason: OmissionReason
    characters: int = Field(ge=0)


class Completeness(_Frozen):
    """Every omission of a published document, and the share of the main text they hold."""

    omissions: tuple[Omission, ...]
    omitted_count: int = Field(ge=0)
    omitted_characters: int = Field(ge=0)
    main_text_characters: int = Field(ge=0)
    omitted_share: float = Field(ge=0, le=1)
    coverage_warning: bool

    @model_validator(mode="after")
    def _counts_follow(self) -> Self:
        expected = _summary(self.omissions, self.main_text_characters)
        if self != expected:
            raise ValueError("completeness counts do not follow from the omissions")
        return self


def document_completeness(extraction: DocumentExtraction, allowed: frozenset[str]) -> Completeness:
    """The omissions of ``extraction`` when only the spans in ``allowed`` may be published."""
    omissions = tuple(o for part in extraction.parts for o in _part_omissions(part, allowed))
    return _summary(omissions, sum(_characters(part) for part in extraction.parts))


def _summary(omissions: tuple[Omission, ...], main: int) -> Completeness:
    omitted = sum(item.characters for item in omissions)
    return Completeness.model_construct(
        omissions=omissions,
        omitted_count=len(omissions),
        omitted_characters=omitted,
        main_text_characters=main,
        omitted_share=round(omitted / main, 4) if main else 0.0,
        coverage_warning=omitted * 100 > COVERAGE_WARNING_PERCENT * main,
    )


def _part_omissions(part: Part, allowed: frozenset[str]) -> Iterator[Omission]:
    if part.annex:
        yield Omission(
            part=part.id, location=WHOLE_PART, reason="rights", characters=_characters(part)
        )
        return
    for entry in part.entries:
        if isinstance(entry, Gap):
            yield Omission(
                part=part.id, location=entry.id, reason="extraction", characters=_size(entry)
            )
        elif entry.id not in allowed:
            size = len(entry.text)
            yield Omission(part=part.id, location=entry.id, reason="rights", characters=size)


def _size(gap: Gap) -> int:
    return 0 if gap.text is None else len(gap.text)


def _characters(part: Part) -> int:
    return sum(_size(e) if isinstance(e, Gap) else len(e.text) for e in part.entries)
