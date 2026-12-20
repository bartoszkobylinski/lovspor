"""``lovspor ops stortinget-fetch``: fetch an owner-named list of Stortinget XML (#1373).

The decorated command only calls :func:`fetch_impl`, so the body stays inside
the mutation gate (#292: mutmut skips decorated functions).
"""

from pathlib import Path
from typing import Annotated

import httpx
import typer

from lovspor.errors import StortingetFetchError
from lovspor.ops.commands import ops_app
from lovspor.stortinget_fetch.fetch import (
    MAX_URLS,
    FetchSettings,
    prepare_out,
    read_url_list,
    run_fetch,
)
from lovspor.stortinget_fetch.models import FetchRecord, FetchRun, all_fetched, run_file_name

DEFAULT_LIMIT = 50


def fetch_impl(
    urls: Path, out: Path, limit: int, settings: FetchSettings | None = None
) -> tuple[str, bool]:
    """Run the fetch and return the report and whether every URL was stored.

    Raises:
        StortingetFetchError: the list, the directory or robots.txt was refused.
    """
    listed = read_url_list(urls, limit)
    target = prepare_out(out)
    with httpx.Client() as client:
        run = run_fetch(client, listed, target, settings or FetchSettings())
    return _report(run, target), all_fetched(run)


def _report(run: FetchRun, out: Path) -> str:
    robots = run.robots
    moment = robots.retrieved_at.isoformat(timespec="seconds")
    digest = "absent" if robots.sha256 is None else robots.sha256[:12]
    lines = [f"robots_txt {robots.url} status {robots.status} at {moment} sha256 {digest}"]
    lines.extend(_line(record, out) for record in run.records)
    fetched = sum(record.sha256 is not None for record in run.records)
    lines.append(
        f"fetched {fetched} of {len(run.records)}; spacing {run.delay_seconds:g}s; "
        f"run {out / run_file_name(run.started_at)}"
    )
    return "\n".join(lines)


def _line(record: FetchRecord, out: Path) -> str:
    moment = record.retrieved_at.isoformat(timespec="seconds")
    status = "-" if record.status is None else str(record.status)
    line = f"{record.outcome} {record.url} status {status} at {moment}"
    if record.sha256 is None:
        return line
    return f"{line} size {record.size} file {out / f'{record.sha256}.xml'}"


@ops_app.command("stortinget-fetch")
def stortinget_fetch(
    urls: Annotated[
        Path,
        typer.Option(
            "--urls",
            help="A text file: one data.stortinget.no Innst. L, Lovvedtak, listing, sak or "
            "voteringer export URL per line.",
            readable=False,
        ),
    ],
    out: Annotated[
        Path,
        typer.Option("--out", help="Absolute owner-only directory outside every Git repository."),
    ],
    limit: Annotated[
        int,
        typer.Option("--max", min=1, max=MAX_URLS, help="Refuse a list longer than this."),
    ] = DEFAULT_LIMIT,
) -> None:
    """Fetch the listed data.stortinget.no XML exports into private staging (issue #1373).

    Only the URLs listed, robots.txt read live, at least 2 s between requests,
    a 403 or 429 stops the run, no redirect is followed, and only well-formed
    XML is stored. Exit 1 is a refusal with nothing fetched; exit 2 means some
    URLs were not stored.
    """
    try:
        report, complete = fetch_impl(urls, out, limit)
    except StortingetFetchError as error:
        typer.echo(f"refused: {error}", err=True)
        raise typer.Exit(code=1) from error
    typer.echo(report)
    if not complete:
        raise typer.Exit(code=2)
