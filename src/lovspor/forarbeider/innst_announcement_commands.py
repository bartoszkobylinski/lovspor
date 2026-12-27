"""``lovspor ops forarbeider-innst-announcements``: stage the Lovtidend units a quotation names.

The supported operator path to ``announcements.json`` (#1391 variant D, owner
decisions 2026-12-22), so the file is never written by hand. It runs after
``forarbeider-innst-quotations`` and before ``forarbeider-decide``:

1. the staged manifest is rebuilt from the staged body and must be an Innst. L;
2. the acts are those the staged ``quotations.json`` resolves the names before
   the document's quotations to (each act's lovverk ``ref_id``), and the
   provisions those the paragraphs name, so act resolution is rule 1's;
3. :func:`~lovspor.forarbeider.quotation_announcements.gather_announcements`
   reads those acts' units from the pinned Lovtidend avd. I archive
   (2001-2025 only, by its sha256), through a private cache;
4. ``announcements.json`` is written, and the FC5 reading of the staged version
   with it is printed: verified spans by rule, the FC5 digest and the pairs the
   D10 request covers.

Offline. Nothing here signs, fetches, commits or publishes.
"""

import re
from pathlib import Path
from typing import Annotated

import typer

from lovspor.forarbeider.document_models import DocumentExtraction
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.innst_stage_commands import (
    private_directory,
    quotation_report,
    replace_private,
    run_reported,
    staged_innstilling,
)
from lovspor.forarbeider.quotation_announcement_models import announcements_text
from lovspor.forarbeider.quotation_announcements import (
    AnnouncementRequest,
    ArchivePin,
    gather_announcements,
)
from lovspor.forarbeider.quotation_corpus import wanted
from lovspor.forarbeider.quotation_models import QuotationSources
from lovspor.forarbeider.release_commands import forbidden_trees
from lovspor.forarbeider.simple_publish_commands import ANNOUNCEMENTS
from lovspor.forarbeider.span_assessment_innst import assess_innstilling_v2
from lovspor.forarbeider.staging import checked_directory, ensure_private_directory
from lovspor.forarbeider.version_manifest import innstilling_extraction
from lovspor.ops.commands import ops_app

_SHA256 = re.compile(r"[0-9a-f]{64}")


def announcements_impl(staged: Path, pin: ArchivePin, cache: Path) -> str:
    """Write ``announcements.json``; the FC5 reading it gives.

    Raises:
        ForarbeiderRefusedError: an unsafe target or cache, no staged quotation
            sources, a pin that is no sha256, or the refusals of the archive reader.
    """
    target = private_directory(staged)
    evidence = staged_innstilling(target)
    if evidence.quotations is None:
        raise ForarbeiderRefusedError(RefusalReason.INPUT_UNREADABLE, "stage quotations first")
    if _SHA256.fullmatch(pin.sha256) is None:
        raise ForarbeiderRefusedError(RefusalReason.SCHEMA_INVALID, "archive sha256")
    request = AnnouncementRequest(
        evidence.quotations.document_id,
        named_acts(evidence.quotations, innstilling_extraction(evidence)),
        pin,
        _private_cache(cache),
    )
    announced = gather_announcements(request)
    replace_private(target / ANNOUNCEMENTS, announcements_text(announced).encode())
    assessment = assess_innstilling_v2(staged_innstilling(target))
    return (
        f"announcements {assessment.document_id}: {len(announced.units)} units from "
        f"{announced.archive} {announced.archive_sha256}; {quotation_report(assessment)}"
    )


def named_acts(
    sources: QuotationSources, extraction: DocumentExtraction
) -> tuple[tuple[str, frozenset[str]], ...]:
    """Each named act's lovverk ``ref_id``, with every provision the paragraphs name."""
    asked = wanted(extraction)
    refs = {v.ref_id for v in sources.statutes if set(v.names) & asked.acts}
    return tuple((ref_id, asked.sections) for ref_id in sorted(refs))


def _private_cache(raw: Path) -> Path:
    path = checked_directory(raw, forbidden_trees())
    ensure_private_directory(path)
    return path


@ops_app.command("forarbeider-innst-announcements")
def forarbeider_innst_announcements(
    staged: Annotated[
        Path, typer.Option("--staged", help="The staged Innst. L directory.", readable=False)
    ],
    archive: Annotated[
        Path,
        typer.Option(
            "--archive", help="lovtidend-avd1-2001-2025.tar.bz2, read only.", readable=False
        ),
    ],
    archive_sha256: Annotated[
        str, typer.Option("--archive-sha256", help="The sha256 the archive is pinned to.")
    ],
    cache: Annotated[Path, typer.Option("--cache", help="A private cache directory, outside Git.")],
) -> None:
    """Stage the Lovtidend announcements a statute quotation's wording is checked against.

    #1391 variant D, rule verified-quotation/2: origin only, never a proof of being in
    force. Offline; run after forarbeider-innst-quotations, before forarbeider-decide.
    """
    run_reported(lambda: announcements_impl(staged, ArchivePin(archive, archive_sha256), cache))
