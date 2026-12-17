"""AR4a: deterministic publication bytes of a document version, the index and the catalogue (#738).

A document is rendered from the FC3 extraction its raw pages reproduce, and
only from the spans the bound FC7 decision allows: AR4a refuses before
rendering when any span is not ``allow`` (``publication_prepare``), so what
reaches this module is publishable by the policy's own decision. Annex parts
are never rendered (the rights note says so in every file), nor is anything
the extraction recorded as a gap. An attachment is listed by number, title
and link only (#1311 decision B), never rendered. No clock: the same extraction, selection
and policy give the same bytes.

Text is the source's, so it is escaped exactly as the manual corpus renderer
escapes it (:mod:`lovspor.forarbeider.corpus_render`): every character that
could open inline markup is backslash-escaped, a line start that could open a
block is too, and any text holding a control, a line separator or a bidi
override is **refused**, never reflowed (``render_unsafe``). Front matter
values are JSON scalars, which YAML reads as double-quoted strings.

FC9: a version with tombstones is rendered with every withdrawn part or span
replaced by one fixed line naming the reason and the tombstone, and its front
matter counts them (``withdrawals``). ``INDEX.md`` lists every withdrawn
version and counts the tombstones of each published one. With no tombstone the
bytes are exactly those of a release.
"""

import json
import re
from collections.abc import Iterator, Mapping, Sequence
from datetime import date

from pydantic import TypeAdapter, ValidationError

from lovspor.forarbeider.attachment_references import AttachmentReference
from lovspor.forarbeider.corpus_render import NOT_LAW, _inline, _line, _unsafe, _url
from lovspor.forarbeider.document_models import DocumentExtraction, Part, Span
from lovspor.forarbeider.identity import citation
from lovspor.forarbeider.publication_models import Catalogue, CatalogueEntry
from lovspor.forarbeider.version_models import canonical_text
from lovspor.forarbeider.version_release_models import PolicyReference
from lovspor.forarbeider.withdrawal_models import (
    PartScope,
    SpanScope,
    Tombstone,
    TombstoneRegister,
    VersionScope,
)
from lovspor.status_labels import (
    AMENDED_ACT_REPEALED,
    NEW_ACT_REPEALED,
    NOT_ADOPTED,
    quoted,
)

RENDERER = "publication-render/1"
RIGHTS = (
    "> Published on the basis of åndsverkloven § 14; no licence is asserted."
    " Annexes, figures, images, tables and footnotes are never included."
)
_ACT = re.compile(r"LOV-\d{4}-\d{2}-\d{2}-\d{1,4}")
_DEEPEST = 6
_ATTACHMENTS = TypeAdapter(tuple[AttachmentReference, ...])
#: An attachment is linked only on regjeringen.no, by a path that cannot end the autolink.
_ATTACHMENT_URL = re.compile(r"https://www\.regjeringen\.no/[A-Za-z0-9._~%/-]+")


def _scalar(value: object) -> str:
    return json.dumps(value, ensure_ascii=False)


def _front_matter(
    extraction: DocumentExtraction,
    version_id: str,
    policy: PolicyReference,
    extra: Mapping[str, object],
) -> str:
    """Sorted JSON scalars; ``extra`` adds keys but never replaces one of the fixed fields."""
    fields: dict[str, object] = {
        "basis": "åndsverkloven § 14",
        "document_id": extraction.document_id,
        "document_type": extraction.document_type,
        "normative": False,
        "policy_id": policy.policy_id,
        "policy_sha256": policy.policy_sha256,
        "policy_version": policy.policy_version,
        "proposition_number": extraction.proposition_number,
        "renderer": RENDERER,
        "session": extraction.session,
        "source_license": None,
        "source_url": _line(extraction.source_url, "source_url"),
        "title": _line(extraction.title, "title"),
        "version_id": version_id,
    }
    lines = [f"{key}: {_scalar(value)}" for key, value in sorted({**extra, **fields}.items())]
    return "\n".join(["---", *lines, "---"])


def _span(span: Span) -> str:
    text = _inline(_line(span.text, "text"))
    if span.kind == "heading":
        line = f"{'#' * min(span.level + 1, _DEEPEST)} {text}"
    elif span.kind == "list_item":
        line = f"{'  ' * max(span.level - 1, 0)}- {text}"
    else:
        line = text
    return "> " * span.quote_depth + line


def _tight(previous: Span | None, span: Span) -> bool:
    return (
        previous is not None
        and previous.kind == span.kind == "list_item"
        and previous.list_group == span.list_group
    )


def _marker(tombstone: Tombstone, what: str) -> str:
    reason = tombstone.content.reason.value
    return f"Withdrawn {what}, reason {reason}, tombstone {tombstone.tombstone_id}."


def _part(part: Part, withdrawn: dict[str, Tombstone]) -> list[str]:
    lines = [f"Source: {_url(part.source_page_url)}"]
    whole = withdrawn.get(f"part:{part.id}")
    if whole is not None:
        return [*lines, "", _marker(whole, "part")]
    spans = [entry for entry in part.entries if isinstance(entry, Span)]
    previous: Span | None = None
    for span in spans:
        gone = withdrawn.get(f"span:{part.id}:{span.id}")
        if gone is not None:
            lines += ["", _marker(gone, "span")]
            previous = None
            continue
        if not _tight(previous, span):
            lines.append("")
        lines.append(_span(span))
        previous = span
    return lines


def _withdrawn(tombstones: Sequence[Tombstone]) -> dict[str, Tombstone]:
    found: dict[str, Tombstone] = {}
    for item in tombstones:
        scope = item.content.scope
        if isinstance(scope, PartScope):
            found[f"part:{scope.part_id}"] = item
        elif isinstance(scope, SpanScope):
            found[f"span:{scope.part_id}:{scope.span_id}"] = item
    return found


def render_version(
    extraction: DocumentExtraction,
    version_id: str,
    policy: PolicyReference,
    tombstones: Sequence[Tombstone] = (),
) -> bytes:
    """The Markdown of one document version: front matter, notices, title, every non-annex part.

    ``tombstones`` are this version's (FC9); each withdrawn part or span is
    replaced by its marker line.

    Raises:
        ForarbeiderRefusedError: ``render_unsafe`` for text or a URL it cannot render safely.
    """
    extra = {"withdrawals": len(tombstones)} if tombstones else {}
    front = _front_matter(extraction, version_id, policy, extra)
    return _document(extraction, front, _withdrawn(tombstones))


def render_published(
    extraction: DocumentExtraction,
    version_id: str,
    policy: PolicyReference,
    provenance: Mapping[str, object],
) -> bytes:
    """#1311: :func:`render_version`'s bytes with ``provenance`` added to the front matter.

    The simple publication path has no tombstone. ``provenance`` keys are added
    to the front matter; a key equal to a fixed field is ignored, so it can
    never replace the basis, the licence or the identity of the document.
    With ``historical_repealed_act`` and ``historical_repealed_on`` among them,
    the historical label is rendered from those two, after the notices; with
    ``historical_proposal`` ``new_act`` it is the new act's label, and
    ``historical_outcome`` ``not_adopted`` alone gives the not-adopted label. With
    ``attachments`` (#1311 decision B), a ``Vedlegg`` list follows the main text:
    each attachment's number, title (``Vedlegg <number>`` when it has none) and
    link, never its content. Without either, the bytes are those of a release.

    Raises:
        ForarbeiderRefusedError: ``render_unsafe`` for text or a URL it cannot render
            safely, a historical field it cannot fill the label from, or an
            attachment list it cannot read.
    """
    front = _front_matter(extraction, version_id, policy, provenance)
    body = _document(extraction, front, {}, _historical(provenance))
    return body + _vedlegg(provenance.get("attachments", ()))


def _vedlegg(given: object) -> bytes:
    try:
        references = _ATTACHMENTS.validate_python(given)
    except ValidationError as error:
        raise _unsafe("attachments") from error
    if not references:
        return b""
    lines = ["", "## Vedlegg", "", *(_attachment(item) for item in references)]
    return ("\n".join(lines) + "\n").encode()


def _attachment(item: AttachmentReference) -> str:
    if _ATTACHMENT_URL.fullmatch(item.url) is None:
        raise _unsafe("attachment_url")
    title = f"Vedlegg {item.number}" if item.title is None else item.title
    return f"{item.number}. [{_inline(_line(title, 'attachment_title'))}](<{item.url}>)"


def _historical(fields: Mapping[str, object]) -> list[str]:
    outcome = fields.get("historical_outcome")
    repeal = [
        fields.get(f"historical_{key}") for key in ("repealed_act", "repealed_on", "proposal")
    ]
    if outcome is not None:
        if outcome != "not_adopted" or repeal != [None, None, None]:
            raise _unsafe("historical")
        return ["", quoted(NOT_ADOPTED)]
    return [] if repeal == [None, None, None] else ["", quoted(_repealed(*repeal))]


def _repealed(act: object, on: object, proposal: object) -> str:
    """The repeal label, for the amended act or (``new_act``) the act the proposal created."""
    if proposal not in (None, "new_act"):
        raise _unsafe("historical")
    if not isinstance(act, str) or _ACT.fullmatch(act) is None or not isinstance(on, str):
        raise _unsafe("historical")
    try:
        day = date.fromisoformat(on)
    except ValueError as error:
        raise _unsafe("historical") from error
    template = AMENDED_ACT_REPEALED if proposal is None else NEW_ACT_REPEALED
    return template.format(act=act, on=day.strftime("%d.%m.%Y"))


def _document(
    extraction: DocumentExtraction,
    front: str,
    withdrawn: dict[str, Tombstone],
    label: Sequence[str] = (),
) -> bytes:
    lines = [
        front,
        "",
        NOT_LAW,
        ">",
        RIGHTS,
        *label,
        "",
        f"# {_inline(_line(extraction.title, 'title'))}",
    ]
    for part in extraction.parts:
        if not part.annex:
            lines += ["", *_part(part, withdrawn)]
    return ("\n".join(lines) + "\n").encode()


def _reference(entry: CatalogueEntry) -> str:
    return citation(entry.document_type, entry.session, entry.proposition_number)


def _index_lines(entries: Sequence[CatalogueEntry], counts: dict[str, int]) -> Iterator[str]:
    for entry in entries:
        title = _inline(_line(entry.title, "title"))
        line = f"- [{_reference(entry)} {title}]({entry.path}), version `{entry.version_id}`"
        count = counts.get(f"{entry.document_id}:{entry.version_id}", 0)
        yield f"{line}, withdrawals {count}" if count else line


def _withdrawn_lines(register: TombstoneRegister) -> list[str]:
    versions = [
        item.content for item in register.tombstones if isinstance(item.content.scope, VersionScope)
    ]
    if not versions:
        return []
    lines = ["", "## Withdrawn versions", ""]
    for found in versions:
        lines.append(
            f"- {found.document_id}, version `{found.version_id}`, reason {found.reason.value}"
        )
    return lines


def render_index(catalogue: Catalogue, register: TombstoneRegister | None = None) -> bytes:
    """``INDEX.md``: every catalogued document, in id order, with its version.

    With a register (FC9), each published version's tombstones are counted and
    every withdrawn version is listed after the documents, with its reason.

    Raises:
        ForarbeiderRefusedError: ``render_unsafe`` for a title it cannot render safely.
    """
    counts: dict[str, int] = {}
    for item in () if register is None else register.tombstones:
        key = f"{item.content.document_id}:{item.content.version_id}"
        counts[key] = counts.get(key, 0) + 1
    lines = ["# Forarbeider", "", NOT_LAW, ">", RIGHTS, ""]
    lines += list(_index_lines(catalogue.documents, counts)) or ["No document is published."]
    if register is not None:
        lines += _withdrawn_lines(register)
    return ("\n".join(lines) + "\n").encode()


def catalogue_bytes(catalogue: Catalogue) -> bytes:
    return canonical_text(catalogue).encode()
