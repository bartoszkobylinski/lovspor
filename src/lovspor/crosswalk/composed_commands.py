"""``lovspor ops crosswalk compose`` and ``... composed``: inputs of several captures (E19.01).

``import-lagting`` brings a private Lagting capture into a new capture offline.
``compose`` writes one 2.0.0-rc input from verified parts. ``composed`` runs the
existing check, gate and manifest against such an input: its options name the
composition and each part's capture (and the baseline it keeps), its commands are
the single-capture ones. The single-capture commands are unchanged.
"""

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

import typer

from lovspor.crosswalk.commands import (
    MAX_PREVIOUS_BYTES,
    _Input,
    check_impl,
    crosswalk_app,
    manifest_impl,
    read_bounded,
    read_previous,
    release_candidate_impl,
    write_once,
)
from lovspor.crosswalk.compose import Part, compose, render_composition
from lovspor.crosswalk.composition import Captures, DecisionKind, load_captures
from lovspor.crosswalk.errors import CrosswalkContractError, CrosswalkError
from lovspor.crosswalk.lagting_import import import_lagting
from lovspor.errors import LovsporError

UNIFIED_FILE = "unified-input.jsonl"
COMPOSITION_FILE = "composition.json"
REPORT_FILE = "compose-report.json"
MAX_COMPOSITION_BYTES = 64 * 1024 * 1024
_KINDS: dict[str, DecisionKind] = {"lovvedtak": "lovvedtak", "besl_o": "besl_o"}

_Baseline = Annotated[
    Path | None,
    typer.Option("--baseline", help="The deployed 1.0.0-rc release whose links must be kept."),
]


def _fail(error: LovsporError) -> typer.Exit:
    problems = error.problems if isinstance(error, CrosswalkContractError) else [error]
    for problem in problems:
        prefix = "problem" if isinstance(error, CrosswalkContractError) else "refused"
        typer.echo(f"{prefix}: {problem}", err=True)
    return typer.Exit(code=1)


def part_spec(spec: str, cache: Path) -> Part:
    """``KINDS=FILE``: the decision kinds a part contributes (comma list), then its build."""
    kinds, sep, name = spec.partition("=")
    names = [k.strip() for k in kinds.split(",")]
    if not sep or not name or any(k not in _KINDS for k in names):
        raise CrosswalkError(f"--part is KINDS=FILE, KINDS a comma list of {', '.join(_KINDS)}")
    data = read_bounded(Path(name), MAX_PREVIOUS_BYTES, "part")
    return Part(data, cache, tuple(_KINDS[k] for k in names))


def compose_impl(specs: list[str], caches: list[Path], baseline: Path | None, out: Path) -> str:
    """The unified input, its composition and the report, written once into ``out``."""
    if not specs or len(specs) != len(caches):
        raise CrosswalkError("give one --part-cache per --part, in the same order")
    parts = [part_spec(spec, cache) for spec, cache in zip(specs, caches, strict=True)]
    composed = compose(parts, read_previous(baseline))
    targets = [out / name for name in (UNIFIED_FILE, COMPOSITION_FILE, REPORT_FILE)]
    if any(os.path.lexists(path) for path in targets):
        raise CrosswalkError(f"refusing to overwrite a composition in {out}")
    report = json.dumps(composed.report, indent=2, sort_keys=True) + "\n"
    blobs = (composed.data, render_composition(composed.composition), report.encode())
    for path, blob in zip(targets, blobs, strict=True):
        write_once(path, blob)
    return report.rstrip("\n")


@crosswalk_app.command("compose")
def compose_command(
    part: Annotated[
        list[str], typer.Option("--part", help="KINDS=FILE: a fresh 2.0.0-rc build, per part.")
    ],
    part_cache: Annotated[
        list[Path], typer.Option("--part-cache", help="The capture each part was built from.")
    ],
    output_dir: Annotated[
        Path, typer.Option("--output-dir", help="An existing directory outside every checkout.")
    ],
    baseline: _Baseline = None,
) -> None:
    """Offline: one 2.0.0-rc input from verified parts; refuses any conflict or lost link."""
    try:
        typer.echo(compose_impl(part, part_cache, baseline, output_dir))
    except LovsporError as error:
        raise _fail(error) from error


@crosswalk_app.command("import-lagting")
def import_lagting_command(
    base: Annotated[Path, typer.Option("--base", help="An existing capture; only read.")],
    lagting: Annotated[
        Path, typer.Option("--lagting", help="Lagting bodies and capture-manifest.jsonl.")
    ],
    cache: Annotated[Path, typer.Option("--cache", help="A new, empty capture directory.")],
) -> None:
    """Offline (ADR-0032): a new capture, the base plus verified Lagting agendas; no fetch."""
    try:
        manifest = import_lagting(base, lagting, cache)
        bodies = manifest["lagting_import"]["bodies"]
        typer.echo(f"imported {bodies} Lagting bodies into {cache}")
    except LovsporError as error:
        raise _fail(error) from error


composed_app = typer.Typer(
    name="composed",
    help="Check, gate or describe a composed 2.0.0-rc input against its parts' captures.",
    no_args_is_help=True,
)
crosswalk_app.add_typer(composed_app)


@dataclass(frozen=True)
class _Scope:
    composition: Path
    caches: tuple[Path, ...]
    baseline: Path | None

    def captures(self) -> Captures:
        raw = read_bounded(self.composition, MAX_COMPOSITION_BYTES, "composition")
        return load_captures(raw, list(self.caches), read_previous(self.baseline))


@composed_app.callback()
def composed_scope(
    ctx: typer.Context,
    composition: Annotated[Path, typer.Option("--composition", help="The composition.json.")],
    part_cache: Annotated[
        list[Path], typer.Option("--part-cache", help="Each part's capture, in its order.")
    ],
    baseline: _Baseline = None,
) -> None:
    """The composition and its captures; every act is re-verified against its own part."""
    ctx.obj = _Scope(composition, tuple(part_cache), baseline)


@composed_app.command("check")
def composed_check(
    ctx: typer.Context,
    data: _Input,
    strict: Annotated[
        bool, typer.Option("--strict", help="Also fail on any act not reproduced.")
    ] = False,
) -> None:
    """Fail closed: contract, canonical form, provenance per part, the baseline's links."""
    try:
        typer.echo(check_impl(data, None, ctx.obj.captures(), strict))
    except LovsporError as error:
        raise _fail(error) from error


@composed_app.command("release-candidate")
def composed_release_candidate(
    ctx: typer.Context,
    data: _Input,
    approval: Annotated[
        Path, typer.Option("--approval", help="The owner's approval, signed in <file>.sig.")
    ],
    output: Annotated[Path, typer.Option("--output", help="New JSONL file; never overwritten.")],
) -> None:
    """Explicit gate: promote eligible records under the owner's approval of these bytes."""
    try:
        typer.echo(release_candidate_impl(data, approval, ctx.obj.captures(), output))
    except LovsporError as error:
        raise _fail(error) from error


@composed_app.command("manifest")
def composed_manifest(
    ctx: typer.Context,
    data: _Input,
    output: Annotated[Path, typer.Option("--output", help="New manifest; never overwritten.")],
    proof: Annotated[
        Path | None,
        typer.Option("--approval-proof", help="approval.json, its .sig, approved-input.jsonl."),
    ] = None,
) -> None:
    """The manifest_version 2 manifest of a composed input, derived only from its bytes."""
    try:
        typer.echo(manifest_impl(data, output, ctx.obj.captures(), proof))
    except LovsporError as error:
        raise _fail(error) from error
