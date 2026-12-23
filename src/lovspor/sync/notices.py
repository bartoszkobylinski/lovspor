"""What a finished sync tells the operator and the workflow that ran it.

A notice is not a failure: the corpus is written. It prints a warning and,
under GitHub Actions, sets the step output on which ``sync.yml`` files an issue.
"""

import typer

from lovspor.github_output import append_step_summary, set_output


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
