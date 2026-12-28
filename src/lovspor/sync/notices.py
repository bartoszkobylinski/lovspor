"""What a finished sync tells the operator and the workflow that ran it.

Neither notice is a failure: the corpus is written. Each prints a warning and,
under GitHub Actions, sets the step output on which ``sync.yml`` files an issue.
"""

import typer

from lovspor.github_output import append_step_summary, set_output
from lovspor.sync.orchestrator import SyncReport
from lovspor.sync.vector_supply import WaitingVectors


def give_notices(report: SyncReport) -> None:
    """Every notice this sync has reason to give."""
    warn_schema_drift(report.unknown_archive_fields)
    warn_waiting_vectors(report.waiting_vectors)


def warn_schema_drift(fields: tuple[str, ...]) -> None:
    """Report unknown upstream fields. No-op when the schema matched."""
    if not fields:
        return
    joined = ", ".join(fields)
    typer.echo(
        f"WARNING: Lovdata /list returned unknown field(s): {joined}. "
        "Tolerated; update LovdataArchive to model them.",
        err=True,
    )
    set_output("schema_drift_fields", ",".join(fields))
    append_step_summary(
        f"### Lovdata schema drift\nUnknown `/list` field(s): `{joined}`. "
        "Tolerated by the sync; update `LovdataArchive`.",
    )


def warn_waiting_vectors(waiting: WaitingVectors) -> None:
    """Report documents published without vectors, and why. No-op when nothing was refused."""
    if waiting.reason is None:
        return
    said = (
        f"{waiting.documents} current document(s) have no vectors of their current text. "
        f"The text is published. {waiting.reason}"
    )
    typer.echo(f"WARNING: {said}", err=True)
    set_output("waiting_vectors", str(waiting.documents))
    set_output("waiting_vectors_reason", waiting.reason)
    append_step_summary(f"### Semantic search is waiting for vectors\n{said}")
