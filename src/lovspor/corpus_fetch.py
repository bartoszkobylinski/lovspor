"""Fetch and refresh a local lovverk corpus clone for MCP consumers.

`lovspor mcp` reads a local clone of the lovverk corpus. This module gives
consumers a one-command way to obtain and update that clone, so they never
need to know the GitHub URL or manage git plumbing by hand. It mirrors the
subprocess-git safety posture of ``sync/git_commit.py``: every git call uses
list arguments (never a shell string), so shell injection is structurally
impossible and ``shell=True`` never appears.

An existing clone is refreshed by asking the remote first what it publishes: one
``ls-remote``, and nothing new ends the run there, with nothing downloaded and
nothing written. What is new is pulled. The hosted server, whose clone is read
while it is refreshed, gives a signers file, and the pull becomes three steps:
fetch, judge the exact commit that arrived, and only then switch the files to it.
Whatever goes wrong before the switch leaves the served revision whole.
"""

import os
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from lovspor.errors import LovsporError
from lovspor.publication_seal import verify_seal
from lovspor.storage.manifest import Manifest
from lovspor.temporal_attestation import (
    ATTESTATION_FETCH_REFSPEC,
    ATTESTATION_NOTES_REF,
    refspec_transports_registry,
)

LOVVERK_REPO_URL = "https://github.com/bartoszkobylinski/lovverk.git"
PUBLISHED_HEAD = "refs/heads/main"
"""The branch the sync publishes to; the seal is only ever made for its head."""


class CorpusFetchError(LovsporError):
    """Cloning or updating the lovverk corpus failed."""


class FetchResult(BaseModel):
    """Outcome of a :func:`fetch_corpus` call."""

    model_config = ConfigDict(frozen=True)

    path: Path
    action: Literal["cloned", "updated", "unchanged"]


def default_corpus_path() -> Path:
    """Default local corpus location.

    ``$XDG_CACHE_HOME/lovverk`` when the XDG variable is set, else
    ``~/.cache/lovverk``. This is where ``fetch-corpus`` clones by default and
    where ``mcp`` looks when no ``--corpus-path`` is given.
    """
    xdg = os.environ.get("XDG_CACHE_HOME")
    base = Path(xdg) if xdg else Path.home() / ".cache"
    return (base / "lovverk").expanduser()


def _git(args: Sequence[str], cwd: Path) -> str:
    try:
        # S603/S607: git is a trusted system command invoked with list args
        # (never a shell string), matching sync/git_commit.py's posture.
        done = subprocess.run(  # noqa: S603
            ["git", *args],  # noqa: S607
            cwd=cwd,
            capture_output=True,
            text=True,
            check=True,
        )
    except subprocess.CalledProcessError as exc:
        stderr = (exc.stderr or "").strip()
        raise CorpusFetchError(
            f"git {' '.join(args)} (cwd={cwd}) exited {exc.returncode}: {stderr}",
        ) from exc
    except UnicodeDecodeError as exc:
        # git quotes a garbled answer of the remote as it came.
        raise CorpusFetchError(
            f"git {' '.join(args)} (cwd={cwd}) printed bytes that are not UTF-8: {exc}",
        ) from exc
    except FileNotFoundError as exc:  # pragma: no cover - requires PATH manipulation
        raise CorpusFetchError(f"git executable not found: {exc}") from exc
    return done.stdout.strip()


def is_corpus(path: Path) -> bool:
    """True when ``path`` holds a usable lovverk corpus (has a manifest).

    ``manifest.json`` is the corpus signature the MCP server requires (see
    ``mcp._CorpusStore``); a directory that merely exists is not a corpus.
    """
    return (path / "manifest.json").is_file()


def _git_capture(args: Sequence[str], cwd: Path) -> str | None:
    """Run a read-only git command, returning stripped stdout or None on failure."""
    try:
        # S603/S607: trusted git command, list args, no shell (see _git).
        result = subprocess.run(  # noqa: S603
            ["git", *args],  # noqa: S607
            cwd=cwd,
            capture_output=True,
            text=True,
            check=True,
        )
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None
    return result.stdout.strip()


def _origin_url(path: Path) -> str | None:
    """The clone's ``origin`` remote URL, or None if it cannot be read.

    Read from config directly: ``git remote get-url`` fatals when ANY
    fetch refspec in the remote's config is syntactically invalid (e.g.
    a wildcard on one side only), and that must not make a real lovverk
    clone unrecognisable — recognising it is exactly what lets the
    update path repair the bad refspec (codex-tests round 5, PR #230).
    """
    return _git_capture(["config", "--get", "remote.origin.url"], path)


def _same_repo(left: str, right: str) -> bool:
    """Compare remote URLs, ignoring a trailing ``.git`` or ``/``."""

    def norm(url: str) -> str:
        return url.rstrip("/").removesuffix(".git")

    return norm(left) == norm(right)


def _is_corpus_clone(path: Path, repo_url: str) -> bool:
    """True when ``path`` is a lovverk clone of ``repo_url``.

    A git repo carrying a corpus manifest whose ``origin`` points at
    ``repo_url``. The origin check stops an unrelated repo that merely
    happens to contain a ``manifest.json`` from being fast-forwarded.
    """
    if not (path / ".git").is_dir() or not is_corpus(path):
        return False
    origin = _origin_url(path)
    return origin is not None and _same_repo(origin, repo_url)


def _is_shallow(dest: Path) -> bool:
    """True when the clone's git history is shallow."""
    return _git_capture(["rev-parse", "--is-shallow-repository"], dest) == "true"


def _ensure_attestation_refspec(dest: Path) -> None:
    """Make every future fetch/pull transport the attestation registry.

    ADR-0012 point 2c: the registry travels as git notes, which a plain
    clone or pull never fetches — so without this refspec a real remote
    attestation reads as a false local absence. Configuring it here makes
    registry synchronisation part of the supported acquisition contract
    (idempotent: the refspec is added once). The glob form is deliberate —
    see ``ATTESTATION_FETCH_REFSPEC``.

    Repairs, not merely adds: a refspec that only MENTIONS the notes ref
    on one side (an unrelated branch mapped into the notes namespace, or
    the notes ref fetched out to a branch) does not transport the
    registry, and its bare form breaks every later fetch/pull against an
    origin lacking its source ref. Such lines are removed as
    misconfigurations of this contract's namespace before the canonical
    refspec is installed (codex-tests, PR #230).
    """
    existing = _git_capture(["config", "--get-all", "remote.origin.fetch"], dest) or ""
    lines = existing.splitlines()
    # unset-all removes every copy of a repeated value in one call, so a
    # second call on the same value would fail on nothing left to remove.
    for line in dict.fromkeys(lines):
        if ATTESTATION_NOTES_REF in line and not refspec_transports_registry(line):
            _git(
                ["config", "--fixed-value", "--unset-all", "remote.origin.fetch", line],
                cwd=dest,
            )
    if not any(refspec_transports_registry(line) for line in lines):
        _git(["config", "--add", "remote.origin.fetch", ATTESTATION_FETCH_REFSPEC], cwd=dest)


def _refs(args: Sequence[str], cwd: Path) -> dict[str, str]:
    """``{ref: object id}`` from a git command that lists ``<object id> <ref>`` lines."""
    pairs = (line.split() for line in _git(args, cwd).splitlines())
    return {ref: object_id for object_id, ref in pairs}


def _is_current(dest: Path) -> bool:
    """Whether the remote publishes nothing this clone lacks.

    One ``ls-remote``, compared with the refs the clone has. The attestation
    refs count beside the head: a sync that publishes no commit can still
    attest the head again (ADR-0012 point 2a).
    """
    published = _refs(["ls-remote", "origin", PUBLISHED_HEAD, f"{ATTESTATION_NOTES_REF}*"], dest)
    head = published.pop(PUBLISHED_HEAD, None)
    if head is None:
        raise CorpusFetchError(f"the origin of {dest} publishes no {PUBLISHED_HEAD}")
    held = _refs(["show-ref", "--head"], dest)
    return held.get("HEAD") == head and all(
        held.get(ref) == note for ref, note in published.items()
    )


def _require_usable(dest: Path, commit: str, allowed_signers: Path) -> None:
    """A seal proves ``commit``, and this engine can read the manifest it carries.

    The server starts every answer from the manifest: one it cannot read (cut
    short, or of a version published before the engine was deployed) would take
    every tool down, so it is read here, before any file changes.
    """
    verify_seal(dest, commit, allowed_signers)
    try:
        Manifest.model_validate_json(_git(["show", f"{commit}:manifest.json"], cwd=dest))
    except ValidationError as exc:
        raise CorpusFetchError(
            f"commit {commit} carries a manifest this engine cannot read: {exc.errors()[0]['msg']}",
        ) from exc


def _take_sealed(dest: Path, served: str, allowed_signers: Path) -> None:
    """Fetch, judge the commit that arrived, and only then switch the files to it.

    The commit is read once after the fetch, so the one judged is the one
    activated even when the remote moves in the meantime. Descent is asked for by
    name: ``merge --ff-only`` calls a remote that was rolled back to an older
    commit "already up to date" and succeeds.
    """
    _git(["fetch", "origin"], cwd=dest)
    candidate = _git(["rev-parse", "@{upstream}"], cwd=dest)
    if candidate == served:
        return
    if _git_capture(["merge-base", "--is-ancestor", served, candidate], dest) is None:
        raise CorpusFetchError(
            f"published commit {candidate} does not descend from the served one in {dest}",
        )
    _require_usable(dest, candidate, allowed_signers)
    _git(["merge", "--ff-only", candidate], cwd=dest)


def _refresh(dest: Path, allowed_signers: Path | None) -> Literal["updated", "unchanged"]:
    """Take what is published, unless the clone has all of it already."""
    if _is_current(dest):
        return "unchanged"
    served = _git(["rev-parse", "HEAD"], cwd=dest)
    if allowed_signers is None:
        _git(["pull", "--ff-only"], cwd=dest)
    else:
        _take_sealed(dest, served, allowed_signers)
    return "unchanged" if _git(["rev-parse", "HEAD"], cwd=dest) == served else "updated"


def _clone(dest: Path, repo_url: str, full_history: bool, allowed_signers: Path | None) -> None:
    """A first clone; with ``allowed_signers`` no file appears before its head is accepted."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    depth = [] if full_history else ["--depth", "1"]
    held_back = [] if allowed_signers is None else ["--no-checkout"]
    _git(["clone", *depth, *held_back, repo_url, str(dest)], cwd=dest.parent)
    _ensure_attestation_refspec(dest)
    _git(["fetch", "origin"], cwd=dest)
    if allowed_signers is not None:
        _require_usable(dest, "HEAD", allowed_signers)
        _git(["checkout"], cwd=dest)


def fetch_corpus(
    dest: Path,
    *,
    repo_url: str = LOVVERK_REPO_URL,
    full_history: bool = False,
    allowed_signers: Path | None = None,
) -> FetchResult:
    """Clone the lovverk corpus to ``dest``, or fast-forward it if already there.

    Refuses to touch a path that exists but is not a lovverk clone (a file, or
    a non-empty directory), so a stray ``--dest`` can never clobber unrelated
    files. ``--ff-only`` keeps updates honest (never a surprise merge).
    The result reports ``cloned``, ``updated`` (a refresh moved HEAD), or
    ``unchanged`` (already current; nothing was fetched unless the attestation
    registry had moved on its own).

    With ``allowed_signers`` a commit is activated only when a publication seal
    signed by one of those keys proves it, it descends from the served one, and
    this engine can read its manifest; otherwise the call raises and the clone
    keeps serving what it has.

    Both paths make the temporal attestation registry part of the supported
    acquisition contract (ADR-0012 point 2c): the notes refspec is
    configured so every fetch/pull transports ``refs/notes/
    temporal-attestations``, and a fresh clone fetches it immediately —
    a real remote attestation must never read as a false local absence.

    By default the clone is shallow (``--depth 1``) to keep the download
    small — sufficient for current-law tools, but the git-log-based
    time-machine tools (``get_law_at``, ``diff_law_versions``) then reach
    only as far back as the clone. ``full_history=True`` clones the complete
    history, and on an existing shallow clone deepens it in place with
    ``fetch --unshallow`` — additive, never rewriting history (ADR-0003:
    deployments exposing temporal tools require complete history).
    """
    dest = dest.expanduser()
    if _is_corpus_clone(dest, repo_url):
        if full_history and _is_shallow(dest):
            _git(["fetch", "--unshallow"], cwd=dest)
        _ensure_attestation_refspec(dest)
        return FetchResult(path=dest.resolve(), action=_refresh(dest, allowed_signers))
    if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
        raise CorpusFetchError(
            f"{dest} exists and is not a lovverk clone; refusing to overwrite it.",
        )
    _clone(dest, repo_url, full_history, allowed_signers)
    return FetchResult(path=dest.resolve(), action="cloned")
