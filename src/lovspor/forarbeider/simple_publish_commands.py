"""``lovspor ops forarbeider-publish``: one staged document into a lovverk checkout (#1311).

The simple publication path (``docs/decisions.md`` §22). It reads one staged
document directory:

- ``manifest.json``: the version manifest v3, canonical bytes;
- ``policy.json``: the FC7 v2 policy, canonical bytes;
- ``decision.json``: the FC7 v2 decision, canonical bytes;
- ``pages/``: every raw source the manifest names (chapter pages, landing
  page, captures), each a private regular file; names do not matter, each is
  keyed by the sha256 of its bytes;
- optionally ``historical.json`` (the historical marking, canonical bytes)
  with ``historical-source``, the source it rests on; one without the other
  is refused (:mod:`lovspor.forarbeider.simple_historical`);
- optionally, for an Innst. L, ``linking/`` with the stored API bodies its
  link is read from (#1373): ``linking/cases/`` (``sak``), ``linking/votes/``
  (``voteringer``) and ``linking/lovvedtak/`` (the Lovvedtak documents), each
  file private and regular; a missing folder holds none. Without ``linking/``
  the Innst. is published with adoption ``ikke fastslått``;
- optionally ``privacy-clearance.json`` with its signature
  ``privacy-clearance.json.sig``: the owner's signed privacy clearance of this
  version's hits (#1373, :mod:`lovspor.forarbeider.privacy_clearance`),
  verified against the same trust root at the same time as the D10 record.
  Without it, any privacy hit refuses.

It checks them (:mod:`lovspor.forarbeider.simple_publish`), renders the
document and writes exactly one file, ``forarbeider/documents/<document_id>.md``,
into the checkout. The D10 legal assessment is the signed A3 record
(``--d10-record``, signature beside it as ``<record>.sig``), with any
revocation records (``--d10-revocation``), verified against the engine's own
trust root (:mod:`lovspor.forarbeider.simple_d10`). It never commits and
never pushes: it prints the git commands for the operator. A file whose
bytes are already there is not rewritten.
"""

import hashlib
import shlex
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer

from lovspor.atomic_io import atomic_write_bytes
from lovspor.forarbeider.commands import MAX_HTML_BYTES
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.innst_publication import LinkingInput
from lovspor.forarbeider.policy_authorization import SignedRecord
from lovspor.forarbeider.policy_trust import MAX_SIGNATURE_BYTES, load_trust_root
from lovspor.forarbeider.privacy_clearance import (
    ClearanceOffer,
    VerifiedClearance,
    verify_clearance,
)
from lovspor.forarbeider.simple_d10 import D10Offer, a3_verifier, record_digest
from lovspor.forarbeider.simple_publish import StagedDocument, check_publishable, render
from lovspor.forarbeider.staging import read_private
from lovspor.ops.commands import ops_app

DATASET = "forarbeider"
DOCUMENTS = "documents"
PAGES = "pages"
HISTORICAL = ("historical.json", "historical-source")
LINKING = "linking"
LINKING_FOLDERS = ("cases", "votes", "lovvedtak")
#: The owner's signed privacy clearance in a staged directory (#1373); ``.sig`` beside it.
PRIVACY_CLEARANCE = "privacy-clearance.json"
#: The sources an Innst. L's quotations are checked against (#1391), when staged.
QUOTATIONS = "quotations.json"
#: The Lovtidend announcements a statute quotation's announced wording is checked against.
ANNOUNCEMENTS = "announcements.json"
_PUBLISHED_MODE = 0o644
_MAX_PAGES = 512
#: Why the commands stop at a local commit; forarbeider/ is admitted to the route (#1315).
SEALED_MAIN = (
    "lovverk main carries a publication seal: land this commit through a pinned owner"
    " change (docs/owner-changes.md), which admits forarbeider/"
)


def read_staged(directory: Path) -> StagedDocument:
    """The staged records and every raw source under ``pages/``.

    Raises:
        ForarbeiderRefusedError: a file is missing, shared, too large or not a regular file.
    """
    manifest, policy, decision = (
        read_private(directory / name, MAX_HTML_BYTES)
        for name in ("manifest.json", "policy.json", "decision.json")
    )
    sources = staged_sources(directory)
    historical = _historical(directory)
    linking = staged_linking(directory / LINKING)
    quotations = staged_quotations(directory)
    return StagedDocument(
        manifest,
        policy,
        decision,
        sources,
        historical,
        linking,
        quotations,
        staged_announcements(directory),
    )


def staged_quotations(directory: Path) -> bytes | None:
    """The staged ``quotations.json`` (#1391); ``None`` when none was staged.

    Raises:
        ForarbeiderRefusedError: the file is shared, too large or not a regular file.
    """
    return _optional(directory / QUOTATIONS)


def staged_announcements(directory: Path) -> bytes | None:
    """The staged ``announcements.json`` (#1391 variant D); ``None`` when none was staged.

    Raises:
        ForarbeiderRefusedError: the file is shared, too large or not a regular file.
    """
    return _optional(directory / ANNOUNCEMENTS)


def _optional(path: Path) -> bytes | None:
    if not (path.exists() or path.is_symlink()):
        return None
    return read_private(path, MAX_HTML_BYTES)


def staged_sources(directory: Path) -> dict[str, bytes]:
    """Every raw source under ``directory/pages/``, keyed by the sha256 of its bytes.

    Raises:
        ForarbeiderRefusedError: a file shared, too large or not regular; too many files.
    """
    sources = [read_private(path, MAX_HTML_BYTES) for path in _pages(directory / PAGES)]
    return {hashlib.sha256(raw).hexdigest(): raw for raw in sources}


def staged_linking(directory: Path) -> LinkingInput | None:
    """The stored linking bodies, folder by folder; ``None`` when nothing was staged."""
    if not _staged_folder(directory):
        return None
    cases, votes, lovvedtak = (_bodies(directory / name) for name in LINKING_FOLDERS)
    return LinkingInput(cases, votes, lovvedtak)


def _bodies(directory: Path) -> tuple[bytes, ...]:
    if not _staged_folder(directory):
        return ()
    return tuple(read_private(path, MAX_HTML_BYTES) for path in _pages(directory))


def _staged_folder(directory: Path) -> bool:
    """Whether ``directory`` was staged; a symlink or a file in its place is refused."""
    if not (directory.exists() or directory.is_symlink()):
        return False
    if directory.is_symlink() or not directory.is_dir():
        raise ForarbeiderRefusedError(RefusalReason.INPUT_UNREADABLE, str(directory))
    return True


def _historical(directory: Path) -> tuple[bytes, bytes] | None:
    paths = [directory / name for name in HISTORICAL]
    if not any(path.exists() or path.is_symlink() for path in paths):
        return None
    marking, source = (read_private(path, MAX_HTML_BYTES) for path in paths)
    return marking, source


def _pages(directory: Path) -> list[Path]:
    try:
        found = sorted(directory.iterdir())
    except OSError as error:
        raise ForarbeiderRefusedError(RefusalReason.INPUT_UNREADABLE, str(directory)) from error
    if len(found) > _MAX_PAGES:
        raise ForarbeiderRefusedError(RefusalReason.INPUT_TOO_LARGE, str(directory))
    return found


def document_path(document_id: str) -> Path:
    """Where a document lives in lovverk, relative to the checkout."""
    return Path(DATASET) / DOCUMENTS / f"{document_id}.md"


def _require_checkout(lovverk: Path) -> None:
    """A lovverk checkout: a Git work tree with ``lover/``, and no symlink on the way in."""
    inside = (lovverk / DATASET, lovverk / DATASET / DOCUMENTS)
    looks = (lovverk / ".git").exists() and (lovverk / "lover").is_dir()
    if not looks or lovverk.is_symlink() or any(path.is_symlink() for path in inside):
        raise ForarbeiderRefusedError(RefusalReason.CHECKOUT_UNSAFE, str(lovverk))


def write_document(target: Path, payload: bytes) -> bool:
    """Write ``payload`` unless exactly these bytes are already there; whether it wrote."""
    if target.is_file() and not target.is_symlink() and target.read_bytes() == payload:
        return False
    try:
        atomic_write_bytes(target, payload, mode=_PUBLISHED_MODE)
    except OSError as error:
        raise ForarbeiderRefusedError(RefusalReason.OUTPUT_WRITE_FAILED, str(target)) from error
    return True


def operator_commands(lovverk: Path, relative: Path, subject: str) -> list[str]:
    """The exact git commands the operator runs; this tool runs none of them."""
    where = shlex.quote(str(lovverk))
    return [
        f"git -C {where} add -- {shlex.quote(relative.as_posix())}",
        f"git -C {where} commit -m {shlex.quote(subject)}",
    ]


def signed_record(path: Path) -> SignedRecord:
    """The record at ``path`` and its detached signature at ``<path>.sig``.

    Raises:
        ForarbeiderRefusedError: either file missing, shared, too large or not regular.
    """
    record = read_private(path, MAX_HTML_BYTES)
    signature = read_private(path.with_name(f"{path.name}.sig"), MAX_SIGNATURE_BYTES)
    return SignedRecord(record, signature)


def d10_offer(record: Path, revocations: list[Path], at: datetime) -> D10Offer:
    """The offer the command verifies: the engine's own trust root, checked at ``at``."""
    revoked = tuple(signed_record(path) for path in revocations)
    return D10Offer(signed_record(record), revoked, load_trust_root(), at)


def staged_clearance(staged: Path, offer: D10Offer) -> VerifiedClearance | None:
    """The staged privacy clearance, verified with the D10 record's root and time; ``None``
    when none is staged.

    Raises:
        ForarbeiderRefusedError: an unreadable record or signature, or one that does
            not verify (``privacy_clearance:<reason>``).
    """
    path = staged / PRIVACY_CLEARANCE
    if not (path.exists() or path.is_symlink()):
        return None
    return verify_clearance(ClearanceOffer(signed_record(path), offer.root, offer.at))


def publish_impl(staged: Path, lovverk: Path, offer: D10Offer) -> str:
    """Check, render and write one document; the report and the operator's commands.

    Raises:
        ForarbeiderRefusedError: any check failed; nothing was written.
    """
    _require_checkout(lovverk)
    verifier = a3_verifier(offer)
    cleared = staged_clearance(staged, offer)
    publishable = check_publishable(read_staged(staged), record_digest(offer), verifier, cleared)
    decision = publishable.decision
    relative = document_path(decision.document_id)
    written = write_document(lovverk / relative, render(publishable))
    subject = f"forarbeider: publish {decision.document_id} {decision.version_id[:12]}"
    report = f"{'wrote' if written else 'unchanged'} {relative.as_posix()}"
    commands = operator_commands(lovverk, relative, subject)
    return "\n".join([report, "next, by the operator:", *commands, SEALED_MAIN])


def publish_command(staged: Path, d10: tuple[Path, list[Path]], lovverk: Path) -> str:
    """The command's body: the offer read from disk, checked now (UTC)."""
    record, revocations = d10
    return publish_impl(staged, lovverk, d10_offer(record, revocations, datetime.now(UTC)))


@ops_app.command("forarbeider-publish")
def forarbeider_publish(
    staged: Annotated[
        Path, typer.Option("--staged", help="The staged document directory.", readable=False)
    ],
    d10_record: Annotated[
        Path,
        typer.Option(
            "--d10-record",
            help="The owner-signed D10 legal assessment; its signature is <record>.sig.",
            readable=False,
        ),
    ],
    lovverk: Annotated[
        Path, typer.Option("--lovverk", help="The lovverk checkout to write into.", readable=False)
    ],
    d10_revocation: Annotated[
        list[Path] | None,
        typer.Option(
            "--d10-revocation",
            help="A signed revocation record (signature <record>.sig); repeatable.",
            readable=False,
        ),
    ] = None,
) -> None:
    """Publish one staged forarbeid into lovverk's forarbeider/ folder (#1311).

    Writes files only: no commit, no push. Exit 1 is a typed refusal, and
    nothing is written. The D10 record is verified against the engine's own
    trust root.
    """
    try:
        typer.echo(publish_command(staged, (d10_record, d10_revocation or []), lovverk))
    except ForarbeiderRefusedError as error:
        typer.echo(f"refused: {error}", err=True)
        raise typer.Exit(code=1) from error
