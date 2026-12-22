"""Read an act's announced provisions from the pinned Lovtidend archive, read-only (#1391, D).

The one module of the package that reads legal time (ADR-0020), and only its
archive index, member reader and document parser
(:func:`~lovspor.legaltime.archive.index_archive`,
:func:`~lovspor.legaltime.archive.read_members`, :mod:`lovspor.legaltime.document`).
It runs no replay, composes no text, and changes nothing in legal time: a unit
is one provision exactly as one announcement prints it.

For one act's refid it takes, from :data:`ARCHIVE_NAME` only:

- **enacting**: every law member whose own refid is the act's; each of its
  provisions (``legalArticle``), a provision being the act's own;
- **amending**: every law member whose header lists that act, and no other,
  under ``Endrer``; each whole provision it prints for the act
  (``futureLegalArticle``, "§ 18 skal lyde:"). A member amending several acts
  is never read for a unit: which act a payload belongs to would be a guess.

A provision is taken only when its number reads as one (``§ 18``, ``§ 1-1``,
``§ 18 a``) and the ledd reader holds all of its text (``unread == 0``,
#1207), so no unit is ever a contiguous text with a hole in it. Its text is its
heading line ("§ 18. (annet uttak ...)") and each ledd, one per line.

The archive must be :data:`ARCHIVE_NAME` with the sha256 the operator pins, and
every member it holds must be of 2001 to 2025: the current-year archive stays
``research_only`` (ADR-0019 R2) and is refused, as is a pin that does not match.

Units are cached per act in a private directory, keyed by the archive's
sha256, legal time's ``INDEX_VERSION`` and :data:`READER_VERSION`, so a cache
entry never answers for another archive, index or reader. Derived law text is
kept only there and in the staged directory, never in git.
"""

import json
import re
from collections.abc import Iterable, Iterator
from datetime import date
from pathlib import Path
from typing import NamedTuple

from pydantic import TypeAdapter, ValidationError

from lovspor.atomic_io import atomic_write_bytes
from lovspor.errors import LovsporError
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.quotation_announcement_models import (
    ARCHIVE_NAME,
    READER_VERSION,
    AnnouncedUnit,
    AnnouncementSources,
    Role,
    member_in_window,
)
from lovspor.legaltime.archive import (
    ArchiveIndex,
    MemberRecord,
    file_sha256,
    index_archive,
    read_members,
)
from lovspor.legaltime.document import Document, Provision

_UNITS = TypeAdapter(tuple[AnnouncedUnit, ...])
_LAW = "lov/"
_SECTION = re.compile(r"\d+(?:-\d+)?[a-zæøå]?")


class ArchivePin(NamedTuple):
    """The archive the operator names and the sha256 they pin it to."""

    archive: Path
    sha256: str


class AnnouncementRequest(NamedTuple):
    """One Innst. L's announcement request: its id, the acts and provisions, the pin, the cache."""

    document_id: str
    wanted: tuple[tuple[str, frozenset[str]], ...]
    pin: ArchivePin
    cache: Path


def gather_announcements(request: AnnouncementRequest) -> AnnouncementSources:
    """Every unit of the wanted acts' wanted provisions in the pinned archive.

    Raises:
        ForarbeiderRefusedError: ``input_unreadable`` for another archive, one holding
            a member outside 2001-2025 or one legal time cannot read;
            ``conflicting_identity`` for an archive whose sha256 is not the pin.
    """
    index = pinned_index(request.pin, request.cache)
    units = [
        unit
        for ref_id, sections in sorted(request.wanted, key=lambda item: item[0])
        for unit in act_units(request.pin.archive, index, ref_id, request.cache)
        if unit.section in sections
    ]
    return AnnouncementSources(
        document_id=request.document_id,
        archive_sha256=index.sha256,
        index_version=index.index_version,
        units=tuple(sorted(set(units), key=_order)),
    )


def pinned_index(pin: ArchivePin, cache: Path) -> ArchiveIndex:
    """Legal time's index of the pinned archive, every member of 2001 to 2025.

    Raises:
        ForarbeiderRefusedError: see :func:`gather_announcements`.
    """
    if pin.archive.name != ARCHIVE_NAME:
        raise _refused(RefusalReason.INPUT_UNREADABLE, f"announcements read {ARCHIVE_NAME} only")
    try:
        digest = file_sha256(pin.archive)
        index = index_archive(pin.archive, cache) if digest == pin.sha256 else None
    except (OSError, LovsporError) as error:
        raise _refused(RefusalReason.INPUT_UNREADABLE, pin.archive.name) from error
    if index is None or index.sha256 != pin.sha256:
        raise _refused(RefusalReason.CONFLICTING_IDENTITY, f"archive sha256 is not {pin.sha256}")
    outside = [m.name for m in index.members if not member_in_window(m.name)]
    if outside or index.skipped or index.others:
        raise _refused(RefusalReason.INPUT_UNREADABLE, "archive holds members outside 2001-2025")
    return index


def act_units(
    archive: Path, index: ArchiveIndex, ref_id: str, cache: Path
) -> tuple[AnnouncedUnit, ...]:
    """Every unit of one act in the archive, read once per archive, index and reader."""
    path = _cache_path(index, ref_id, cache)
    cached = _cached(path)
    if cached is not None:
        return cached
    records = {m.name: m for m in index.members if _role(m, ref_id) is not None}
    try:
        documents = read_members(archive, sorted(records))
    except LovsporError as error:
        raise _refused(RefusalReason.INPUT_UNREADABLE, archive.name) from error
    units = tuple(
        sorted(
            (u for name, doc in documents.items() for u in _units(doc, records[name], ref_id)),
            key=_order,
        )
    )
    _keep(path, units)
    return units


def _keep(path: Path, units: tuple[AnnouncedUnit, ...]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        atomic_write_bytes(path, _UNITS.dump_json(units), mode=0o600)
    except OSError as error:
        raise _refused(RefusalReason.OUTPUT_WRITE_FAILED, str(path)) from error


def _cache_path(index: ArchiveIndex, ref_id: str, cache: Path) -> Path:
    key = (index.sha256, index.index_version, READER_VERSION.replace("/", "-"))
    return cache.joinpath(*key, f"{ref_id.replace('/', '_')}.json")


def _cached(path: Path) -> tuple[AnnouncedUnit, ...] | None:
    try:
        return _UNITS.validate_json(path.read_bytes()) if path.is_file() else None
    except (OSError, ValidationError, json.JSONDecodeError):
        return None


def _role(record: MemberRecord, ref_id: str) -> Role | None:
    """The member's role for the act: its own law, a law amending it alone, or none."""
    if not record.refid.startswith(_LAW) or record.published_at is None:
        return None
    if record.refid == ref_id:
        return "enacting"
    return "amending" if record.changes_to_documents == (ref_id,) else None


def _units(document: Document, record: MemberRecord, ref_id: str) -> Iterator[AnnouncedUnit]:
    role = _role(record, ref_id)
    if role is None or record.published_at is None:
        return
    for provision in _provisions(document, role):
        section = _section(provision.label)
        if section is None or provision.unread or not provision.ledd:
            continue
        yield AnnouncedUnit(
            act_ref_id=ref_id,
            section=section,
            role=role,
            announcement=record.refid,
            member=record.name,
            member_sha256=document.sha256,
            published_on=date.fromisoformat(record.published_at[:10]),
            text=unit_text(provision),
        )


def _provisions(document: Document, role: Role) -> Iterable[Provision]:
    if role == "enacting":
        return document.provisions
    return (n.provision for part in document.parts for n in part.nodes if n.provision is not None)


def _section(label: str) -> str | None:
    """``§ 18`` as ``18``, ``§ 18 a`` as ``18a``; ``None`` for any other label."""
    compact = "".join(label.split())
    number = compact.removeprefix("§")
    return number if number != compact and _SECTION.fullmatch(number) else None


def unit_text(provision: Provision) -> str:
    """The heading line, ``§ 18. (heading)`` as lovverk writes it, then each ledd."""
    heading = f"{provision.label}. {provision.heading}" if provision.heading else provision.label
    return "\n".join([heading, *(ledd.text for ledd in provision.ledd)])


def _order(unit: AnnouncedUnit) -> tuple[str, str, str, str]:
    return unit.act_ref_id, unit.section, unit.member, unit.text


def _refused(reason: RefusalReason, detail: str) -> ForarbeiderRefusedError:
    return ForarbeiderRefusedError(reason, detail)
