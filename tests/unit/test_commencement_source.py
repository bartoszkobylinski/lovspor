"""The source's own words about an act's start reach the manifest, and nothing else.

The renderer keeps the leading date of the header field and drops the rest, so "Kongen
bestemmer" became the same as no field at all. The manifest keeps the words. The
Markdown and its front matter stay as they are.
"""

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pytest

from lovspor.rendering.document import FrontmatterContext, extract_xml_metadata
from lovspor.storage.manifest import Manifest, ManifestRecord, read_manifest, write_manifest
from lovspor.sync.commencement_source import with_commencement_source
from lovspor.sync.document_io import render_full_document
from tests.unit.commencement_support import act_xml

_SEEN = datetime(2026, 12, 23, 4, 0, tzinfo=UTC)
_WORDS = [
    "Kongen bestemmer",
    "Ikkje i kraft",
    "2027-01-01",
    "2027-01-01, Kongen bestemmer",
    "2026-12-17 med virkning fra 2027-01-01",
    "2026-01-01 \u2013 2026-12-31",
    "Budsjettåret 2026",
]


@dataclass(frozen=True)
class _Source:
    """What a night's archive says of one document."""

    xml_hash: str = "a" * 64
    commencement_source: str | None = "Kongen bestemmer"


def _record(**changes: object) -> ManifestRecord:
    fields: dict[str, object] = {
        "doc_type": "lov",
        "xml_hash": "a" * 64,
        "markdown_path": "lover/prøveloven.md",
        "source_dataset": "gjeldende-lover",
        "last_seen": _SEEN,
        "status": "current",
        "slug": "prøveloven",
        "title": "Lov om prøver (prøveloven)",
        "total_changes": 3,
        "embedding_hash": "a" * 64,
        "renderer_version": 9,
    }
    return ManifestRecord.model_validate({**fields, **changes})


def _manifest(**documents: ManifestRecord) -> Manifest:
    return Manifest(generated_at=_SEEN, documents=documents)


# --- the words, from the header ---


@pytest.mark.parametrize("words", _WORDS)
def test_the_words_of_the_header_are_kept_as_they_stand(words: str) -> None:
    metadata = extract_xml_metadata(act_xml("Prøveloven", words))

    assert metadata["commencement_source"] == words


def test_blanks_and_line_breaks_in_the_words_are_collapsed() -> None:
    metadata = extract_xml_metadata(
        act_xml("Prøveloven", "\n  2027-01-01,\n\t Kongen \u00a0 bestemmer ")
    )

    assert metadata["commencement_source"] == "2027-01-01, Kongen bestemmer"


@pytest.mark.parametrize("starts", [None, "", "  \n "])
def test_a_header_without_the_words_gives_an_empty_text(starts: str | None) -> None:
    """Not ``None``: the header was read and says nothing."""
    assert extract_xml_metadata(act_xml("Prøveloven", starts))["commencement_source"] == ""


def test_the_published_file_does_not_change() -> None:
    """The front matter keeps its keys and its date; the words are not in the file."""
    context = FrontmatterContext(
        doc_id="nl-20250620-081",
        slug="prøveloven",
        doc_type="lov",
        xml_hash="a" * 64,
        source_dataset="gjeldende-lover",
        retrieved_at=_SEEN,
    )
    left_open = render_full_document(act_xml("Prøveloven", "Kongen bestemmer"), context)
    dated = render_full_document(act_xml("Prøveloven", "2027-01-01, Kongen bestemmer"), context)
    silent = render_full_document(act_xml("Prøveloven", None), context)

    assert left_open == silent
    assert "date_in_force: null" in left_open
    assert 'date_in_force: "2027-01-01"' in dated
    assert "Kongen bestemmer" not in dated
    assert "commencement" not in dated


# --- the field, in the manifest ---


def test_an_older_manifest_is_written_back_byte_for_byte(tmp_path: Path) -> None:
    path = tmp_path / "manifest.json"
    write_manifest(_manifest(law=_record()), path)
    before = path.read_bytes()

    write_manifest(read_manifest(path), path)

    assert path.read_bytes() == before
    assert b"commencement_source" not in before


@pytest.mark.parametrize("words", ["", "Kongen bestemmer"])
def test_the_words_survive_a_write_and_a_read(tmp_path: Path, words: str) -> None:
    """An empty text is kept: it says that the source has no such field."""
    path = tmp_path / "manifest.json"
    write_manifest(_manifest(law=_record(commencement_source=words)), path)

    raw = json.loads(path.read_text(encoding="utf-8"))["documents"]["law"]

    assert raw["commencement_source"] == words
    assert read_manifest(path).documents["law"].commencement_source == words


# --- the words, added to records that lack them ---


@pytest.mark.parametrize("words", ["", "Kongen bestemmer"])
def test_a_record_without_the_field_gets_the_words_and_nothing_else(words: str) -> None:
    prior = _manifest(law=_record())

    completed = with_commencement_source(prior, {"law": _Source(commencement_source=words)})

    assert completed == _manifest(law=_record(commencement_source=words))


@pytest.mark.parametrize("known", ["", "2026-01-01"])
def test_a_record_that_has_the_field_is_left_alone(known: str) -> None:
    prior = _manifest(law=_record(commencement_source=known))

    assert with_commencement_source(prior, {"law": _Source()}) == prior


def test_the_words_of_another_version_of_the_source_are_not_taken() -> None:
    """The record goes on describing the version it was written from."""
    prior = _manifest(law=_record())

    assert with_commencement_source(prior, {"law": _Source(xml_hash="b" * 64)}) == prior


def test_a_tombstone_and_a_document_not_in_the_archive_stay_as_they_are() -> None:
    prior = _manifest(removed=_record(status="removed"), gone=_record())

    assert with_commencement_source(prior, {"removed": _Source()}) == prior


def test_words_that_were_not_read_are_not_recorded_as_missing() -> None:
    prior = _manifest(law=_record())

    completed = with_commencement_source(prior, {"law": _Source(commencement_source=None)})

    assert completed == prior
    assert completed.documents["law"].commencement_source is None
