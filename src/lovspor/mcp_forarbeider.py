"""Published forarbeider (preparatory works), served read-only over MCP (#1311).

``lovspor ops forarbeider-publish`` writes one file per document,
``forarbeider/documents/<document_id>.md``, into the lovverk checkout, and the
operator commits it (``docs/decisions.md`` §22). This module reads those files
and nothing else: no manifest, no index, no git history. The front matter is
that command's contract (``render_published``): one ``key: <JSON>`` line per
field, sorted, carrying the basis, the source URL and the source, manifest,
decision and D10 digests. It is parsed here without importing
``lovspor.forarbeider``, so the research package stays out of serving
(ADD-ONLY G4); ``tests/unit/test_mcp_forarbeider.py`` renders every fixture
with the real publication path, so a format drift fails there.

A forarbeid is preparatory material, never enacted law, published on the
basis of åndsverkloven § 14 with no licence asserted, never NLOD. A file whose
front matter does not say exactly that, or lacks a provenance digest, is not
served: the listing and search name it under ``unreadable`` with the reason,
and never drop the files after it. No ``forarbeider/`` folder (a corpus where
nothing is published yet) is an empty dataset, not an error.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any, Literal, NamedTuple, Self

from pydantic import BaseModel, ConfigDict, ValidationError, model_validator

from lovspor.errors import ForarbeiderCorpusError, ForarbeiderRequestError
from lovspor.status_labels import FIELD_PREFIX, label_of, quoted

ToolDecorator = Callable[[], Callable[[Callable[..., Any]], Callable[..., Any]]]

DATASET = "forarbeider"
BASIS = "åndsverkloven § 14"
NOTICE = (
    "Forarbeid: preparatory material, NOT enacted law. It does not state whether the "
    "proposal was adopted, and it is not a source of law in force. When a document's "
    "historical_label is not null, it states that the act was later repealed or that the "
    "proposal was not adopted: repeat it whenever you quote, summarise or rely on that "
    "document. null is not evidence that the act is in force. Published on the basis "
    "of åndsverkloven § 14; no licence is asserted. Annexes, figures, images, tables and "
    "footnotes are never included. Coverage is what has been published, not every forarbeid."
)
DOCUMENTS = Path(DATASET) / "documents"
_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,127}")
_OPEN, _CLOSE = "---\n", "\n---\n"
_PART = re.compile(r"Source: <(https://[^>\s]+)>")
_HEADING = re.compile(r"#{2,6} (.+)")
_ESCAPE = re.compile(r"\\([!-/:-@\[-`{-~])")
_MAX_LIMIT = 100
_SNIPPET = 100


class _Front(BaseModel):
    """The fields a published file must carry to be served; ``fields`` keeps every key as read."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    basis: Literal["åndsverkloven § 14"]
    source_license: None
    normative: Literal[False]
    document_id: str
    document_type: str
    session: str
    proposition_number: int
    title: str
    version_id: str
    source_url: str
    source_sha256s: tuple[str, ...]
    manifest_sha256: str
    decision_sha256: str
    d10_record_sha256: str
    d10_assessment_sha256: str | None = None
    d10_assessment_text_sha256: str | None = None

    @model_validator(mode="after")
    def _one_assessment_digest(self) -> Self:
        """The D10 assessment is bound by one digest, under either name the renderer used."""
        if self.d10_assessment_sha256 is None and self.d10_assessment_text_sha256 is None:
            raise ValueError("no D10 assessment digest")
        return self


#: Front matter keys a row already states or that are provenance; every other key is a label.
_PROVENANCE = frozenset(
    {
        "policy_id",
        "policy_sha256",
        "policy_version",
        "engine_version",
        "renderer",
        "publication_path",
    }
)


class _Part(NamedTuple):
    number: int
    source_url: str
    start: int
    lines: tuple[str, ...]


class ServedCount(NamedTuple):
    """Documents ``list_forarbeider`` serves, and files it names under ``unreadable``."""

    served: int
    unreadable: int


class _Published(NamedTuple):
    front: _Front
    fields: dict[str, Any]
    body: str
    label: str | None


class ForarbeiderDataset:
    """The published forarbeider of one corpus checkout, read per call from its files."""

    def __init__(self, corpus_path: Path) -> None:
        self._folder = corpus_path / DOCUMENTS

    def list_forarbeider(self) -> dict[str, Any]:
        """List the published forarbeider (Norwegian preparatory works, e.g. a Prop. L).

        A forarbeid is NOT enacted law: it does not say whether the proposal
        was adopted and is not a source of law in force. It is published on
        the basis of åndsverkloven § 14, with no licence asserted.

        Returns ``dataset`` (``forarbeider``), ``basis``, ``notice`` and
        ``documents``: one row per published document, in id order —
        ``historical_label`` (the document's published status label, e.g.
        "Historisk dokument: ..." for an act later repealed or "Forslaget
        ble ikke vedtatt" for a proposal not adopted, or null when it has
        none: repeat it to the user), ``document_id`` (feed it to ``get_forarbeider``), ``title``,
        ``document_type`` (e.g. ``prop-l``), ``session`` (e.g.
        ``2025-2026``), ``proposition_number``, ``version_id`` and
        ``source_url`` (the regjeringen.no page it was taken from), and
        ``labels``: any further front matter field as published, such as
        the repealed act the label names. ``unreadable``
        names any file the server refused to serve, with the reason; it
        never hides the other documents.

        An empty list means nothing has been published yet, never that no
        forarbeid exists. The default corpus tools (``search_laws``,
        ``search_body``) do not cover forarbeider.
        """
        documents, unreadable = self._read_all()
        rows = [_row(item) for item in documents]
        return {**_label(), "documents": rows, "unreadable": unreadable}

    def get_forarbeider(self, document_id: str, part: int | None = None) -> dict[str, Any]:
        """Return one published forarbeid with its provenance.

        ``document_id``: from ``list_forarbeider`` (e.g.
        ``regjeringen-<number>``). ``part`` (optional, one-based): return only
        that part of the document — one source page of the proposition, as
        listed in ``parts`` — instead of the whole body.

        Returns ``basis`` (åndsverkloven § 14; no licence is asserted, never
        NLOD), ``notice``, the listing fields, ``front_matter`` (the file's
        front matter as published: ``source_url``, ``source_sha256s``,
        ``manifest_sha256``, ``decision_sha256``, ``d10_record_sha256``,
        the D10 assessment digest, the policy, ``engine_version``,
        ``publication_path`` and any label), ``historical_label`` (the
        document's published status label: "Historisk dokument: ..." when
        the act was later repealed, "Forslaget ble ikke vedtatt" when the
        proposal was not adopted, or null when it has none), ``parts``
        (``part``, ``source_url``, ``heading``), ``part`` and ``body``
        (Markdown; a ``part``'s body opens with the label too). Repeat the
        label whenever you quote, summarise or rely on the document.

        The text is preparatory material, NOT enacted law: never present it
        as the law in force. Annexes, figures, tables and footnotes are
        never included. Raises when the id is not published (the error
        names the published ones) or the part does not exist.
        """
        published = self._read_one(_checked_id(document_id))
        parts = _parts(published.body)
        outline = [_outline(item) for item in parts]
        body = published.body if part is None else _part_body(published, _chosen(parts, part))
        return {
            **_label(),
            **_row(published),
            "front_matter": published.fields,
            "parts": outline,
            "part": part,
            "body": body,
        }

    def search_forarbeider(self, query: str, limit: int = 20) -> dict[str, Any]:
        """Search the text of the published forarbeider for ``query``.

        Substring match, case-insensitive, against the text as the source
        wrote it (Markdown escapes are not matched). Returns ``basis``,
        ``notice``, ``results`` (``historical_label``, ``document_id``,
        ``title``, ``match_count``, ``part`` and ``source_url`` of the first
        match, ``snippet`` around it; most matches first) and ``unreadable``.
        ``limit``: 0-100, default 20. ``historical_label`` says that the act
        was later repealed or the proposal not adopted, or is null: repeat
        it whenever you use the hit.

        Forarbeider are NOT enacted law; an empty result says only that
        the published forarbeider do not contain the text.
        """
        if not 0 <= limit <= _MAX_LIMIT:
            raise ForarbeiderRequestError(f"limit is 0-{_MAX_LIMIT}, got {limit}")
        documents, unreadable = self._read_all()
        needle = query.strip().lower()
        hits = [hit for item in documents if needle and (hit := _hit(item, needle))]
        ranked = sorted(hits, key=lambda hit: (-hit["match_count"], hit["document_id"]))
        return {**_label(), "results": ranked[:limit], "unreadable": unreadable}

    def register(self, tool: ToolDecorator) -> None:
        """Add the three forarbeider tools through ``build_server``'s decorator; each
        method's docstring is its served description."""
        tool()(self.list_forarbeider)
        tool()(self.get_forarbeider)
        tool()(self.search_forarbeider)

    def _read_all(self) -> tuple[list[_Published], list[dict[str, str]]]:
        """Every file in id order; an unreadable one is reported, and the next is still read."""
        documents: list[_Published] = []
        unreadable: list[dict[str, str]] = []
        for path in self._files():
            try:
                documents.append(_read(path))
            except ForarbeiderCorpusError as error:
                unreadable.append({"file": str(DOCUMENTS / path.name), "reason": str(error)})
        return documents, unreadable

    def _files(self) -> list[Path]:
        if not self._folder.is_dir():
            return []
        try:
            return sorted(path for path in self._folder.iterdir() if is_listed(path.name))
        except OSError as error:
            raise ForarbeiderCorpusError(f"{DOCUMENTS}/ cannot be listed: {error}") from error

    def _read_one(self, document_id: str) -> _Published:
        path = self._folder / f"{document_id}.md"
        if not path.exists() and not path.is_symlink():
            published = [item.stem for item in self._files()]
            listed = ", ".join(published) if published else "no forarbeid is published"
            msg = f"forarbeid {document_id!r} is not in the corpus; published: {listed}"
            raise ForarbeiderCorpusError(msg)
        try:
            return _read(path)
        except ForarbeiderCorpusError as error:
            raise ForarbeiderCorpusError(f"forarbeid {document_id!r}: {error}") from error


def _label() -> dict[str, str]:
    return {"dataset": DATASET, "basis": BASIS, "notice": NOTICE}


def _row(published: _Published) -> dict[str, Any]:
    """The status label first, the listing fields, and ``labels``: every front matter key that
    is neither one of them nor provenance, passed through as published."""
    front = published.front
    keys = ("document_id", "title", "document_type", "session", "proposition_number")
    known = _PROVENANCE | set(_Front.model_fields)
    labels = {key: value for key, value in published.fields.items() if key not in known}
    listed = {key: getattr(front, key) for key in keys}
    return {"historical_label": published.label, **listed, **_source(front), "labels": labels}


def _source(front: _Front) -> dict[str, str]:
    return {"version_id": front.version_id, "source_url": front.source_url}


def _checked_id(document_id: str) -> str:
    if _ID.fullmatch(document_id) is None:
        msg = f"document_id is lowercase letters, digits and '-', got {document_id!r}"
        raise ForarbeiderRequestError(msg)
    return document_id


def is_listed(name: str) -> bool:
    """Whether a file named ``name`` in ``forarbeider/documents/`` is one the tools read."""
    return Path(name).suffix == ".md"


def count_served(files: Iterable[tuple[str, bytes | None]]) -> ServedCount:
    """What ``list_forarbeider`` would make of ``files``: the documents it serves and the
    files it names under ``unreadable``, by the same predicate it reads with (#1311).

    ``files`` are ``(name, content)`` pairs of one ``forarbeider/documents/`` folder, with
    ``None`` as the content of an entry that is not a regular file. A name the tools do not
    list is not counted at all.
    """
    served = unreadable = 0
    for name, data in files:
        if not is_listed(name):
            continue
        try:
            _parse(Path(name).stem, data)
            served += 1
        except ForarbeiderCorpusError:
            unreadable += 1
    return ServedCount(served=served, unreadable=unreadable)


def _read(path: Path) -> _Published:
    if path.is_symlink() or not path.is_file():
        return _parse(path.stem, None)
    try:
        data = path.read_bytes()
    except OSError as error:
        raise ForarbeiderCorpusError(f"no servable front matter: {error}") from error
    return _parse(path.stem, data)


def _parse(stem: str, data: bytes | None) -> _Published:
    """The one validity rule: a regular file whose front matter is the contract, under its id."""
    if data is None:
        raise ForarbeiderCorpusError("not a regular file")
    try:
        fields, body = _split(data.decode())
        front = _Front.model_validate(fields)
    except (ValueError, ValidationError) as error:
        raise ForarbeiderCorpusError(f"no servable front matter: {error}") from error
    if front.document_id != stem:
        raise ForarbeiderCorpusError(f"document_id {front.document_id!r} is not the file name")
    return _Published(front, fields, body, _checked_label(fields, body))


def _split(text: str) -> tuple[dict[str, Any], str]:
    """The renderer's front matter: ``---``, one ``key: <JSON>`` per line, ``---``."""
    opening, separator, rest = text.partition(_OPEN)
    block, closing, body = rest.partition(_CLOSE)
    if opening or not separator or not closing:
        raise ValueError("no front matter block")
    fields: dict[str, Any] = {}
    for line in block.split("\n"):
        key, colon, value = line.partition(": ")
        if not colon or key in fields:
            raise ValueError(f"not a front matter field: {line!r}")
        fields[key] = json.loads(value)
    return fields, body.lstrip("\n")


def _parts(body: str) -> list[_Part]:
    """The body's parts: each starts at a renderer ``Source: <url>`` line (text cannot open one,
    because the renderer escapes ``<`` in source text)."""
    parts: list[_Part] = []
    for index, line in enumerate(body.split("\n")):
        found = _PART.fullmatch(line)
        if found is not None:
            parts.append(_Part(len(parts) + 1, found.group(1), index, (line,)))
        elif parts:
            last = parts[-1]
            parts[-1] = last._replace(lines=(*last.lines, line))
    return parts


def _checked_label(fields: dict[str, Any], body: str) -> str | None:
    """The document's label; front matter that marks a document whose label is missing is
    refused, so a marked document is never served as an unmarked one (#1363)."""
    label = _historical_label(body)
    if label is None and any(key.startswith(FIELD_PREFIX) for key in fields):
        raise ForarbeiderCorpusError("marked as historical, but no known status label is published")
    return label


def _historical_label(body: str) -> str | None:
    """The label line among the notices before the first part; part text never counts."""
    for line in body.split("\n"):
        if _PART.fullmatch(line) is not None:
            return None
        label = label_of(line)
        if label is not None:
            return label
    return None


def _part_body(published: _Published, part: _Part) -> str:
    """One part's published lines, opened by the label its document carries."""
    label = published.label
    return "\n".join((*(() if label is None else (quoted(label), "")), *part.lines))


def _outline(part: _Part) -> dict[str, Any]:
    headings = (_HEADING.fullmatch(line) for line in part.lines)
    heading = next((_plain(found.group(1)) for found in headings if found), None)
    return {"part": part.number, "source_url": part.source_url, "heading": heading}


def _chosen(parts: list[_Part], number: int) -> _Part:
    if not 1 <= number <= len(parts):
        raise ForarbeiderRequestError(f"part is one of parts 1-{len(parts)}, got {number}")
    return parts[number - 1]


def _plain(markdown: str) -> str:
    return _ESCAPE.sub(r"\1", markdown)


def _hit(published: _Published, needle: str) -> dict[str, Any] | None:
    lines = [_plain(line) for line in published.body.split("\n")]
    count = sum(line.lower().count(needle) for line in lines)
    if not count:
        return None
    first = next(index for index, line in enumerate(lines) if needle in line.lower())
    part = next((p for p in reversed(_parts(published.body)) if p.start <= first), None)
    return {
        **_row(published),
        "match_count": count,
        "part": None if part is None else part.number,
        "source_url": published.front.source_url if part is None else part.source_url,
        "snippet": _snippet(lines[first], needle),
    }


def _snippet(line: str, needle: str) -> str:
    at = line.lower().index(needle)
    start = max(at - _SNIPPET // 2, 0)
    return line[start : start + _SNIPPET + len(needle)].strip()
