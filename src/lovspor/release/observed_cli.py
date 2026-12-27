"""``lovspor release observed <id>``: may this release go live without the owner? (#1262)

``publish-release.sh`` asks between the build and the commit. A credential that
is present but expired or rejected, or a probe that could not reach the host,
still yields a successful build whose hosted facts read ``unobserved``; only
the release's own ``site/site-facts.json`` says so. Exit 0 when every hosted
fact is observed; exit 1 naming each gap otherwise.

Registered on the ``release`` command group here, and re-exported, so the
group's module stays within its size budget.
"""

from pathlib import Path
from typing import Annotated

import typer

from lovspor.release.commands import DEFAULT_RELEASES, release_app
from lovspor.release.envelope import is_release_id, release_dir
from lovspor.release.observed import observation_gaps

__all__ = ["observed_command", "release_app"]

EXIT_DEGRADED = 1


@release_app.command(name="observed")
def observed_command(
    content_id: Annotated[str, typer.Argument(help="The finalized release_content_id.")],
    releases: Annotated[
        Path,
        typer.Option("--releases", envvar="LOVSPOR_RELEASES_ROOT", help="The releases root."),
    ] = DEFAULT_RELEASES,
) -> None:
    """Exit 0 only when every hosted fact of the release is observed (#1262)."""
    if not is_release_id(content_id):
        raise typer.BadParameter(f"not a release_content_id: {content_id}")
    gaps = observation_gaps(release_dir(releases, content_id))
    if gaps:
        for gap in gaps:
            typer.echo(f"degraded {content_id[:12]}: {gap}", err=True)
        raise typer.Exit(code=EXIT_DEGRADED)
    typer.echo(f"fully observed {content_id[:12]}")
