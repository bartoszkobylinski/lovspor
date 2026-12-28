"""Buying vectors on the owner's word (ADR-0006 §7, #923).

The options of ``lovspor sync`` that open the guard, and ``lovspor ops embedding-estimate``,
which says what there is to buy. Their own module because :mod:`lovspor.cli` sits at its size
ratchet. The decorated command only calls :func:`estimate_impl` (decisions.md §9i).
"""

import os
import re
from pathlib import Path
from typing import Annotated

import typer

from lovspor.errors import CorpusStateError
from lovspor.ops.commands import ops_app
from lovspor.settings import Settings
from lovspor.sync.purchase_estimate import describe, estimate_purchase
from lovspor.sync.reembed_guard import MOST_APPROVED_TOKENS

AllowMassReembedOption = Annotated[
    bool,
    typer.Option(
        "--allow-mass-reembed",
        help=(
            "Authorize an embedding workload of any size, and a change of any share "
            "of the sources. By default a workload above the ADR-0006 guard is not "
            "bought: the text is published and the vectors wait. The scheduled "
            "workflow never passes this flag; it is a deliberate operator action. To "
            "approve a purchase and nothing else, use --approve-reembed-tokens."
        ),
    ),
]


def _approved_number(value: str) -> int:
    """The number as the owner read it: ``int`` would take ``1_0``, ``+10`` or digits of any
    script, which can look like other ones in the name of the run."""
    number = int(value) if re.fullmatch(r"[1-9][0-9]{0,7}", value) else 0
    if not 1 <= number <= MOST_APPROVED_TOKENS:
        raise typer.BadParameter(
            f"{value!r} is no number from 1 to {MOST_APPROVED_TOKENS}, digits only"
        )
    return number


ApprovedTokensOption = Annotated[
    int | None,
    typer.Option(
        "--approve-reembed-tokens",
        parser=_approved_number,
        metavar="NUMBER",
        help=(
            "Approve this run's purchase of vectors: it sends no more than so many input "
            "tokens, whatever share of the corpus they cover, and a larger workload is "
            "refused. 'lovspor ops embedding-estimate' gives the number."
        ),
    ),
]


def estimate_impl(corpus_path: Path) -> str:
    # An estimate downloads nothing, so it does not ask where downloads go.
    settings = Settings.from_env(lovverk_repo_path=corpus_path, data_dir=os.devnull)
    try:
        return "\n".join(describe(estimate_purchase(settings)))
    except CorpusStateError as unfit:
        typer.echo(f"error: {unfit}", err=True)
        raise typer.Exit(code=1) from unfit


@ops_app.command("embedding-estimate")
def embedding_estimate(
    corpus_path: Annotated[
        Path,
        typer.Option(
            "--corpus-path",
            envvar="LOVSPOR_OUTPUT_REPO_PATH",
            exists=True,
            file_okay=False,
            help="A clone of lovverk with its history.",
        ),
    ],
) -> None:
    """What the vectors the corpus waits for would cost, and the number that approves them.

    Sends nothing, writes nothing and needs no key.
    """
    typer.echo(estimate_impl(corpus_path))
