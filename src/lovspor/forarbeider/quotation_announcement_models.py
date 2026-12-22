"""Origin-only sources of a statute quotation: Norsk Lovtidend avd. I, 2001-2025 (#1391, variant D).

Rule :data:`~lovspor.forarbeider.quotation_models.QUOTATION_RULE`
(``verified-quotation/1``) admits a statute quotation when lovverk's version in
force on the signature date holds it. lovverk's history begins in 2026, so an
Innst. from before then is rarely covered. :data:`ORIGIN_RULE`
(``verified-quotation/2``, owner decisions 2026-12-22, D10 Innst. L Q2 rule 2)
is tried when rule 1 fails: the same reference and match standard, against
exactly one provision of exactly one announcement in the official archive,
the enacting act or one amending act, never pieced together from several.

- :class:`AnnouncedUnit` is one provision as one announcement prints it: the
  act it belongs to, its number, the announcement's role (``enacting`` or
  ``amending``) and refid, the archive member and its sha256, the day it was
  published and its text (its heading line, then each ledd);
- :class:`AnnouncementSources` is every such unit one Innst. L's quotations
  may be checked against, read from the one archive :data:`ARCHIVE_NAME`
  pinned by its sha256 and staged as ``announcements.json``. The current-year
  archive stays ``research_only`` (ADR-0019 R2) and is refused;
- :class:`AnnouncementProof` is what an admitted quotation carries: the rule,
  ``kind: statute_announcement``, the act and provision, the announcement and
  its role, the archive, member and unit digests, the reader's versions,
  ``valid_on: null``, ``in_force_claim: false`` and the source's attribution.

**An origin proof is never a proof of being in force.** It proves only that
the quoted words are, contiguously, the wording one announcement printed. It
carries identifiers and digests, never archive text, and no legal-time
reconstruction output (ADR-0020 Decisions 12 and 13). Publishing origin
proofs, Decision 3(a)'s text identity, is the owner decision of 2026-12-22,
to be recorded as ADR-0020 Addendum 4 (``docs/decisions.md`` §22).
"""

import re
from datetime import date
from typing import Annotated, Final, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from lovspor.forarbeider.corpus_models import _loaded
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.version_models import canonical_text

#: The origin-only quotation rule; a change to it is the D10 re-assessment trigger R5.
ORIGIN_RULE: Final = "verified-quotation/2"
#: The one archive the rule reads; the current year's is ``research_only`` (ADR-0019 R2).
ARCHIVE_NAME: Final = "lovtidend-avd1-2001-2025.tar.bz2"
#: The years whose announcements the archive may hold: a member of any other is refused.
YEARS: Final = range(2001, 2026)
#: This reading of the archive's members into units; a change to it is a new version.
READER_VERSION: Final = "quotation-announcements/1"

_Text = Annotated[str, Field(pattern=r"\S")]
_Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
_Section = Annotated[str, Field(pattern=r"^\d+(?:-\d+)?[a-zæøå]?$")]
_RefId = Annotated[str, Field(pattern=r"^lov/\d{4}-\d{2}-\d{2}-\d{1,4}$")]
_Member = Annotated[str, Field(pattern=r"^lti/\d{4}/[a-z0-9-]+\.xml$")]
_MEMBER_YEAR = re.compile(r"^lti/(\d{4})/")
Role = Literal["enacting", "amending"]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


def member_in_window(member: str) -> bool:
    """Whether an archive member's path names a year :data:`YEARS` holds."""
    found = _MEMBER_YEAR.match(member)
    return found is not None and int(found[1]) in YEARS


class AnnouncedUnit(_Frozen):
    """One provision as one announcement prints it."""

    act_ref_id: _RefId
    section: _Section
    role: Role
    announcement: _RefId
    member: _Member
    member_sha256: _Digest
    published_on: date
    text: _Text

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if not member_in_window(self.member):
            raise ValueError("a member outside the archive's years")
        if (self.role == "enacting") != (self.announcement == self.act_ref_id):
            raise ValueError("an enacting announcement is the act's own")
        return self


class AnnouncementSources(_Frozen):
    """Every announced unit the quotations of one Innst. L may be checked against."""

    record_type: Literal["forarbeider_announcement_sources"] = "forarbeider_announcement_sources"
    schema_version: Literal[1] = 1
    document_id: _Text
    archive: Literal["lovtidend-avd1-2001-2025.tar.bz2"] = ARCHIVE_NAME
    archive_sha256: _Digest
    index_version: _Text
    reader_version: Literal["quotation-announcements/1"] = READER_VERSION
    units: tuple[AnnouncedUnit, ...]

    @model_validator(mode="after")
    def _ordered_once(self) -> Self:
        keys = [_order(unit) for unit in self.units]
        if keys != sorted(set(keys)):
            raise ValueError("units are listed once each, in order")
        return self


def _order(unit: AnnouncedUnit) -> tuple[str, str, str, str]:
    return unit.act_ref_id, unit.section, unit.member, unit.text


class Attribution(_Frozen):
    """The source an origin proof's identifiers and digests are taken from (NLOD 2.0 § 4)."""

    source: Literal["Norsk Lovtidend avd. I"] = "Norsk Lovtidend avd. I"
    provider: Literal["Lovdata"] = "Lovdata"
    licence: Literal["NLOD 2.0"] = "NLOD 2.0"


class AnnouncementProof(_Frozen):
    """Why one quotation is admitted by origin only: the announcement and the unit compared."""

    rule: Literal["verified-quotation/2"] = ORIGIN_RULE
    kind: Literal["statute_announcement"] = "statute_announcement"
    source_document_id: _Text
    locator: _Text
    announcement: _RefId
    role: Role
    archive: Literal["lovtidend-avd1-2001-2025.tar.bz2"] = ARCHIVE_NAME
    archive_sha256: _Digest
    member: _Member
    member_sha256: _Digest
    index_version: _Text
    reader_version: Literal["quotation-announcements/1"] = READER_VERSION
    source_text_sha256: _Digest
    valid_on: None = None
    in_force_claim: Literal[False] = False
    match: Literal["full", "partial"]
    attribution: Attribution = Attribution()


def announcements_text(sources: AnnouncementSources) -> str:
    return canonical_text(sources)


def parse_announcements(raw: bytes) -> AnnouncementSources:
    """The record in ``raw``, which must be its canonical bytes and nothing more.

    Raises:
        ForarbeiderRefusedError: ``schema_invalid`` for anything else.
    """
    try:
        sources = AnnouncementSources.model_validate(_loaded(raw))
    except (ValidationError, ForarbeiderRefusedError) as error:
        raise ForarbeiderRefusedError(RefusalReason.SCHEMA_INVALID, "announcements") from error
    if announcements_text(sources).encode() != raw:
        raise ForarbeiderRefusedError(RefusalReason.SCHEMA_INVALID, "announcements")
    return sources
