"""Per-act change history extracted from git log.

For each document in `lovverk`, walk the git history of its file
(following renames) and produce a structured list of events. Source of
truth is JSON (`history/<slug>.json`); a human-readable Markdown view
(`history/<slug>.md`) is generated from the same data so MCP servers
and AI consumers can query JSON directly while researchers browse the
rendered MD on GitHub.

A path is not an identity: when upstream replaces a repealed act with a
new act that derives the same slug (and therefore reuses the same file
path), the git lineage of the path spans two different documents. The
walk stops at that identity boundary so one document's events are never
attributed to another — see ``extract_history``.

Event types correspond to the orchestrator's per-document commit policy
(see decisions.md §12a):

    added     first appearance of the doc in the corpus
    updated   xml content changed (xml_hash differed in manifest delta)
    renamed   slug changed (from→to recorded for cross-reference)
    removed   upstream dropped the doc; corpus tombstones it

Local regulations (ADR-0016 Decision 3) carry their own subjects:
``promote(lokal-forskrift): <authority_id>/<slug> v<N>`` is ``added`` for
v1 and ``updated`` for a later version, ``withdraw(lokal-forskrift): …`` is
``removed``, and ``observe: …`` (an observation-interval refresh),
``migration(lokal-forskrift): re-render …`` (an unchanged version's
front matter re-rendered, #645) and ``migration(lokal-forskrift): re-read …``
(the same source bytes read by a newer extractor, #1349) are no event.

Pre-Sprint-4 commits used bulk-mode subjects (``sync: N new, M changed,
…``) that don't tell us per-doc intent. For commits matching that
pattern we fall back to git's numstat — if line removals occurred the
event is ``updated``, otherwise ``added``. Initial seed commits
(``chore: initialize corpus repository`` etc.) are classified as
``added``.

The module has no orchestrator dependency: ``extract_history`` only
needs a path to a git repo and a path within it. PR-B will wire this
into the sync pipeline so history is regenerated for changed docs on
every sync, plus a one-time bulk migration for existing docs.
"""

import json
import re
import subprocess
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator

from lovspor.atomic_io import atomic_write_text
from lovspor.rendering.frontmatter import serialize_frontmatter

HISTORY_SCHEMA_VERSION = 1

EventType = Literal["added", "updated", "renamed", "removed"]

_PER_DOC_SUBJECT = re.compile(
    r"^(?P<verb>add|update|rename|remove)\((?P<dataset>lov|forskrift)\): ",
)
_MIGRATION_RENAME_SUBJECT = re.compile(r"^migration: rename ")
# Not legal-history events: a re-render rewrites Markdown from unchanged input,
# a local re-read rewrites it from unchanged source bytes (#1349), and an
# `observe:` commit refreshes local observation intervals (ADR-0016 3).
_HISTORY_EXEMPT_SUBJECT = re.compile(
    r"^(?:migration: re-render |migration\(lokal-forskrift\): re-(?:render|read) |observe: )"
)
# ADR-0016 Decision 3: a local regulation's per-version and withdrawal subjects.
_LOCAL_SUBJECT = re.compile(
    r"^(?:promote\(lokal-forskrift\): \S+ v(?P<version>[1-9]\d*)"
    r"|(?P<withdraw>withdraw)\(lokal-forskrift\): \S+)$"
)
_MIGRATION_SUBJECT = re.compile(r"^migration: ")
_BULK_SYNC_SUBJECT = re.compile(r"^sync: \d+ new, \d+ changed")
_BULK_SYNC_REMOVED_COUNT = re.compile(r"(?P<count>\d+) removed")
_BULK_SYNC_CHANGED_COUNT = re.compile(r"(?P<count>\d+) changed")
_RENAME_BRACE = re.compile(r"^(?P<prefix>.*)\{(?P<old>[^{}]*) => (?P<new>[^{}]*)\}(?P<suffix>.*)$")
_VERB_TO_TYPE: dict[str, EventType] = {
    "add": "added",
    "update": "updated",
    "rename": "renamed",
    "remove": "removed",
}

_FRONTMATTER_DELIMITER = "---"
_FRONTMATTER_ID_LINE = re.compile(r'^id:\s*"?(?P<id>[^"\n]+?)"?\s*$')
_MAX_FRONTMATTER_LINES = 100  # id is the first frontmatter field; bound the scan
_MIN_COMMIT_BLOCK_LINES = 3  # sha + iso date + subject (numstat optional)
_MIN_NUMSTAT_PARTS = 2  # added + removed columns; path may be absent
_NUMSTAT_PATH_INDEX = 2  # third tab-separated column is the path
_EVENT_TITLES: dict[EventType, str] = {
    "added": "Added to corpus",
    "updated": "Content updated",
    "renamed": "Filename renamed",
    "removed": "Removed from corpus",
}


class HistoryEvent(BaseModel):
    """A single dated event in a document's history."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    date: date
    commit: str
    type: EventType
    subject: str
    from_path: str | None = None
    to_path: str | None = None
    lines_added: int | None = None
    lines_removed: int | None = None


class HistoryRecord(BaseModel):
    """Full per-document history. Newest events first."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: int = HISTORY_SCHEMA_VERSION
    slug: str
    doc_id: str
    events: list[HistoryEvent]

    @field_validator("slug")
    @classmethod
    def _slug_is_safe_basename(cls, value: str) -> str:
        """Reject slugs that could escape the ``history/`` subdirectory.

        ``write_history`` concatenates ``slug`` directly into a filename,
        so any path separator, parent reference, or null byte would let
        a malicious or buggy upstream write outside the intended dir.
        Real slugs produced by ``lovspor.rendering.slug.derive_slug``
        only contain ``[a-z0-9æøåäöü-]`` so this only fires on
        adversarial input — but the writer must not assume goodwill.
        """
        if not value:
            raise ValueError("slug must not be empty")
        if "/" in value or "\\" in value:
            raise ValueError(f"slug must not contain path separators: {value!r}")
        if ".." in value:
            raise ValueError(f"slug must not contain parent references: {value!r}")
        if "\x00" in value:
            raise ValueError("slug must not contain null bytes")
        return value


class LineageStep(BaseModel):
    """One event of a document's lineage and the path the file had at it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    event: HistoryEvent
    path: str


class Lineage(BaseModel):
    """A document's events, newest first, each with the path it had (#871).

    The per-document history (``history/by-id/<doc_id>.json``) records the
    path of every event, because one document can hold several paths over
    its life and one path can be held by several documents.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    doc_id: str
    steps: list[LineageStep]

    def record(self, slug: str) -> HistoryRecord:
        """The ``history/<slug>.json`` record of this lineage."""
        return HistoryRecord(slug=slug, doc_id=self.doc_id, events=[s.event for s in self.steps])


def extract_lineage(repo_path: Path, current_path: str, doc_id: str) -> Lineage:
    """``extract_history``'s walk, keeping the path each event had."""
    raw = _run_git_log(repo_path, current_path)
    return Lineage(doc_id=doc_id, steps=_lineage(repo_path, current_path, doc_id, raw))


def extract_history(
    repo_path: Path,
    current_path: str,
    doc_id: str,
    slug: str,
) -> HistoryRecord:
    """Walk ``git log --follow`` on ``current_path`` and build a history.

    ``current_path`` is the doc's path *as of HEAD* relative to the repo
    root (e.g. ``"lover/skatteloven.md"``). ``--follow`` traces back
    through renames so the returned list spans the full lifetime of the
    underlying document.

    ``--follow`` knows paths, not document identities: when a path was
    reused by a different document (a replacement act overwriting a
    tombstoned doc's file in place — the ``forskrift-om-omregningsfaktorer``
    defect), the raw walk crosses into the previous document's commits.
    The walk therefore inspects the frontmatter ``id`` of the blob at
    every candidate revision and stops at the first revision whose id
    differs from ``doc_id`` — that revision and everything older belong
    to the other identity and are excluded. Renames of the SAME id are
    still followed.

    A revision that deleted the path is judged by the blob it deleted (the
    one at ``sha^``), so a previous holder's removal ends the lineage
    instead of being filed under the next holder (#871).

    Revisions with no parseable frontmatter ``id`` (pre-frontmatter-era
    files, or no blob at that revision nor its parent) are treated as
    same-identity. The rule is safe because such revisions are only
    reachable while the lineage from HEAD is unbroken: the walk has
    already stopped if any newer revision on the path carried a foreign
    id, so a foreign identity excludes every id-less revision below the
    boundary along with the boundary revision itself.
    """
    return extract_lineage(repo_path, current_path, doc_id).record(slug)


class _HistoryFrontMatter(BaseModel):
    """Minimal NLOD 2.0 attribution front matter for a ``history/<slug>.md``.

    The corpus contract requires every output Markdown file to carry NLOD
    attribution. No timestamp field, so regeneration stays byte-identical.
    """

    model_config = ConfigDict(frozen=True)

    type: str = "history"
    slug: str
    source_provider: str = "Lovdata"
    source_license: str = "NLOD 2.0"


def render_history_markdown(record: HistoryRecord) -> str:
    """Render ``HistoryRecord`` as human-readable Markdown.

    Output is deterministic: same record in -> byte-identical text out.
    Carries NLOD 2.0 attribution front matter like every corpus Markdown file.
    """
    front = serialize_frontmatter(_HistoryFrontMatter(slug=record.slug))
    lines = [f"# {record.slug} — Change history", ""]
    if not record.events:
        lines.append(f"_No history available; doc_id `{record.doc_id}`._")
        return front + "\n" + "\n".join(lines) + "\n"
    lines.append(f"_{len(record.events)} events; doc_id `{record.doc_id}`._")
    lines.append("")
    for event in record.events:
        lines.extend(_render_event(event))
        lines.append("")
    return front + "\n" + "\n".join(lines).rstrip() + "\n"


def write_history(record: HistoryRecord, dataset_dir: Path) -> tuple[Path, Path]:
    """Write ``history/<slug>.json`` and ``history/<slug>.md`` under
    ``dataset_dir``. Creates the directory if missing. Returns both paths."""
    history_dir = dataset_dir / "history"
    history_dir.mkdir(parents=True, exist_ok=True)
    json_path = history_dir / f"{record.slug}.json"
    md_path = history_dir / f"{record.slug}.md"
    atomic_write_text(json_path, history_json(record))
    atomic_write_text(md_path, render_history_markdown(record))
    return json_path, md_path


def history_json(record: HistoryRecord) -> str:
    """``history/<slug>.json`` as written: sorted keys, two-space indent, final newline."""
    payload = json.dumps(
        record.model_dump(mode="json"), sort_keys=True, indent=2, ensure_ascii=False
    )
    return payload + "\n"


def _run_git_log(repo_path: Path, file_path: str) -> str:
    """Run ``git log --follow --numstat`` for ``file_path`` and return stdout."""
    result = subprocess.run(  # noqa: S603
        [  # noqa: S607
            "git",
            # core.quotePath=true (git's default) C-quotes non-ASCII bytes in
            # numstat rename rows (æøå -> "\303\246"), storing garbage paths
            # in the history record. ~2,000 corpus files have æøå slugs.
            "-c",
            "core.quotePath=false",
            "log",
            "--follow",
            "--numstat",
            "--format=__COMMIT__%n%H%n%aI%n%s",
            "--",
            file_path,
        ],
        cwd=repo_path,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return result.stdout


def extract_earlier_lineage(repo_path: Path, current_path: str, doc_id: str) -> Lineage:
    """The lineage of ``doc_id``, an earlier holder of ``current_path``.

    The same walk as ``extract_lineage``, except that the newer revisions of
    the path's later holders are passed over (their renames still tracked)
    until the first revision whose frontmatter ``id`` is ``doc_id``; from
    there the lineage runs to its own identity boundary. Empty when no
    revision of the path carries ``doc_id``. When ``doc_id`` held the path in
    more than one stretch (X, then Y, then X again, then Z), the walk starts
    at X's newest stretch and stops at Y's boundary: X's earlier stretch is
    not reached.
    """
    blocks = list(_parse_blocks(_run_git_log(repo_path, current_path)))
    path = current_path
    for index, (sha, _iso_date, _subject, stat_lines) in enumerate(blocks):
        if _frontmatter_id_at(repo_path, sha, path) == doc_id:
            steps = _walk(repo_path, path, doc_id, blocks[index:])
            return Lineage(doc_id=doc_id, steps=steps)
        from_path, to_path = _parse_rename_paths(stat_lines)
        if from_path and to_path:
            path = from_path
    return Lineage(doc_id=doc_id, steps=[])


def _lineage(repo_path: Path, current_path: str, doc_id: str, raw: str) -> list[LineageStep]:
    """Build events from raw git log, stopping at the identity boundary.

    Walks the parsed commits newest-first while tracking the path the
    file had at each revision (numstat rename rows move the tracked path
    back to ``from_path`` for older commits); each event keeps that path.
    At every revision the blob's frontmatter ``id`` is compared against
    ``doc_id``; the first mismatch ends the lineage — see
    ``extract_history`` for the rule on revisions without a parseable id.
    """
    return _walk(repo_path, current_path, doc_id, list(_parse_blocks(raw)))


def _walk(
    repo_path: Path,
    current_path: str,
    doc_id: str,
    blocks: list[tuple[str, str, str, list[str]]],
) -> list[LineageStep]:
    """``_lineage``'s walk over already parsed commits, newest first."""
    steps: list[LineageStep] = []
    path = current_path
    for sha, iso_date, subject, stat_lines in blocks:
        blob_id = _frontmatter_id_at(repo_path, sha, path)
        if blob_id is not None and blob_id != doc_id:
            break
        event = _classify_commit(sha, iso_date, subject, stat_lines)
        if event is not None:
            steps.append(LineageStep(event=event, path=path))
        from_path, to_path = _parse_rename_paths(stat_lines)
        if from_path and to_path:
            path = from_path
    return steps


def _frontmatter_id_at(repo_path: Path, sha: str, file_path: str) -> str | None:
    """Frontmatter ``id`` of the document ``file_path`` held at revision ``sha``.

    A commit that deleted the path has no blob there, so the document it
    removed is read from the parent, ``sha^`` (#871, ADR-0026 point 4):
    without this the deletion of a previous holder of the path entered the
    next holder's history as its own event. ``None`` when neither revision
    has a blob, or the blob carries no parseable frontmatter ``id``
    (pre-frontmatter-era files). Callers treat ``None`` as same-identity.
    """
    text = _blob_text(repo_path, f"{sha}:{file_path}")
    if text is None:
        text = _blob_text(repo_path, f"{sha}^:{file_path}")
    return None if text is None else _scan_frontmatter_id(text)


def _blob_text(repo_path: Path, revision_path: str) -> str | None:
    """The text of the blob ``<rev>:<path>``, or ``None`` when there is none."""
    result = subprocess.run(  # noqa: S603
        ["git", "show", revision_path],  # noqa: S607
        cwd=repo_path,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if result.returncode != 0:
        return None
    return result.stdout


def frontmatter_id(text: str) -> str | None:
    """The front-matter ``id`` of a corpus Markdown file, by the walk's own scan."""
    return _scan_frontmatter_id(text)


def classify_commit(
    sha: str, iso_date: str, subject: str, stat_lines: list[str]
) -> HistoryEvent | None:
    """The event one commit is for one file, by the walk's own rules; ``None`` for no event."""
    return _classify_commit(sha, iso_date, subject, stat_lines)


def parse_rename_paths(stat_lines: list[str]) -> tuple[str | None, str | None]:
    """The from and to paths of the first numstat rename row, by the walk's own parse."""
    return _parse_rename_paths(stat_lines)


def _scan_frontmatter_id(text: str) -> str | None:
    """Cheap scan for the frontmatter ``id`` field — no full YAML parse.

    Only the top-of-file frontmatter block is scanned (bounded to
    ``_MAX_FRONTMATTER_LINES``), so an ``id:`` line in the document body
    can never match. Handles both the quoted form the renderer emits
    (``id: "sf-…"``) and a bare unquoted value.
    """
    lines = text.split("\n", _MAX_FRONTMATTER_LINES)
    if not lines or lines[0].strip() != _FRONTMATTER_DELIMITER:
        return None
    for line in lines[1:]:
        if line.strip() == _FRONTMATTER_DELIMITER:
            return None
        match = _FRONTMATTER_ID_LINE.match(line)
        if match:
            return match.group("id")
    return None


def _parse_blocks(raw: str) -> list[tuple[str, str, str, list[str]]]:
    """Split raw git-log output (newest commit first) into per-commit
    ``(sha, iso_date, subject, stat_lines)`` tuples, dropping malformed
    blocks."""
    blocks: list[tuple[str, str, str, list[str]]] = []
    for block in raw.split("__COMMIT__\n")[1:]:
        lines = block.strip("\n").split("\n")
        if len(lines) < _MIN_COMMIT_BLOCK_LINES:
            continue
        stat_lines = [line for line in lines[3:] if line]
        blocks.append((lines[0], lines[1], lines[2], stat_lines))
    return blocks


def _parse_events(raw: str) -> list[HistoryEvent]:
    """Parse the raw git log output (newest commit first) into events."""
    events: list[HistoryEvent] = []
    for sha, iso_date, subject, stat_lines in _parse_blocks(raw):
        event = _classify_commit(sha, iso_date, subject, stat_lines)
        if event is not None:
            events.append(event)
    return events


def _classify_commit(
    sha: str,
    iso_date: str,
    subject: str,
    stat_lines: list[str],
) -> HistoryEvent | None:
    """Map a single git-log block to a ``HistoryEvent``.

    Returns ``None`` for commits that are not legal-history events: a
    ``migration: re-render`` commit rewrites Markdown from unchanged XML (a
    renderer fix), so it must not surface as a change of the law — no event,
    no ``last_changed`` bump, no ``total_changes`` increment.
    """
    if _HISTORY_EXEMPT_SUBJECT.match(subject):
        return None
    short_sha = sha[:7]
    # Convert the author-timezone %aI instant to a UTC calendar date so
    # history dates agree with the time-machine (get_law_at), which cuts off
    # by end-of-day UTC. A commit authored 00:30+02:00 is the PREVIOUS day in
    # UTC; recording the author-local date would disagree at the midnight
    # boundary. Bot syncs author in UTC (GitHub runners), so this is a no-op
    # for the production corpus — it only corrects manual/non-UTC commits.
    commit_date = datetime.fromisoformat(iso_date).astimezone(UTC).date()
    added, removed = _parse_line_stats(stat_lines)
    from_path, to_path = _parse_rename_paths(stat_lines)

    per_doc = _per_doc_event_type(subject)
    if per_doc is not None:
        event_type = per_doc
    elif _MIGRATION_RENAME_SUBJECT.match(subject):
        # Only the Sprint 4 slug migration ("migration: rename N documents
        # to slug-based filenames") is a genuine filename change.
        event_type = "renamed"
    elif from_path and to_path:
        # Numstat rename signal is unambiguous — for any commit whose
        # subject does not already encode a verb (per-doc / migration),
        # trust git's own rename detection. This catches bulk single-
        # mode renames ("sync: 0 new, 0 changed, 1 renamed, 0 removed")
        # which would otherwise fall through to the bulk-sync heuristic
        # and be misclassified as added.
        event_type = "renamed"
    elif _MIGRATION_SUBJECT.match(subject):
        # A non-rename migration re-renders the doc in place — a content
        # change, not a filename change. The Sprint 8 "migration: backfill
        # eu_basis for N documents" commit rewrites every doc's frontmatter;
        # classifying every "migration:" subject as renamed stamped a bogus
        # "Filename renamed" event on every backfilled doc's history.
        event_type = "updated"
    elif _BULK_SYNC_SUBJECT.match(subject):
        event_type = _classify_bulk_sync(subject, added, removed)
    else:
        event_type = "added"

    return HistoryEvent(
        date=commit_date,
        commit=short_sha,
        type=event_type,
        subject=subject,
        from_path=from_path if event_type == "renamed" else None,
        to_path=to_path if event_type == "renamed" else None,
        lines_added=added,
        lines_removed=removed,
    )


def _per_doc_event_type(subject: str) -> EventType | None:
    """The event a per-document subject names — central or local — else ``None``.

    A local ``promote`` of version 1 adds the document; a later version
    updates it; a ``withdraw`` removes it (ADR-0016 4f).
    """
    central = _PER_DOC_SUBJECT.match(subject)
    if central:
        return _VERB_TO_TYPE[central.group("verb")]
    local = _LOCAL_SUBJECT.match(subject)
    if local is None:
        return None
    if local.group("withdraw"):
        return "removed"
    return "added" if local.group("version") == "1" else "updated"


def _classify_bulk_sync(
    subject: str,
    added: int | None,
    removed: int | None,
) -> EventType:
    """Resolve event type for a pre-Sprint-4 bulk-sync commit.

    Subject form is ``sync: N new, M changed, [K renamed,] L removed``.
    For *this* file's numstat row we know its add/remove counts; we
    cross-reference with the subject to disambiguate.

    Limitations of the numstat-only signal: a file showing
    ``additions=0, removals>0`` could be either *deleted* in this
    commit or *shortened in place* (an update that only removed
    lines). To tell them apart we'd need ``git log --name-status``
    too, which is more parsing complexity than this codepath warrants
    (per-doc commits — the post-Sprint-4 default — never go through
    this branch). The heuristic therefore:

    - Classifies as ``removed`` only when the bulk subject claims
      removals AND the same commit had no updates (``M changed == 0``).
      This catches pure-delete bulk commits.
    - When the bulk subject claims BOTH updates AND removals in the
      same commit, we can't distinguish; default to ``updated`` (the
      more common case — line shrinkage in place rather than a delete).
      A mixed-mode pure-delete is therefore misclassified as updated;
      the misclassification is bounded to legacy bulk-mode history
      since no current commit type produces this ambiguity.
    """
    bulk_removed_match = _BULK_SYNC_REMOVED_COUNT.search(subject)
    bulk_removed_count = int(bulk_removed_match.group("count")) if bulk_removed_match else 0
    bulk_changed_match = _BULK_SYNC_CHANGED_COUNT.search(subject)
    bulk_changed_count = int(bulk_changed_match.group("count")) if bulk_changed_match else 0
    file_was_only_removed = (added is None or added == 0) and (removed is not None and removed > 0)
    if bulk_removed_count > 0 and bulk_changed_count == 0 and file_was_only_removed:
        return "removed"
    if removed is not None and removed > 0:
        return "updated"
    return "added"


def _parse_line_stats(stat_lines: list[str]) -> tuple[int | None, int | None]:
    """Sum ``+`` / ``-`` line counts across all numstat rows in this commit.

    Returns ``(None, None)`` if no numeric stats were found (binary files
    show as ``-`` / ``-`` in numstat, which we skip).
    """
    total_added = 0
    total_removed = 0
    found = False
    for line in stat_lines:
        parts = line.split("\t")
        if len(parts) >= _MIN_NUMSTAT_PARTS and parts[0].isdigit() and parts[1].isdigit():
            total_added += int(parts[0])
            total_removed += int(parts[1])
            found = True
    if not found:
        return None, None
    return total_added, total_removed


def _parse_rename_paths(stat_lines: list[str]) -> tuple[str | None, str | None]:
    """Extract from→to paths if any numstat row describes a rename.

    ``--numstat`` formats renames as ``<added>\\t<removed>\\t<from> => <to>``
    or ``<added>\\t<removed>\\t<prefix>{<old> => <new>}<suffix>`` when the
    common prefix can be factored out. Both forms are handled.
    """
    for line in stat_lines:
        parts = line.split("\t")
        if len(parts) <= _NUMSTAT_PATH_INDEX or " => " not in parts[_NUMSTAT_PATH_INDEX]:
            continue
        path_part = parts[_NUMSTAT_PATH_INDEX]
        brace = _RENAME_BRACE.match(path_part)
        if brace:
            prefix = brace.group("prefix")
            suffix = brace.group("suffix")
            return prefix + brace.group("old") + suffix, prefix + brace.group("new") + suffix
        old, _, new = path_part.partition(" => ")
        return old, new
    return None, None


def _render_event(event: HistoryEvent) -> list[str]:
    """Render one ``HistoryEvent`` as a list of Markdown lines."""
    title = _EVENT_TITLES[event.type]
    lines = [f"## {event.date.isoformat()} — {title}"]
    if event.from_path and event.to_path:
        lines.append(f"Renamed: `{event.from_path}` → `{event.to_path}`.")
    if event.lines_added is not None and event.lines_removed is not None:
        lines.append(f"Lines: +{event.lines_added} -{event.lines_removed}.")
    lines.append(f"Subject: `{event.subject}`")
    lines.append(f"Commit: `{event.commit}`.")
    return lines
