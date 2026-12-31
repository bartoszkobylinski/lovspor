"""Which provision ids each corpus path has lost, from git history (#747).

A provision URL is retired when its pid leaves a document that keeps its
URL: the slug stays live, so the lineage walk of :mod:`redirects` — which
reads renames and deletions of whole files — never sees it, and without
this the old URL would fall through to a 404. The evidence is the
removed-line side of every first-parent diff of the pinned history: a
``### § N.`` heading line removed from a path proves that pid was in that
path's document at some commit.

Renames are deliberately not detected (``--no-renames``): a renamed file
then reads as a deletion of the old path, so every pid it carried is
attributed to the old path, whose URL namespace is exactly where those
pids were served. It also keeps the output independent of
``diff.renameLimit``, which would otherwise make the result depend on the
machine's git configuration.
"""

import os
import subprocess
import tempfile
from collections.abc import Collection, Generator, Iterable, Iterator
from contextlib import closing
from pathlib import Path

from lovspor.headings import parse_section_heading
from lovspor.publish.inventory import body_lines, normalise_pid
from lovspor.snapshot import CorpusSnapshot, StateIntegrityError

_OLD_PATH = "--- a/"

_SMALL_GIT = (
    "-c",
    "core.packedGitWindowSize=8m",
    "-c",
    "core.packedGitLimit=64m",
    "-c",
    "core.deltaBaseCacheLimit=16m",
)
"""How much of the corpus' packs git maps at a time, and how much it keeps unpacked. By default
it maps all of them on a 64-bit machine and keeps 96 MB: for the whole history its resident size
was about 2 GB on 2026-12-28, and 0.2 GB with these. They change what git holds in memory and not
what it prints."""

_REMOVED_HEADINGS_LOG = (
    *_SMALL_GIT,
    "log",
    "--first-parent",
    "--no-renames",
    "--diff-filter=DM",
    "-p",
    "-U0",
    "--no-color",
    "--no-ext-diff",
    "--format=",
)


_TOUCHING_LOG = (
    "-c",
    "log.showRoot=true",
    "-c",
    "log.follow=false",
    "log",
    "--first-parent",
    "--no-renames",
    "--diff-filter=d",
    "-O/dev/null",
    "-z",
    "--name-only",
    "--format=%x01%H",
)


def removed_pids_by_path(corpus: Path, sha: str) -> dict[str, frozenset[str]]:
    """``path -> pids whose heading was ever removed from it``, up to ``sha``."""
    command = [*_REMOVED_HEADINGS_LOG, sha, "--", "lover", "forskrifter"]
    with closing(_git_lines(corpus, command)) as log:
        return _removed_pids(log)


def parse_removed_pids(stdout: str) -> dict[str, frozenset[str]]:
    """Parse ``git log -p -U0`` output into removed pids per old path.

    The parser tracks whether it is inside a hunk, because a removed body
    line that itself starts with ``-- a/`` reads as ``--- a/`` and must not
    be taken for a file header. Lines are split on ``\\n`` only: a
    ``str.splitlines`` split would also break inside corpus text at form
    feeds and Unicode line separators.
    """
    return _removed_pids(stdout.split("\n"))


def _removed_pids(lines: Iterable[str]) -> dict[str, frozenset[str]]:
    """:func:`parse_removed_pids` over the lines of the output, none of which is kept."""
    removed: dict[str, set[str]] = {}
    path: str | None = None
    in_hunk = False
    for line in lines:
        if line.startswith("diff --git "):
            path, in_hunk = None, False
        elif not in_hunk and line.startswith(_OLD_PATH):
            path = line[len(_OLD_PATH) :].rstrip("\t")
        elif line.startswith("@@"):
            in_hunk = True
        elif in_hunk and path is not None and line.startswith("-"):
            parsed = parse_section_heading(line[1:])
            if parsed is not None:
                removed.setdefault(path, set()).add(normalise_pid(parsed[0]))
    return {path: frozenset(pids) for path, pids in removed.items()}


def once_publishable_pids(corpus: Path, sha: str, path: str) -> frozenset[str]:
    """:func:`servable_pids_by_path` for one path."""
    return servable_pids_by_path(corpus, sha, [path])[path]


def servable_pids_by_path(
    corpus: Path, sha: str, paths: Collection[str]
) -> dict[str, frozenset[str]]:
    """Pids of every version of each of ``paths`` that had no duplicate pid.

    A document whose pids collide publishes no provision pages (ADR-0013
    Decision 1), so its provision URLs were servable only in a version
    without a collision. Asked only for duplicate-pid documents and for
    paths the removed-heading scan names: it reads one blob per commit
    that touched a path, all of them after one walk of the history.
    """
    pids: dict[str, set[str]] = {path: set() for path in paths}
    for path, text in _versions(CorpusSnapshot(corpus, sha), _touching(corpus, sha, paths)):
        found = [
            normalise_pid(p[0]) for line in body_lines(text) if (p := parse_section_heading(line))
        ]
        if len(found) == len(set(found)):
            pids[path].update(found)
    return {path: frozenset(found) for path, found in pids.items()}


def _touching(corpus: Path, sha: str, paths: Collection[str]) -> list[tuple[str, str]]:
    """``(commit, path)`` for every commit on the mainline that left one of ``paths`` changed.

    A commit that deleted the path left no version, so it is not one of them. Names are
    read unquoted (``-z``), and the settings of the machine that change the walk are off.
    """
    if not paths:
        return []
    wanted = [f":(literal){path}" for path in sorted(paths)]
    done = subprocess.run(  # noqa: S603
        ["git", *_TOUCHING_LOG, sha, "--", *wanted],  # noqa: S607
        cwd=corpus,
        capture_output=True,
        check=True,
    )
    found: list[tuple[str, str]] = []
    commit = ""
    for entry in os.fsdecode(done.stdout).split("\0"):
        name = entry.removeprefix("\n")
        if entry.startswith("\1"):
            commit = entry[1:]
        elif name in paths:
            found.append((commit, name))
    return found


def _versions(
    snapshot: CorpusSnapshot, touching: list[tuple[str, str]]
) -> Iterator[tuple[str, str]]:
    """``(path, text)`` as each commit left it."""
    with snapshot.batch() as files:
        for commit, path in touching:
            text = files.read_at(commit, path)
            if text is None:
                raise StateIntegrityError(f"git says {commit} changed {path!r}, which it lacks")
            yield path, text


def _git_lines(corpus: Path, args: list[str]) -> Generator[str, None, None]:
    """The lines of git's output while it writes them, without their ends.

    The log of every change is larger than the text of the corpus: 265 MB on 2026-12-27, and
    more than 1 GB of memory while it was held as one text and as its lines (#1261). Whether
    git failed is known only at the end. Then what was read before counts for nothing, and the
    caller gets the error. A caller that stops earlier ends git with it.
    """
    command = ["git", "-c", "core.quotePath=false", *args]
    with (
        tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as stderr,
        subprocess.Popen(  # noqa: S603
            command, cwd=corpus, stdout=subprocess.PIPE, stderr=stderr, encoding="utf-8"
        ) as proc,
    ):
        assert proc.stdout is not None  # noqa: S101 — stdout=PIPE above
        try:
            for line in proc.stdout:
                yield line.removesuffix("\n")
            proc.wait()
        finally:
            proc.kill()  # nothing to a git that has ended
        if proc.returncode != 0:
            stderr.seek(0)
            raise subprocess.CalledProcessError(proc.returncode, command, stderr=stderr.read())
