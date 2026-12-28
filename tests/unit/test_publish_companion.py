"""Companion JSON beside every page (ADR-0013 Decisions 3-4).

The envelope carries three separated identities: the document's
source_revision (its own last corpus commit), the page's
representation_hash (SHA-256 of the emitted HTML bytes, supplied by the
emitter), and no global corpus commit anywhere. Serialisation must be
deterministic bytes.
"""

import json

import pytest

from lovspor.publish.companion import (
    companion_json_bytes,
    document_companion,
    provision_companion,
)
from lovspor.publish.inventory import DocumentPlan, ProvisionRef
from lovspor.publish.pages import PageProvenance

PROVENANCE = PageProvenance(
    source_revision="ab388cbdeadbeef",
    xml_hash="c" * 64,
    renderer_version=8,
)


def _plan(**overrides: object) -> DocumentPlan:
    return DocumentPlan.model_validate(
        {
            "doc_id": "nl-20241220-096",
            "slug": "abortloven",
            "route": "lov",
            "title": "Lov om abort (abortloven)",
            "markdown_path": "lover/abortloven.md",
            "source_dataset": "gjeldende-lover",
            "xml_hash": "c" * 64,
            "renderer_version": 8,
            "language": "nb",
            "ref_id": "lov/2024-12-20-96",
            "retrieved_at": "2026-07-30T18:17:57+00:00",
            "date_in_force": "2025-06-01",
            "last_change_in_force": None,
            "provisions": (ProvisionRef(pid="1", heading_id="1", title="Formål"),),
            "duplicate_pids": {},
            **overrides,
        },
    )


class TestDocumentCompanion:
    def test_envelope_identity_and_source(self) -> None:
        doc = document_companion(_plan(), "Tekst.", PROVENANCE, "d" * 64)
        assert doc["schema_version"] == "1"
        assert doc["canonical_id"] == "nl-20241220-096"
        assert doc["canonical_url"] == "https://lovspor.no/lov/abortloven/"
        assert doc["type"] == "lov"
        assert doc["ref_id"] == "lov/2024-12-20-96"
        assert doc["text"] == "Tekst."
        assert doc["source"]["provider"] == "Lovdata"
        assert doc["source"]["dataset"] == "gjeldende-lover"
        assert doc["source"]["license"] == "NLOD 2.0"
        assert "transformert og strukturert av Lovspor" in doc["source"]["statement"]

    def test_provenance_separates_the_identities(self) -> None:
        doc = document_companion(_plan(), "Tekst.", PROVENANCE, "d" * 64)
        prov = doc["provenance"]
        assert prov["source_revision"] == "ab388cbdeadbeef"
        assert prov["representation_hash"] == "d" * 64
        assert prov["xml_hash"] == "c" * 64
        assert prov["renderer_version"] == 8
        assert prov["retrieved_at"] == "2026-07-30T18:17:57+00:00"
        assert "corpus_commit" not in prov

    def test_temporal_block_is_honest(self) -> None:
        doc = document_companion(_plan(), "Tekst.", PROVENANCE, "d" * 64)
        temporal = doc["temporal"]
        assert temporal["status"] == "current"
        assert temporal["date_in_force"] == "2025-06-01"
        assert "applicability" in temporal["note"]

    @pytest.mark.parametrize("words", ["Kongen bestemmer", "2027-01-01", ""])
    def test_the_words_about_the_start_are_quoted_and_not_judged(self, words: str) -> None:
        """The twin is built once and read for weeks, so it says no status of its own.

        ``commencement_about`` says whose the words and the dates are: a provision can start
        later than the act whose dates its twin carries.
        """
        plan = _plan(commencement_source=words)
        context = (plan, plan.provisions[0])

        for envelope in (
            document_companion(plan, "Tekst.", PROVENANCE, "d" * 64),
            provision_companion(context, "Tekst.", PROVENANCE, "d" * 64),
        ):
            assert envelope["temporal"] == {
                "status": "current",
                "date_in_force": "2025-06-01",
                "commencement_source": words,
                "commencement_about": "act_as_a_whole",
                "last_change_in_force": None,
                "note": "Current corpus state; not an applicability-at-date determination.",
            }

    def test_a_manifest_without_the_words_still_says_whose_the_dates_are(self) -> None:
        plan = _plan(last_change_in_force="2026-01-01")
        context = (plan, plan.provisions[0])

        for envelope in (
            document_companion(plan, "Tekst.", PROVENANCE, "d" * 64),
            provision_companion(context, "Tekst.", PROVENANCE, "d" * 64),
        ):
            assert envelope["temporal"] == {
                "status": "current",
                "date_in_force": "2025-06-01",
                "last_change_in_force": "2026-01-01",
                "commencement_about": "act_as_a_whole",
                "note": "Current corpus state; not an applicability-at-date determination.",
            }

    def test_no_fabricated_source_url(self) -> None:
        doc = document_companion(_plan(), "Tekst.", PROVENANCE, "d" * 64)
        assert "url" not in doc["source"]


class TestProvisionCompanion:
    def test_identity_text_and_parent_match_the_provision_page(self) -> None:
        plan = _plan()
        provision = plan.provisions[0]

        doc = provision_companion(
            (plan, provision),
            "### § 1. Formål\n\nTekst.",
            PROVENANCE,
            "e" * 64,
        )

        assert doc["canonical_id"] == "nl-20241220-096#paragraf-1"
        assert doc["canonical_url"] == ("https://lovspor.no/lov/abortloven/paragraf/1/")
        assert doc["type"] == "paragraf"
        assert doc["heading_id"] == "1"
        assert doc["title"] == "Formål"
        assert doc["text"] == "### § 1. Formål\n\nTekst."
        assert doc["links"] == {"parent": "https://lovspor.no/lov/abortloven/"}
        assert doc["provenance"]["representation_hash"] == "e" * 64

    def test_envelope_has_the_exact_public_schema_keys(self) -> None:
        plan = _plan()
        doc = provision_companion((plan, plan.provisions[0]), "Tekst.", PROVENANCE, "e" * 64)
        assert set(doc) == {
            "schema_version",
            "canonical_id",
            "canonical_url",
            "type",
            "ref_id",
            "slug",
            "title",
            "heading_id",
            "language",
            "text",
            "source",
            "provenance",
            "temporal",
            "links",
        }


class TestSerialisation:
    def test_bytes_are_deterministic_and_utf8(self) -> None:
        doc = document_companion(_plan(), "Tekst med æøå.", PROVENANCE, "d" * 64)
        first = companion_json_bytes(doc)
        second = companion_json_bytes(doc)
        assert first == second
        assert "æøå" in first.decode("utf-8")
        assert json.loads(first)["canonical_id"] == "nl-20241220-096"

    def test_keys_are_sorted(self) -> None:
        doc = document_companion(_plan(), "Tekst.", PROVENANCE, "d" * 64)
        parsed = json.loads(companion_json_bytes(doc))
        assert list(parsed) == sorted(parsed)

    def test_serialisation_has_canonical_unicode_and_one_space_indent(self) -> None:
        assert companion_json_bytes({"ø": {"b": 1}}) == b'{\n "\xc3\xb8": {\n  "b": 1\n }\n}\n'
