"""A change of the source format is not a change of the law (#679).

On 2026-10-20 Lovdata added a row to every document header and all documents
hashed as changed. Publishing such a night would record thousands of changes
nobody made, so it stops the sync before anything is written. Two measures tell
it from new law, both over what is already published:

* a document that kept the words of its text, and its ministry, did not change as law.
  Of the 155 nights published until 2026-12-23, one had 321 such documents (2026-09-09)
  and the next highest 92;
* the words of many acts change at once when a wave of new law comes into force:
  125 of 776 laws (16 %) on 2026-06-20 and 100 of 5,155 regulations (1.9 %) on
  2026-07-01, the most so far. The acts known in December 2026 to come into force
  on 2027-01-01 amend 116 of 782 laws and 166 of 5,347 regulations.

A ministry that is renamed changes the header of all its acts at once, and no word of
their text: that is news as well. No other field of the header does so, and a field that
Lovdata renames, drops or writes in another way looks the same as a changed one.

A new document changes nothing published, and a new renderer version changes the
text without touching the source. Neither counts. Whether a run may buy vectors
does not matter: a night without a key records the same history.
"""

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, NamedTuple

from lovspor.embeddings.sections import strip_frontmatter
from lovspor.errors import MassReembedError, ParseError, RenderError
from lovspor.settings import Settings
from lovspor.storage.manifest import Manifest, ManifestRecord
from lovspor.sync.document_io import SourceDocument, frontmatter_context, render_full_document
from lovspor.sync.reembed_guard import FLAG_HINT, REEMBED_GUARD_MIN_DOCS

SAME_TEXT_SHARE = 0.02
"""Share of all current documents that may change and keep the words of their text."""

NEW_TEXT_SHARE = {"gjeldende-lover": 1 / 3, "gjeldende-sentrale-forskrifter": 1 / 10}
"""Share of each dataset that may get other words in the text at once."""

NEW_MINISTRY_SHARE = 1 / 3
"""Share of a dataset that may get another ministry at once and keep the words of the text.
One stands in 791 of the 5,347 regulations (15 %), and several can be renamed on one day."""

_NAMED = 5
"""Documents the refusal names, for the operator to compare."""

_MINISTRY_RE = re.compile(r"^ministry:.*(?:\n  - .*)*", re.MULTILINE)

_ANY_TIME = datetime(2026, 1, 1, tzinfo=UTC)


class _SourceChange(NamedTuple):
    """What the source did to a published document; a new address counts as well."""

    dataset: str
    news: Literal["text", "ministry"] | None


class _Kind(NamedTuple):
    """The documents that changed in one way, and how many of how many may."""

    ids: list[str]
    what: str
    share: float
    total: int
    among: str


class _Words(NamedTuple):
    """What makes a change one of the law. Markup does not, nor any other header field."""

    ministry: list[str]
    text: list[str]


def stop_on_format_change(
    settings: Settings, prior: Manifest, upstream: Iterable[SourceDocument], *, allow: bool
) -> None:
    """Stop the run when more sources changed than law changes in one night.

    ``allow`` is the operator's word that the night is to be published all the same.

    Raises:
        MassReembedError: before any provider call and any write.
    """
    if allow:
        return
    changed: defaultdict[_SourceChange, list[str]] = defaultdict(list)
    for doc in upstream:
        change = _source_change(settings.lovverk_repo_path, prior.documents.get(doc.doc_id), doc)
        if change is not None:
            changed[change].append(doc.doc_id)
    current = Counter(r.source_dataset for r in prior.documents.values() if r.status == "current")
    for kind in _kinds(changed, current):
        # A share means nothing on a small corpus; the floor is the re-embed guard's.
        if kind.total >= REEMBED_GUARD_MIN_DOCS and len(kind.ids) > kind.share * kind.total:
            raise _stop(kind)


def _kinds(changed: Mapping[_SourceChange, list[str]], current: Counter[str]) -> Iterator[_Kind]:
    same = [doc_id for change, ids in changed.items() if change.news is None for doc_id in ids]
    what = "kept the words of their text and their ministry"
    yield _Kind(same, what, SAME_TEXT_SHARE, current.total(), "current documents")
    for (dataset, news), ids in changed.items():
        among, total = f"current documents in {dataset}", current[dataset]
        if news == "text":
            share = NEW_TEXT_SHARE[dataset]
            yield _Kind(ids, "have other words in the text", share, total, among)
        elif news == "ministry":
            yield _Kind(ids, "have another ministry", NEW_MINISTRY_SHARE, total, among)


def _source_change(
    repo: Path, prior: ManifestRecord | None, doc: SourceDocument
) -> _SourceChange | None:
    """What the source did to ``prior``'s document; ``None`` when it is new or untouched.

    ``None`` also when it cannot be rendered: it has no words to compare, and
    nothing of it is written tonight.
    """
    published = None if prior is None or prior.status != "current" else prior
    if published is None or (published.xml_hash, published.slug) == (doc.xml_hash, doc.slug):
        return None
    if published.xml_hash == doc.xml_hash:
        return _SourceChange(published.source_dataset, None)
    try:
        after = _words(render_full_document(doc.xml_bytes, frontmatter_context(doc, _ANY_TIME)))
    except (ParseError, RenderError):
        return None
    before = _published_words(repo / published.markdown_path)
    if before is None or before.text != after.text:
        return _SourceChange(published.source_dataset, "text")
    return _SourceChange(published.source_dataset, None if before == after else "ministry")


def _stop(kind: _Kind) -> MassReembedError:
    count = len(kind.ids)
    names = ", ".join([*kind.ids[:_NAMED], *(["…"] if count > _NAMED else [])])
    return MassReembedError(
        f"{count} changed document(s) ({count / kind.total:.1%} of {kind.total} {kind.among}) "
        f"{kind.what} ({names}): that looks like a change of the source format and not of the "
        "law, and publishing it would record changes nobody made. No provider call was made and "
        "nothing was written. Compare some of these documents with the published ones first. "
        f"If the night is to be published as it is, {FLAG_HINT}"
    )


def _published_words(path: Path) -> _Words | None:
    """The words at ``path``; ``None`` when the manifest names a file that is not there."""
    return _words(path.read_text(encoding="utf-8")) if path.exists() else None


def _words(document: str) -> _Words:
    text = strip_frontmatter(document)
    ministry = _MINISTRY_RE.search(document[: len(document) - len(text)])
    return _Words(re.findall(r"\w+", ministry[0] if ministry else ""), re.findall(r"\w+", text))
