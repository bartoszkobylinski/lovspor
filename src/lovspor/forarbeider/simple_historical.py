"""#1311: the historical marking of a forarbeid whose act was repealed or never adopted.

Owner decisions 2026-12-13 and 2026-12-17: a published forarbeid carries a
status label when the act it amends, or the new act it proposed, was later
repealed, and when the proposal was not adopted (a proposal the Government
withdrew included). ``record_type`` says which of the three. The facts are
structured, staged as ``historical.json`` beside the supporting source they
rest on (``historical-source``), and checked here before anything is rendered:

- the marking names this exact ``(document_id, version_id)``;
- the staged source has the digest the marking names. For a repeal its text
  names the act (its ``YYYY-MM-DD-N`` reference) and the repeal date in
  Norwegian (``15. september 2025``); for a proposal not adopted it names the
  proposition (``Prop. 9 L (2024-2025)``, with either dash) and holds the
  marking's ``statement`` word for word;
- the D10 condition it cites is in the D10 text the verified signed record
  binds (``assessment_text_sha256``).

The signed record has no structured field for the condition: it exists only
as prose in the signed text. So whether a D10 *requires* the marking cannot be
checked from the record, and a document staged without a marking is published
without a label.
"""

import re
from datetime import date
from hashlib import sha256
from typing import Annotated, Literal, NamedTuple

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from lovspor.forarbeider.corpus_models import _loaded
from lovspor.forarbeider.corpus_render import _UNSAFE_CHARACTER
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.version_models import canonical_text

_MONTHS = (
    "januar",
    "februar",
    "mars",
    "april",
    "mai",
    "juni",
    "juli",
    "august",
    "september",
    "oktober",
    "november",
    "desember",
)


def _plain(text: str) -> str:
    if not text.strip() or _UNSAFE_CHARACTER.search(text):
        raise ValueError("empty or unsafe text")
    return text


_Text = Annotated[str, AfterValidator(_plain)]
_Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class SupportingSource(_Frozen):
    """The source the repeal is read from: a stated reference and the digest of its bytes."""

    ref: _Text
    sha256: _Digest


class D10Condition(_Frozen):
    """Where the signed D10 text states the marking condition: the text, a heading, an item."""

    assessment_text_sha256: _Digest
    section: _Text
    item: _Text


class _Marked(_Frozen):
    """What every marking states: the version it is for and what it rests on."""

    schema_version: Literal[1] = 1
    document_id: _Text
    version_id: _Digest
    supporting_source: SupportingSource
    d10_condition: D10Condition


class _Repeal(_Marked):
    repealed_act: str = Field(pattern=r"^LOV-\d{4}-\d{2}-\d{2}-\d{1,4}$")
    repealed_on: date


class HistoricalMarking(_Repeal):
    """The act the proposal amends was later repealed."""

    record_type: Literal["forarbeider_historical_marking"] = "forarbeider_historical_marking"


class NewActMarking(_Repeal):
    """The new act the proposal created was later repealed."""

    record_type: Literal["forarbeider_new_act_marking"] = "forarbeider_new_act_marking"


class NotAdoptedMarking(_Marked):
    """The proposal was not adopted, or was withdrawn: ``statement`` is where the source says so."""

    record_type: Literal["forarbeider_not_adopted_marking"] = "forarbeider_not_adopted_marking"
    statement: _Text


Marking = HistoricalMarking | NewActMarking | NotAdoptedMarking
_MARKING: TypeAdapter[Marking] = TypeAdapter(Annotated[Marking, Field(discriminator="record_type")])


def marking_text(marking: Marking) -> str:
    return canonical_text(marking)


def parse_marking(raw: bytes) -> Marking:
    """The marking in ``raw``, which must be its canonical bytes and nothing more.

    Raises:
        ForarbeiderRefusedError: ``schema_invalid`` for anything else.
    """
    try:
        marking = _MARKING.validate_python(_loaded(raw))
    except (ValidationError, ForarbeiderRefusedError) as error:
        raise ForarbeiderRefusedError(RefusalReason.SCHEMA_INVALID, "historical") from error
    if marking_text(marking).encode() != raw:
        raise ForarbeiderRefusedError(RefusalReason.SCHEMA_INVALID, "historical")
    return marking


class MarkingSubject(NamedTuple):
    """What the marking must agree with: the version published, its citation
    (``Prop. 9 L (2024-2025)``) and the verified D10 text."""

    document_id: str
    version_id: str
    citation: str
    assessment_text_sha256: str


def checked_marking(staged: tuple[bytes, bytes], subject: MarkingSubject) -> Marking:
    """The staged marking, when it agrees with its source, the version and the D10 text.

    Raises:
        ForarbeiderRefusedError: ``schema_invalid``, ``not_publishable`` naming the
            check, or ``d10_mismatch`` for a condition in another D10 text.
    """
    raw, source = staged
    marking = parse_marking(raw)
    if (marking.document_id, marking.version_id) != (subject.document_id, subject.version_id):
        raise _refused("historical_document")
    if sha256(source).hexdigest() != marking.supporting_source.sha256:
        raise _refused("historical_source_digest")
    if not _supports(marking, source.decode(errors="replace"), subject.citation):
        raise _refused("historical_source_content")
    if marking.d10_condition.assessment_text_sha256 != subject.assessment_text_sha256:
        raise ForarbeiderRefusedError(RefusalReason.D10_MISMATCH, "historical_d10_condition")
    return marking


def historical_fields(marking: Marking) -> dict[str, object]:
    """The front matter fields the label is rendered from, and what they rest on."""
    condition = marking.d10_condition
    return {
        "historical_d10_condition": f"{condition.section}: {condition.item}",
        **_facts(marking),
        "historical_source": marking.supporting_source.ref,
        "historical_source_sha256": marking.supporting_source.sha256,
    }


def _facts(marking: Marking) -> dict[str, object]:
    if isinstance(marking, NotAdoptedMarking):
        return {"historical_outcome": "not_adopted"}
    repeal: dict[str, object] = {
        "historical_repealed_act": marking.repealed_act,
        "historical_repealed_on": marking.repealed_on.isoformat(),
    }
    return (
        {**repeal, "historical_proposal": "new_act"}
        if isinstance(marking, NewActMarking)
        else repeal
    )


def _supports(marking: Marking, text: str, citation: str) -> bool:
    if isinstance(marking, NotAdoptedMarking):
        return _dashed(citation) in _dashed(text) and marking.statement in text
    return _names_the_repeal(marking, text)


def _dashed(text: str) -> str:
    return text.replace("\N{EN DASH}", "-")


def _names_the_repeal(marking: _Repeal, text: str) -> bool:
    on = marking.repealed_on
    spoken = f"{on.day}. {_MONTHS[on.month - 1]} {on.year}"
    reference = marking.repealed_act.removeprefix("LOV-")
    return re.search(rf"\b{re.escape(reference)}\b", text) is not None and spoken in text


def _refused(check: str) -> ForarbeiderRefusedError:
    return ForarbeiderRefusedError(RefusalReason.NOT_PUBLISHABLE, check)
