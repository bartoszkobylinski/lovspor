"""#1134 proposal: identity-only evidence for an act promulgated before 2001.

Owner ruling (#1134): an original Norsk Lovtidend promulgation scan may be used as identity
evidence for a pre-2001 act, the act's id and the title declared at promulgation, and nothing
else. Proposal and limits: ``docs/proposals/pre2001-identity-evidence.md``.

A record lives in ``identity_evidence/`` beside this module. It pins the page's bytes (URL,
retrieval time, size, sha256), the issue, the printed page, the transcription, the rights
metadata as observed, and a continuity section: every amender from promulgation through the
year before the pinned Lovtidend archive begins, each with its verdict on the act's title.

The engine reads one only to bind the short title of an amended pre-2001 act for the strict D6
title check (``scopes.bind_names``), and only when all of these hold (fail closed):

- the record validates (every digest present, scope ``identity-only``, the title declaring the
  short title the record states);
- a named human reviewer has reviewed it (``review.status`` ``reviewed``); the checks of the
  session that assembled it are not a review, so a record stays ``unreviewed`` until then;
- no amender in the record changes the title, and its continuity starts at promulgation and
  reaches the first year of the pinned Lovtidend archive, with no gap;
- no pinned amender changes the title (the existing ``titles.retitled_acts`` check); and
- the decision date is inside that coverage (promulgation through the pinned archive's horizon).

Otherwise the act keeps the title ``titles.title_of`` gave it, byte for byte, so an unreviewed
record changes no replay output. A record never sets a baseline, provision text, a commencement
or amendment date, a version, or anything written into lovverk or served over MCP.
"""

import hashlib
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import ConfigDict, Field, StringConstraints, ValidationError, model_validator

from lovspor.legaltime.document import Frozen
from lovspor.legaltime.errors import LegalTimeError
from lovspor.legaltime.scopes import short_title
from lovspor.legaltime.titles import NO_MEMBER, IdentityProvenance, ShortTitle

RECORDS = Path(__file__).with_name("identity_evidence")
SCOPE = "identity-only"
FIRST_PINNED_YEAR = 2001  # titles.py: no act before 2001 has a pinned Lovtidend member
_LOV_ID = re.compile(r"LOV-(\d{4})-(\d{2})-(\d{2})-(\d+)")

Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
Text = Annotated[str, StringConstraints(min_length=1)]

UNREVIEWED = "the identity record has not been reviewed by a named human reviewer"
RECORD_RETITLES = "an amender in the identity record changes the act's title"
GAP = "the identity record's continuity does not reach the pinned Lovtidend archive"
OUTSIDE = "the decision date is outside the continuity coverage"


class IdentityEvidenceError(LegalTimeError):
    """An identity record that does not validate: it binds nothing."""


class _Strict(Frozen):
    model_config = ConfigDict(frozen=True, extra="forbid", populate_by_name=True)


class Pinned(_Strict):
    """Bytes as retrieved: where from, when (UTC), how many, and their sha256."""

    url: Text
    retrieved_at: datetime
    bytes: int = Field(gt=0)
    sha256: Sha256


class Masthead(_Strict):
    """The issue's first page, which carries the issue number and date."""

    page_id: Text
    printed_page: int = Field(gt=0)
    reads: Text
    url: Text
    bytes: int = Field(gt=0)
    sha256: Sha256
    held_copy_mtime: datetime
    note: Text


class Source(_Strict):
    publication: Literal["Norsk Lovtidend Avd. I"]
    year: int
    issue: int = Field(gt=0)
    issue_date: date
    printed_page: int = Field(gt=0)
    nb_item: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]
    urn: Text
    page_id: Text
    manifest: Text
    image: Pinned
    image_rechecks: tuple[Pinned, ...] = ()
    image_note: Text
    masthead: Masthead
    alto: Pinned


class Title(_Strict):
    """The title as printed at promulgation and the one rule it is compared by."""

    verbatim: Text
    short_title_printed: Text
    short_title: Text
    comparison_rule: Literal["scopes.short_title: the parenthesised name, lower-cased"]
    capitalisation_note: Text

    @model_validator(mode="after")
    def _declares(self) -> Self:
        if short_title(self.verbatim) != self.short_title:
            raise ValueError("the verbatim title does not declare the recorded short title")
        if self.short_title_printed.lower() != self.short_title:
            raise ValueError("the printed short title does not normalise to the short title")
        return self


class Transcription(_Strict):
    text: Text
    method: Text
    checked_by: Text


class AccessInfo(_Strict):
    """NB's ``accessInfo`` as observed, field for field."""

    access_allowed_from: Literal["EVERYWHERE"] = Field(alias="accessAllowedFrom")
    access_info_last_modified: datetime = Field(alias="accessInfoLastModified")
    actions: tuple[str, ...]
    is_digital: bool = Field(alias="isDigital")
    is_public_domain: Literal[True] = Field(alias="isPublicDomain")
    license: Literal["publicdomain"]
    viewability: Literal["ALL"]


class Rights(_Strict):
    item: Pinned
    first_retrieved_at: datetime
    access_info: AccessInfo
    manifest_license: Text
    manifest_attribution: Text
    statutory_text: Text
    nb_api_terms: Text
    database_right: Text


class Corroboration(_Strict):
    kind: Literal["besl-o"]
    ref: Text
    reads: Text
    pinned: Pinned
    reuse_terms: Text


class Amender(_Strict):
    """One amending law and what its primary text says about the act's title."""

    law: Annotated[str, StringConstraints(pattern=_LOV_ID.pattern)]
    source_kind: Literal["lovtidend-page", "besl-o"]
    locator: Text
    urn: Text
    verdict: Literal["no-retitle", "retitles"]
    finding: Text
    note: str | None = None


class Continuity(_Strict):
    covers_from: date = Field(alias="from")
    through: date
    method: Text
    completeness: Text
    amenders: tuple[Amender, ...]

    @model_validator(mode="after")
    def _inside(self) -> Self:
        for amender in self.amenders:
            if not self.covers_from < enacted(amender.law) <= self.through:
                raise ValueError(f"{amender.law} is outside the continuity span")
        return self


class Review(_Strict):
    status: Literal["unreviewed", "reviewed"]
    reviewer: str | None
    reviewed_at: date | None
    note: Text

    @model_validator(mode="after")
    def _named(self) -> Self:
        named = bool(self.reviewer and self.reviewer.strip()) and self.reviewed_at is not None
        empty = self.reviewer is None and self.reviewed_at is None
        if not (named if self.status == "reviewed" else empty):
            raise ValueError("a review names its reviewer and date, and only a review does")
        return self


class IdentityRecord(_Strict):
    schema_version: Literal["lovspor-pre2001-identity-1"] = Field(alias="schema")
    lov_id: Annotated[str, StringConstraints(pattern=_LOV_ID.pattern)]
    act: Text
    scope: Literal["identity-only"]
    via: Literal["manual-unverified"]
    owner_ruling: Text
    promulgated: date
    title: Title
    source: Source
    transcription: Transcription
    rights: Rights
    corroboration: tuple[Corroboration, ...] = ()
    continuity: Continuity
    review: Review
    not_authorised: tuple[Text, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _one_act(self) -> Self:
        if act_of(self.lov_id) != self.act or enacted(self.lov_id) != self.promulgated:
            raise ValueError("lov_id, act and promulgation date disagree")
        if self.promulgated.year >= FIRST_PINNED_YEAR:
            raise ValueError("an act from 2001 on has a pinned Lovtidend enacting member")
        if self.continuity.covers_from != self.promulgated:
            raise ValueError("continuity does not start at promulgation")
        return self


class PinnedSpan(Frozen):
    """The pinned Lovtidend archive's reach: its first law's publication and its horizon."""

    first: date
    horizon: date


def enacted(lov_id: str) -> date:
    match = _LOV_ID.fullmatch(lov_id)
    if match is None:
        raise ValueError(f"not a LOV id: {lov_id!r}")
    year, month, day, _ = match.groups()
    return date(int(year), int(month), int(day))


def act_of(lov_id: str) -> str:
    """``LOV-1981-05-22-25`` → ``lov/1981-05-22-25``."""
    return "lov/" + lov_id.removeprefix("LOV-")


def record_path(act: str, directory: Path | None = None) -> Path:
    return (directory or RECORDS) / f"{act.replace('lov/', 'LOV-', 1)}.json"


def parse_record(body: bytes, name: str) -> IdentityRecord:
    """The record in ``body``; any record that does not validate is refused."""
    try:
        return IdentityRecord.model_validate_json(body)
    except ValidationError as exc:
        raise IdentityEvidenceError(f"identity record {name} refused: {exc}") from exc


def load_record(path: Path) -> IdentityRecord:
    try:
        body = path.read_bytes()
    except OSError as exc:
        raise IdentityEvidenceError(f"identity record {path.name} unreadable: {exc}") from exc
    return parse_record(body, path.name)


def refusal(record: IdentityRecord, decision: date, span: PinnedSpan) -> str | None:
    """Why the record cannot bind the act's short title at ``decision``; None when it can."""
    if record.review.status != "reviewed":
        return UNREVIEWED
    if any(a.verdict == "retitles" for a in record.continuity.amenders):
        return RECORD_RETITLES
    pinned_from = date(span.first.year, 1, 1)
    reaches = record.continuity.through >= pinned_from - timedelta(days=1)
    if span.first.year > FIRST_PINNED_YEAR or not reaches:
        return GAP
    if not record.promulgated <= decision <= span.horizon:
        return OUTSIDE
    return None


def bound_name(
    title: ShortTitle, record: IdentityRecord, retitled: list[str], span: PinnedSpan | None
) -> str | None:
    """The short title a reviewed record binds for ``title``'s act, or None.

    The static title map serves every decision of the pinned evidence, each published by the
    archive's horizon, so the record is checked at the horizon: the latest decision date.
    """
    if title.refusal != NO_MEMBER or title.act != record.act or retitled or span is None:
        return None
    return record.title.short_title if refusal(record, span.horizon, span) is None else None


def with_identity(
    title: ShortTitle, retitled: list[str], span: PinnedSpan | None, directory: Path | None = None
) -> ShortTitle:
    """``title``, or a reviewed identity record's title for an act with no pinned member.

    Unless the record binds, ``title`` comes back unchanged: an unreviewed record changes no
    replay output.
    """
    path = record_path(title.act, directory)
    if title.refusal != NO_MEMBER or not path.is_file():
        return title
    body = path.read_bytes()
    record = parse_record(body, path.name)
    name = bound_name(title, record, retitled, span)
    if name is None:
        return title
    provenance = IdentityProvenance(
        record=path.name, record_sha256=hashlib.sha256(body).hexdigest(),
        reviewer=record.review.reviewer or "",
    )  # fmt: skip
    return ShortTitle(act=title.act, name=name, identity=provenance)
