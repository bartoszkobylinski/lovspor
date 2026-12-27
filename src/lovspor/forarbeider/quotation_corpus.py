"""Gather an Innst. L's quotation sources from a lovverk checkout, read-only (#1391).

:func:`gather_sources` reads what the paragraphs before the document's ``Sitat``
blocks name (:func:`~lovspor.forarbeider.quotation_verify.reference`) and takes
from lovverk only what could match:

- every act in ``lover/`` one of whose names is named. Its names are the
  parenthesis of its title and the parts of its ``short_title``, split at the
  en dash ("Naturmangfoldloven - nml"). Every act carrying a name is taken, so
  a name two acts share stays ambiguous for the verifier;
- every committed version of such an act (``git log --follow``, through
  :func:`lovspor.timetravel.list_revisions`), each with ``last_change_in_force``
  and ``retrieved_at`` from its own front matter and the named provisions as
  that version renders them. A version without ``last_change_in_force`` is not
  taken: the days its text was in force cannot be shown;
- every forarbeid in ``forarbeider/documents/`` whose citation is named,
  read from its newest commit.

Every read is made at the checkout's ``HEAD`` commit: files are listed from its
tree and read from git objects, never the working tree, so an uncommitted,
changed or deleted working file gives nothing and changes nothing. Nothing is
written to the checkout.

The acts' names are read once per commit (:func:`name_index`), in one
``git cat-file --batch``, and a law's versions once per commit and path, both
kept for the process. A document naming nothing gives the empty record without
reading git at all (#1414).
"""

import json
import re
from collections.abc import Iterator
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from typing import Final, NamedTuple

from lovspor.forarbeider.document_models import DocumentExtraction, Span
from lovspor.forarbeider.quotation_models import (
    OfficialDocument,
    Provision,
    QuotationSources,
    StatuteVersion,
)
from lovspor.forarbeider.quotation_verify import (
    heading_section,
    own_proposition,
    reference,
)
from lovspor.timetravel import (
    RevisionResult,
    committed_blobs,
    committed_files,
    list_revisions,
    read_objects,
    resolve_commit,
)

LAWS: Final = "lover"
FORARBEIDER: Final = ("forarbeider", "documents")
_FIELD = re.compile(r"^([a-z_]+): (.*)$")
_HEADING = re.compile(r"^#{1,6} § (\d+(?:-\d+)?(?: ?[a-zæøå])?)(?:\.|\s|$)")
_NOTE_OR_SOURCE = ("> ", "Source: ")
_NAME = re.compile(r"[a-zæøå][a-zæøå.-]*")
_FAMILY = {"prop-l": "Prop", "innst-l": "Innst"}
_COMMITS_KEPT: Final = 4
_REVISIONS_KEPT: Final = 1024
#: An act's names by the id of the blob they were read from: content-addressed, so never stale.
_NAMES_BY_BLOB: Final[dict[str, frozenset[str]]] = {}


class Wanted(NamedTuple):
    """What the document's quotations name: act names, provisions, citations."""

    acts: frozenset[str]
    sections: frozenset[str]
    citations: frozenset[str]


def wanted(extraction: DocumentExtraction) -> Wanted:
    """Every act, provision and citation named just before a ``Sitat`` block."""
    acts: set[str] = set()
    sections: set[str] = set()
    cited: set[str] = set()
    for before, first in _blocks(extraction):
        named = reference(before.text)
        acts |= named.acts
        sections |= named.sections | {heading_section(first.text) or ""}
        cited |= named.citations
        own = own_proposition(extraction) if named.own_proposition else None
        cited |= {own} if own else set()
    return Wanted(frozenset(acts), frozenset(sections - {""}), frozenset(cited))


def _blocks(extraction: DocumentExtraction) -> Iterator[tuple[Span, Span]]:
    """Each quote group's first span, with the plain paragraph just before it."""
    for part in extraction.parts:
        seen: set[int] = set()
        for previous, entry in zip(part.entries, part.entries[1:], strict=False):
            if not isinstance(entry, Span) or entry.quote_group is None:
                continue
            if entry.quote_group not in seen and isinstance(previous, Span):
                yield previous, entry
            seen.add(entry.quote_group)


def gather_sources(extraction: DocumentExtraction, lovverk: Path) -> QuotationSources:
    """The quotation sources of ``extraction`` in the checkout's ``HEAD`` commit at ``lovverk``.

    Every file is listed from that commit's tree and read from its objects, so the
    working tree, changed, deleted or holding untracked files, gives nothing. A
    document naming no act and no forarbeid has nothing to match and reads nothing.
    """
    asked = wanted(extraction)
    if not (asked.acts or asked.citations):
        return QuotationSources(document_id=extraction.document_id, statutes=(), documents=())
    at = _Commit(lovverk, resolve_commit(lovverk))
    statutes = [
        version
        for path, names in name_index(at.repo, at.sha)
        if names & asked.acts
        for version in _versions(at, path, asked.sections)
    ]
    documents = [
        document
        for path in committed_files(lovverk, at.sha, "/".join(FORARBEIDER))
        if path.endswith(".md") and (document := _document(at, path, asked))
    ]
    return QuotationSources(
        document_id=extraction.document_id, statutes=tuple(statutes), documents=tuple(documents)
    )


@lru_cache(maxsize=_COMMITS_KEPT)
def name_index(repo: Path, commit: str) -> tuple[tuple[str, frozenset[str]], ...]:
    """``(path, names)`` of every act in ``lover/`` at ``commit``, by path; built once per commit.

    Keyed by the commit id, so another commit never answers from this one. Only
    blobs not met before are read, in one ``git cat-file --batch`` (#1414).
    """
    blobs = [
        (path, blob) for path, blob in committed_blobs(repo, commit, LAWS) if path.endswith(".md")
    ]
    unread = list(dict.fromkeys(blob for _, blob in blobs if blob not in _NAMES_BY_BLOB))
    for blob, text in zip(unread, read_objects(repo, unread), strict=True):
        _NAMES_BY_BLOB[blob] = _names(front_matter(text))
    return tuple((path, _NAMES_BY_BLOB[blob]) for path, blob in blobs)


@lru_cache(maxsize=_REVISIONS_KEPT)
def _revisions(repo: Path, commit: str, path: str) -> tuple[RevisionResult, ...]:
    return tuple(list_revisions(repo, path, commit))


class _Commit(NamedTuple):
    """The checkout and the one commit every read is made at."""

    repo: Path
    sha: str


def front_matter(markdown: str) -> dict[str, object]:
    """The scalar fields of a lovverk front matter; a value is JSON as lovverk writes it."""
    lines = markdown.split("\n")
    if not lines or lines[0] != "---" or "---" not in lines[1:]:
        return {}
    fields: dict[str, object] = {}
    for line in lines[1 : lines.index("---", 1)]:
        found = _FIELD.match(line)
        if found is not None:
            try:
                fields[found[1]] = json.loads(found[2])
            except ValueError:
                continue
    return fields


def body(markdown: str) -> list[str]:
    lines = markdown.split("\n")
    if lines and lines[0] == "---" and "---" in lines[1:]:
        return lines[lines.index("---", 1) + 1 :]
    return lines


def _names(fields: dict[str, object]) -> frozenset[str]:
    """An act's names: its title's parenthesis and each part of its short title."""
    title, short = fields.get("title"), fields.get("short_title")
    names: set[str] = set()
    if isinstance(title, str) and (found := re.search(r"\(([^()]+)\)\s*$", title)):
        names.add(found[1])
    if isinstance(short, str):
        names |= {re.sub(r"\s*\([^()]*\)", "", item) for item in short.split(" \u2013 ")}
    return frozenset(
        name for name in (item.strip().lower() for item in names) if _NAME.fullmatch(name)
    )


def _versions(at: _Commit, path: str, sections: frozenset[str]) -> Iterator[StatuteVersion]:
    for revision in _revisions(at.repo, at.sha, path):
        version = statute_version(revision, path, sections)
        if version is not None:
            yield version


def statute_version(
    revision: RevisionResult, path: str, sections: frozenset[str]
) -> StatuteVersion | None:
    """One committed version, or ``None`` when its days in force cannot be shown."""
    fields = front_matter(revision.content)
    since, retrieved = fields.get("last_change_in_force"), fields.get("retrieved_at")
    names = _names(fields)
    if not (isinstance(since, str) and isinstance(retrieved, str) and names):
        return None
    lines = body(revision.content)
    found = ((s, provision_text(lines, s)) for s in sorted(sections))
    return StatuteVersion(
        act_id=str(fields.get("id")),
        ref_id=str(fields.get("ref_id")),
        names=tuple(sorted(names)),
        corpus_commit=revision.sha,
        path=path,
        in_force_from=date.fromisoformat(since),
        recorded_on=datetime.fromisoformat(retrieved).date(),
        provisions=tuple(Provision(section=s, text=text) for s, text in found if text),
    )


def provision_text(lines: list[str], section: str) -> str | None:
    """The provision's heading and text, notes left out; ``None`` unless it is there once."""
    heads = [i for i, line in enumerate(lines) if _heading(line) == section]
    if len(heads) != 1:
        return None
    start = heads[0]
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("#")), len(lines))
    kept = [lines[start].lstrip("#").strip()]
    kept += [line for line in lines[start + 1 : end] if line.strip() and not _note(line)]
    return "\n".join(kept)


def _heading(line: str) -> str | None:
    found = _HEADING.match(line)
    return found[1].replace(" ", "") if found else None


def _note(line: str) -> bool:
    return line.startswith(_NOTE_OR_SOURCE) or line.strip() == ">"


def _document(at: _Commit, path: str, asked: Wanted) -> OfficialDocument | None:
    """The published forarbeid at ``path`` as last committed, when it carries a citation asked."""
    revisions = list_revisions(at.repo, path, at.sha) if asked.citations else []
    if not revisions:
        return None
    fields = front_matter(revisions[0].content)
    citation = _citation(fields)
    if citation is None or citation not in asked.citations:
        return None
    return OfficialDocument(
        document_id=str(fields.get("document_id")),
        citation=citation,
        corpus_commit=revisions[0].sha,
        path=path,
        version_id=str(fields.get("version_id")),
        text=document_text(revisions[0].content),
    )


def _citation(fields: dict[str, object]) -> str | None:
    family, number = fields.get("document_type"), fields.get("proposition_number")
    session = fields.get("session")
    if family not in _FAMILY or not isinstance(number, int) or not isinstance(session, str):
        return None
    first, _, second = session.partition("-")
    return f"{_FAMILY[str(family)]}. {number} L ({first}\u2013{second})"


def document_text(markdown: str) -> str:
    """A published forarbeid's text: its headings and paragraphs, notices and source lines out."""
    return "\n".join(_document_lines(body(markdown)))


def _document_lines(lines: list[str]) -> Iterator[str]:
    for line in lines:
        if line.strip() and not _note(line):
            yield line.lstrip("#").strip() if line.startswith("#") else line
