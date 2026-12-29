"""``lovspor fetch-corpus``: clone or update the local lovverk corpus.

A module of its own so that the command can also be started alone, as
``python -m lovspor.corpus_fetch_cli`` with the same options. The whole program
imports the MCP server and the site tooling first: on the hosted server that
start alone took 5 s of processor time and 141 MB, this one 0.5 s and 37 MB
(2026-12-29). The server's hourly refresh starts it this way
(``deploy/digitalocean/lovspor-fetch-corpus.service``).
"""

from pathlib import Path
from typing import Annotated

import typer

from lovspor.corpus_fetch import default_corpus_path, fetch_corpus
from lovspor.errors import LovsporError


def fetch_corpus_command(
    dest: Annotated[
        Path | None,
        typer.Option(
            "--dest",
            help="Where to clone/update the corpus (default: ~/.cache/lovverk).",
            envvar="LOVVERK_CORPUS_PATH",
        ),
    ] = None,
    full_history: Annotated[
        bool,
        typer.Option(
            "--full-history",
            help=(
                "Clone the complete git history (deepens an existing shallow "
                "clone in place). Required for full time-machine reach; the "
                "default shallow clone limits get_law_at/diff_law_versions "
                "to dates after the clone was made."
            ),
        ),
    ] = False,
    allowed_signers: Annotated[
        Path | None,
        typer.Option(
            "--allowed-signers",
            exists=True,
            dir_okay=False,
            help=(
                "Take a new revision only when a publication seal signed by a key in "
                "this OpenSSH allowed_signers file proves it (docs/publication-seal.md); "
                "otherwise fail and keep the revision already there."
            ),
        ),
    ] = None,
) -> None:
    """Clone or update the local lovverk corpus that ``lovspor mcp`` reads.

    First run shallow-clones the public corpus to ``--dest`` (or the default
    cache); later runs ask whether anything new is published and fast-forward
    only then. With no ``--dest`` and no
    ``LOVVERK_CORPUS_PATH``, ``lovspor mcp`` then finds it automatically — so
    the whole consumer flow is ``lovspor fetch-corpus`` then ``lovspor mcp``.
    Pass ``--full-history`` when the deployment exposes the time-machine
    tools; a shallow clone serves them only back to its own creation date.
    """
    try:
        result = fetch_corpus(
            dest or default_corpus_path(),
            full_history=full_history,
            allowed_signers=allowed_signers,
        )
    except LovsporError as exc:
        typer.echo(f"error: {' '.join(str(exc).split())}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(f"Corpus {result.action} at {result.path}.")


if __name__ == "__main__":  # pragma: no cover - its tests start it as a process of its own
    typer.run(fetch_corpus_command)
