"""Gives an older manifest what the source says about the start of each act.

``ManifestRecord.commencement_source`` is written with every document that is written.
A manifest from an engine before the field would get it act by act, as the acts change,
and most acts do not change for years. The sync reads the header of every act each night
anyway, so it adds the words to the records it carries over. No document changed by
that: no Markdown, history or vector is written, and no count of the run moves.
"""

from collections.abc import Mapping
from typing import Protocol

from lovspor.storage.manifest import Manifest, ManifestRecord


class SourceWords(Protocol):
    """What one document of a night's source says about its start, and in which version."""

    @property
    def xml_hash(self) -> str: ...
    @property
    def commencement_source(self) -> str | None: ...


def with_commencement_source(manifest: Manifest, source: Mapping[str, SourceWords]) -> Manifest:
    """``manifest`` with the words in every current record that lacks them."""
    records = {
        doc_id: _completed(record, source.get(doc_id))
        for doc_id, record in manifest.documents.items()
    }
    return manifest.model_copy(update={"documents": records})


def _completed(record: ManifestRecord, source: SourceWords | None) -> ManifestRecord:
    """``record`` with the words of the version of the source it was written from.

    A document whose source changed gets the new words when it is written. If it cannot
    be rendered, its text is still the older one, and the new words would not be about it.
    """
    if record.status != "current" or record.commencement_source is not None:
        return record
    if source is None or source.xml_hash != record.xml_hash:
        return record
    return record.model_copy(update={"commencement_source": source.commencement_source})
