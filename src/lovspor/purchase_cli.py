"""Buying vectors on the owner's word (ADR-0006 §7, #923).

The options of ``lovspor sync`` that open the guard, and ``lovspor ops embedding-estimate``,
which says what there is to buy. Their own module because :mod:`lovspor.cli` sits at its size
ratchet. The decorated command only calls :func:`estimate_impl` (decisions.md §9i).
"""

from pathlib import Path
from typing import Annotated

import typer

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

ApprovedTokensOption = Annotated[
    int | None,
    typer.Option(
        "--approve-reembed-tokens",
        min=1,
        max=MOST_APPROVED_TOKENS,
        help=(
            "Approve this run's purchase of vectors: it sends no more than so many input "
            "tokens, whatever share of the corpus they cover, and a larger workload is "
            "refused. 'lovspor ops embedding-estimate' gives the number."
        ),
    ),
]


def estimate_impl(corpus_path: Path) -> str:
    settings = Settings.from_env(lovverk_repo_path=corpus_path)
    return "\n".join(describe(estimate_purchase(settings)))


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
