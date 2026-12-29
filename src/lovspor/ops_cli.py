"""``lovspor ops usage``: the hosted service's hourly usage report.

Registers ``usage`` on the one ``ops`` group from :mod:`lovspor.ops.commands`,
beside ``alert``, and re-exports that group for :mod:`lovspor.cli`. Its own
module because :mod:`lovspor.cli` sits at its size ratchet. The decorated command only calls
:func:`usage_impl`, so the body stays inside the mutation gate (#292: mutmut
skips decorated functions).
"""

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer

from lovspor import eli_commands as _eli_commands  # noqa: F401
from lovspor import owner_changes_cli as _owner_changes_cli  # noqa: F401
from lovspor.crosswalk import commands as _crosswalk_commands  # noqa: F401
from lovspor.crosswalk import composed_commands as _composed_commands  # noqa: F401
from lovspor.embeddings import cache_cli as _embedding_cache_cli  # noqa: F401
from lovspor.forarbeider import commands as _forarbeider_commands  # noqa: F401
from lovspor.forarbeider import edition_commands as _forarbeider_edition  # noqa: F401
from lovspor.forarbeider import (
    innst_announcement_commands as _forarbeider_innst_announce,  # noqa: F401
)
from lovspor.forarbeider import innst_stage_commands as _forarbeider_innst_stage  # noqa: F401
from lovspor.forarbeider import reader_cli as _forarbeider_reader  # noqa: F401
from lovspor.forarbeider import release_cli as _forarbeider_release  # noqa: F401
from lovspor.forarbeider import release_reader_cli as _forarbeider_release_read  # noqa: F401
from lovspor.forarbeider import review_commands as _forarbeider_review  # noqa: F401
from lovspor.forarbeider import simple_publish_commands as _forarbeider_publish  # noqa: F401
from lovspor.identity import apply_commands as _identity_apply  # noqa: F401
from lovspor.identity import commands as _identity_commands  # noqa: F401
from lovspor.identity import exceptions_commands as _identity_exceptions  # noqa: F401
from lovspor.legaltime import commands as _legaltime_commands  # noqa: F401
from lovspor.ops.commands import ops_app
from lovspor.regjeringen_fetch import commands as _regjeringen_fetch  # noqa: F401
from lovspor.stortinget_fetch import commands as _stortinget_fetch  # noqa: F401
from lovspor.usage_report import (
    UsageReportError,
    parse_usage,
    render_report,
    resolve_since,
    summarize,
)

__all__ = ["ops_app", "usage", "usage_impl"]


def _utc_now() -> datetime:
    return datetime.now(UTC)


def usage_impl(source: Path | None, since: str, utc_now: Callable[[], datetime]) -> str:
    """The usage report for journal text in ``source``, or on stdin when ``None``."""
    since_day = resolve_since(since, utc_now().date())
    if source is None:
        text = typer.get_text_stream("stdin").read()
    else:
        text = source.read_text(encoding="utf-8")
    parsed = parse_usage(text.splitlines())
    return render_report(summarize(parsed.hours, since_day), parsed.malformed)


@ops_app.command("usage")
def usage(
    source: Annotated[
        Path | None,
        typer.Argument(help="Journal text to read (default: stdin).", exists=True, dir_okay=False),
    ] = None,
    since: Annotated[
        str,
        typer.Option("--since", help="'today', 'all', or a UTC date like 2026-09-30."),
    ] = "all",
) -> None:
    """Summarize the hosted MCP's hourly usage lines (issue #479).

    Aggregate numbers only — calls, refusals by brake, latency and a count of
    distinct callers per hour; the lines carry no identifiers. On the droplet:
    journalctl -u lovspor-mcp -o cat | lovspor ops usage --since today
    """
    try:
        typer.echo(usage_impl(source, since, _utc_now))
    except UsageReportError as error:
        raise typer.BadParameter(str(error), param_hint="--since") from error
