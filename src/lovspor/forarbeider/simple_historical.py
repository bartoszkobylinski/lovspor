"""#1311: the historical marking of a forarbeid whose amended act was later repealed.

Owner decision 2026-12-13: a published forarbeid to an act that was later
repealed carries a historical label. The facts the label states (the repealed
act and the repeal date) are structured, staged as ``historical.json`` beside
the supporting source they rest on (``historical-source``), and checked here
before anything is rendered:

- the marking names this exact ``(document_id, version_id)``;
- the staged source has the digest the marking names, and its text names the
  act (its ``YYYY-MM-DD-N`` reference) and the repeal date in Norwegian
  (``15. september 2025``);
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

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError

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


class HistoricalMarking(_Frozen):
    """The structured facts a historical label states, and what each rests on."""

    record_type: Literal["forarbeider_historical_marking"] = "forarbeider_historical_marking"
    schema_version: Literal[1] = 1
    document_id: _Text
    version_id: _Digest
    repealed_act: str = Field(pattern=r"^LOV-\d{4}-\d{2}-\d{2}-\d{1,4}$")
    repealed_on: date
    supporting_source: SupportingSource
    d10_condition: D10Condition


def marking_text(marking: HistoricalMarking) -> str:
    return canonical_text(marking)


def parse_marking(raw: bytes) -> HistoricalMarking:
    """The marking in ``raw``, which must be its canonical bytes and nothing more.

    Raises:
        ForarbeiderRefusedError: ``schema_invalid`` for anything else.
    """
    try:
        marking = HistoricalMarking.model_validate(_loaded(raw))
    except (ValidationError, ForarbeiderRefusedError) as error:
        raise ForarbeiderRefusedError(RefusalReason.SCHEMA_INVALID, "historical") from error
    if marking_text(marking).encode() != raw:
        raise ForarbeiderRefusedError(RefusalReason.SCHEMA_INVALID, "historical")
    return marking


class MarkingSubject(NamedTuple):
    """What the marking must agree with: the version published and the verified D10 text."""

    document_id: str
    version_id: str
    assessment_text_sha256: str


def checked_marking(staged: tuple[bytes, bytes], subject: MarkingSubject) -> HistoricalMarking:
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
    if not _names_the_repeal(marking, source.decode(errors="replace")):
        raise _refused("historical_source_content")
    if marking.d10_condition.assessment_text_sha256 != subject.assessment_text_sha256:
        raise ForarbeiderRefusedError(RefusalReason.D10_MISMATCH, "historical_d10_condition")
    return marking


def historical_fields(marking: HistoricalMarking) -> dict[str, object]:
    """The front matter fields the label is rendered from, and what they rest on."""
    condition = marking.d10_condition
    return {
        "historical_d10_condition": f"{condition.section}: {condition.item}",
        "historical_repealed_act": marking.repealed_act,
        "historical_repealed_on": marking.repealed_on.isoformat(),
        "historical_source": marking.supporting_source.ref,
        "historical_source_sha256": marking.supporting_source.sha256,
    }


def _names_the_repeal(marking: HistoricalMarking, text: str) -> bool:
    on = marking.repealed_on
    spoken = f"{on.day}. {_MONTHS[on.month - 1]} {on.year}"
    reference = marking.repealed_act.removeprefix("LOV-")
    return re.search(rf"\b{re.escape(reference)}\b", text) is not None and spoken in text


def _refused(check: str) -> ForarbeiderRefusedError:
    return ForarbeiderRefusedError(RefusalReason.NOT_PUBLISHABLE, check)
