"""What the source says about the start of an act, held against one day.

Lovdata's header states the start of an act in words ("I kraft fra"): a date, several
dates, ``Kongen bestemmer``, a budget year, a period. The manifest keeps the words
(``ManifestRecord.commencement_source``), and this module reads them.

It answers one question: has the start that the source states been reached on a day the
caller names? It never says that a provision is valid law. An act whose start has been
reached can hold provisions that were repealed or that start later. The words seldom name
them, and words that do (``2001-03-01, 2001-07-01 (§ 8-1)``) are quoted and not evaluated.
So every object says what it is about and which questions it leaves open
(:class:`CommencementScope`), and the statuses are those of an amendment event
(``CommencementStatus``, ADR-0012 point 4) and one more, because an act can start in parts.

The grammar is strict: a comma-separated list of ISO dates, of periods between two of
them, and of the phrases that leave the start open. Anything else is served as it stands
and is ``indeterminate``: no date is guessed from it, and a text without a future date is
never by itself a reason for ``in_effect``. There is no clock here; the day is an argument.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict

from lovspor.temporal import CommencementStatus


class ActCommencementStatus(StrEnum):
    """Whether the start that the source states has been reached on the day.

    The words of :class:`~lovspor.temporal.CommencementStatus`, so that the key
    ``commencement_status`` has one vocabulary wherever it is served, and
    ``partly_in_effect``, which no single event can be.
    """

    IN_EFFECT = CommencementStatus.IN_EFFECT.value
    PARTLY_IN_EFFECT = "partly_in_effect"
    NOT_IN_EFFECT = CommencementStatus.NOT_IN_EFFECT.value
    INDETERMINATE = CommencementStatus.INDETERMINATE.value


class ActCommencementReason(StrEnum):
    """Why the status is not ``in_effect``."""

    DATE_AHEAD = "date_ahead"
    LEFT_OPEN_BY_SOURCE = "left_open_by_source"
    STATED_IN_WORDS = "stated_in_words"
    STATED_PERIOD_ENDED = "stated_period_ended"
    NOT_RECORDED = "not_recorded"


ActAsAWhole = Literal["act_as_a_whole"]
ACT_AS_A_WHOLE: ActAsAWhole = "act_as_a_whole"
"""What the words, the dates and the status are about. An object says it in ``about``. A hit
and the JSON twin of a page have no object, and say it in ``commencement_about``."""


class NotDetermined(StrEnum):
    """Questions that lie close to the start of an act and that it does not answer.

    ``legal_validity`` is that of the act and of each provision in it. No tool determines it,
    or whether an act applies to a case. ``docs/mcp.md`` says what answers the others.
    """

    PROVISION_COMMENCEMENT = "provision_commencement"
    LEGAL_VALIDITY = "legal_validity"
    PROVISION_IN_CORPUS = "provision_in_corpus"
    CITATION_VALIDITY = "citation_validity"
    APPLICABILITY = "applicability"


class CommencementScope(BaseModel):
    """What the object is about, in words a program can compare. The same in every answer."""

    model_config = ConfigDict(frozen=True)

    subject: ActAsAWhole = ACT_AS_A_WHOLE
    does_not_determine: tuple[NotDetermined, ...] = tuple(NotDetermined)


class StatedStart(BaseModel):
    """The source's words and the start dates in them, without an evaluation.

    ``dates`` keeps the order of the source. A period gives its first day; its last
    day stands in ``source_text``. It is empty when the words were not read.
    """

    model_config = ConfigDict(frozen=True)

    about: CommencementScope = CommencementScope()
    source_text: str
    dates: list[date]


class ActCommencement(BaseModel):
    """One evaluation of the words at ``evaluation_date``.

    ``status_reason`` holds one reason or two (a date ahead, and a part left open),
    and is ``None`` for ``in_effect``.
    """

    model_config = ConfigDict(frozen=True)

    about: CommencementScope = CommencementScope()
    source_text: str
    commencement_status: ActCommencementStatus
    status_reason: list[ActCommencementReason] | None
    dates: list[date]
    evaluation_date: date


@dataclass(frozen=True)
class _Words:
    """The words, as far as the grammar reads them."""

    starts: tuple[date, ...]
    ends: tuple[date, ...]
    left_open: bool


_DATE = r"([0-9]{4}-[0-9]{2}-[0-9]{2})"
_DATE_OR_PERIOD = re.compile(rf"{_DATE}(?: [-\u2013] {_DATE})?")
_NAME = r"[a-zæøå]+"
# "Kongen bestemmer", "dep. fastset", "Klima- og miljødepartementet bestemmer". A name of
# several other words is not taken: "med mindre Kongen bestemmer" says something else.
_LEFT_OPEN = re.compile(
    rf"(?:når |fra det tidspunkt )?(?:(?:{_NAME}- og )?{_NAME}\.?|statsministerens kontor)"
    r" (?:bestemmer|fastset|fastsetter)|ikkj?e i kraft",
    re.IGNORECASE,
)


def stated_start(source_text: str) -> StatedStart:
    """The words and their dates, for an answer that evaluates nothing."""
    words = _read(source_text)
    return StatedStart(source_text=source_text, dates=[] if words is None else list(words.starts))


def evaluate_act_commencement(source_text: str, evaluation_date: date) -> ActCommencement:
    """The words held against ``evaluation_date``. Total: never raises."""
    words = _read(source_text)
    status, reasons = _verdict(source_text, words, evaluation_date)
    return ActCommencement(
        source_text=source_text,
        commencement_status=status,
        status_reason=reasons or None,
        dates=[] if words is None else list(words.starts),
        evaluation_date=evaluation_date,
    )


def _verdict(
    source_text: str, words: _Words | None, day: date
) -> tuple[ActCommencementStatus, list[ActCommencementReason]]:
    if words is None:
        reason = (
            ActCommencementReason.STATED_IN_WORDS
            if source_text
            else ActCommencementReason.NOT_RECORDED
        )
        return ActCommencementStatus.INDETERMINATE, [reason]
    if any(end < day for end in words.ends):
        return ActCommencementStatus.INDETERMINATE, [ActCommencementReason.STATED_PERIOD_ENDED]
    reasons = []
    if any(start > day for start in words.starts):
        reasons.append(ActCommencementReason.DATE_AHEAD)
    if words.left_open:
        reasons.append(ActCommencementReason.LEFT_OPEN_BY_SOURCE)
    if not reasons:
        return ActCommencementStatus.IN_EFFECT, []
    if any(start <= day for start in words.starts):
        return ActCommencementStatus.PARTLY_IN_EFFECT, reasons
    return ActCommencementStatus.NOT_IN_EFFECT, reasons


def _read(source_text: str) -> _Words | None:
    """The words, or ``None`` when they are empty or one of them is not in the grammar."""
    starts: list[date] = []
    ends: list[date] = []
    left_open = False
    for item in _items(source_text):
        if _LEFT_OPEN.fullmatch(item):
            left_open = True
            continue
        days = _days(item)
        if days is None:
            return None
        starts.append(days[0])
        ends.extend(days[1:])
    if not starts and not left_open:
        return None
    return _Words(tuple(starts), tuple(ends), left_open)


def _items(source_text: str) -> Iterator[str]:
    """The parts between the commas. The source ends some lists with a comma or a full stop."""
    for part in source_text.removesuffix(".").split(","):
        if item := part.strip():
            yield item


def _days(item: str) -> tuple[date, ...] | None:
    """The day of a date, or the first and last day of a period; ``None`` for anything else."""
    match = _DATE_OR_PERIOD.fullmatch(item)
    if match is None:
        return None
    try:
        days = tuple(date.fromisoformat(text) for text in match.groups() if text)
    except ValueError:  # 2026-02-30 has the form of a date and is none
        return None
    return days if days[0] <= days[-1] else None


_FRONT_MATTER = re.compile(r"---\n.*?\n---\n\n?", re.DOTALL)

_HEADLINES: dict[str, str] = {
    ActCommencementStatus.NOT_IN_EFFECT: "the start that the source states has not been reached",
    ActCommencementStatus.PARTLY_IN_EFFECT: (
        "a part of the start that the source states has not been reached"
    ),
    ActCommencementReason.STATED_IN_WORDS: (
        "the source states the start in words that are not evaluated"
    ),
    ActCommencementReason.STATED_PERIOD_ENDED: "a period that the source states has ended",
}
"""What the notice says first, by status, and by reason where the status decides nothing.
No entry, no notice: the start has been reached, or the source states none to quote."""


def with_commencement_notice(markdown: str, commencement: ActCommencement) -> str:
    """``markdown`` with the notice between its front matter and its text, or unchanged.

    The notice stands before the text because it is about all of it: a reader of a long
    act may never reach its end.
    """
    codes = [commencement.commencement_status, *(commencement.status_reason or [])]
    headline = next((_HEADLINES[code] for code in codes if code in _HEADLINES), None)
    if headline is None:
        return markdown
    front_matter = _FRONT_MATTER.match(markdown)
    text_starts = 0 if front_matter is None else front_matter.end()
    notice = _render_notice(commencement, headline)
    return f"{markdown[:text_starts]}{notice}\n\n{markdown[text_starts:]}"


def _render_notice(commencement: ActCommencement, headline: str) -> str:
    """One block quotation. Deterministic: the evaluation day is part of the input."""
    reasons = ", ".join(f"`{reason}`" for reason in commencement.status_reason or [])
    return (
        f"> **Commencement notice (evaluated {commencement.evaluation_date.isoformat()}): "
        f"{headline}.** The source says («I kraft fra»): «{commencement.source_text}». "
        f"Status: `{commencement.commencement_status}` ({reasons}). "
        "The status is about the start of the act as a whole. It does not say whether a "
        "single provision has started, whether the act or a provision has been repealed or "
        "is valid, or whether the act applies to a case."
    )
