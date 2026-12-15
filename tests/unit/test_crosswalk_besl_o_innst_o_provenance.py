"""E18.25 F1/F2: the Innst. O. reading is bound to its parser version, end to end.

F2: the research law record names the Innst. O. parser whenever that parser ran,
also when it found nothing, so "the header cites no Innst. O." (a true `no_hint`)
is told apart from "the Innst. O. was never read". A Besl. O. discovery over a law
record built without the opt-in refuses instead of reporting a misleading
`no_hint`.

F1: the `decision_hint` identity (`besl-o-discovery-4`) carries the Innst. O.
parser version that produced its proposals, so a new Innst. O. parser version can
never keep the same parsed identity, and the final JSONL binds the header's
interpretation to its version through `parsed_identity_sha256`.
"""

import json
from pathlib import Path
from typing import Any

import pytest

from lovspor.crosswalk import cache
from lovspor.crosswalk.besl_o import besl_o_discovery, besl_o_evidence, innst_o_version
from lovspor.crosswalk.build import BuildOptions, build
from lovspor.crosswalk.cache import law_records, load_manifest
from lovspor.crosswalk.errors import CrosswalkError
from lovspor.crosswalk.identity import besl_o_hint_identity, identity_sha256
from lovspor.legislative_chain import INNST_O_PARSER_VERSION
from lovspor.stortinget_besl_o import BESL_O_DISCOVERY_PARSER_VERSION
from tests.unit.crosswalk_besl_o_support import EXPECTED, LAWS
from tests.unit.crosswalk_support import PRODUCER
from tests.unit.test_crosswalk_besl_o_build import research_cache  # noqa: F401
from tests.unit.test_crosswalk_capture_shapes import _ARCHIVE, LAW
from tests.unit.test_crosswalk_innst_o_opt_in import _member

NO_INNST = "Ot.prp.nr.9 (2002-2003) og Besl.O.nr.80 (2002-2003)."
WITH_INNST = "Ot.prp.nr.35 (2001-2002), Innst.O.nr.30 (2001-2002) og Besl.O.nr.45 (2001-2002)."
TRUE_NO_HINT = "LOV-2003-05-23-34"
ATTESTED = "LOV-2002-06-07-18"


def _record(misc: str, **opt_in: bool) -> dict[str, Any]:
    return cache.law_record(LAW, [(_ARCHIVE, _member(misc))], **opt_in)


def _records(data: bytes) -> dict[str, dict[str, Any]]:
    return {r["amending_lov_id"]: r for r in map(json.loads, data.splitlines())}


def _hints(record: dict[str, Any]) -> list[dict[str, Any]]:
    return [e for e in record["evidence"] if e["role"] == "decision_hint"]


# --- F2: a parser that ran and found nothing vs a parser that never ran -------------


def test_a_research_header_without_innst_o_still_names_the_parser_that_read_it() -> None:
    record = _record(NO_INNST, innst_o=True)
    assert record["header"]["innst_o"] == []
    assert record["parser_versions"]["lovtidend_innst_o"] == INNST_O_PARSER_VERSION


def test_the_default_header_without_innst_o_is_unchanged() -> None:
    record = _record(NO_INNST)
    assert "innst_o" not in record["header"]
    assert "lovtidend_innst_o" not in record["parser_versions"]


def test_a_discovery_over_a_record_built_without_the_opt_in_refuses(tmp_path: Path) -> None:
    for misc in (NO_INNST, WITH_INNST):
        law = _record(misc)
        with pytest.raises(CrosswalkError, match="Innst. O. was not read"):
            besl_o_discovery(tmp_path, {"stortinget": []}, law)


def test_innst_o_without_the_parser_version_is_refused(tmp_path: Path) -> None:
    law = _record(WITH_INNST, innst_o=True)
    del law["parser_versions"]["lovtidend_innst_o"]
    assert law["header"]["innst_o"]
    with pytest.raises(CrosswalkError, match="Innst. O. was not read"):
        innst_o_version(law)
    with pytest.raises(CrosswalkError, match="Innst. O. was not read"):
        besl_o_discovery(tmp_path, {"stortinget": []}, law)


def test_the_parser_version_without_innst_o_is_refused(tmp_path: Path) -> None:
    law = _record(WITH_INNST, innst_o=True)
    del law["header"]["innst_o"]
    assert law["parser_versions"]["lovtidend_innst_o"] == INNST_O_PARSER_VERSION
    with pytest.raises(CrosswalkError, match="Innst. O. was not read"):
        innst_o_version(law)
    with pytest.raises(CrosswalkError, match="Innst. O. was not read"):
        besl_o_discovery(tmp_path, {"stortinget": []}, law)


def test_an_empty_innst_o_read_with_its_version_is_accepted() -> None:
    law = _record(NO_INNST, innst_o=True)
    assert law["header"]["innst_o"] == []
    assert innst_o_version(law) == INNST_O_PARSER_VERSION


def test_a_true_no_hint_still_resolves_to_no_hint(research_cache: Path) -> None:  # noqa: F811
    manifest = load_manifest(research_cache)
    (law,) = law_records(research_cache, manifest["lovdata"], [TRUE_NO_HINT], innst_o=True)
    assert law["header"]["innst_o"] == []
    found = besl_o_discovery(research_cache, manifest, law)
    assert found is not None
    assert found["outcome"] == "no_hint"
    assert found["innst_o_parser_version"] == INNST_O_PARSER_VERSION


def test_the_discovery_names_the_version_the_record_was_read_with(
    research_cache: Path,  # noqa: F811
) -> None:
    manifest = load_manifest(research_cache)
    (law,) = law_records(research_cache, manifest["lovdata"], [ATTESTED], innst_o=True)
    law["parser_versions"]["lovtidend_innst_o"] = "innst-o-header-9"
    found = besl_o_discovery(research_cache, manifest, law)
    assert found is not None
    assert found["innst_o_parser_version"] == "innst-o-header-9"


# --- F1: the hint identity is bound to the Innst. O. parser version -----------------


def test_the_hint_identity_carries_the_innst_o_parser_version() -> None:
    proposals = [{"innst_o": {"session_id": "2001-2002", "number": 30}, "sak_ids": [23063]}]
    found = besl_o_hint_identity("2001-2002", proposals, "innst-o-header-1")
    assert found == {
        "session_id": "2001-2002",
        "innst_o_parser_version": "innst-o-header-1",
        "proposals": proposals,
    }


def test_another_innst_o_parser_version_never_keeps_the_hint_identity() -> None:
    proposals = [{"innst_o": {"session_id": "2001-2002", "number": 30}, "sak_ids": [23063]}]
    one, two = (
        identity_sha256(besl_o_hint_identity("2001-2002", proposals, version))
        for version in ("innst-o-header-1", "innst-o-header-2")
    )
    assert one != two


def test_the_discovery_version_moves_with_the_innst_o_parser_version() -> None:
    """Bumping the Innst. O. parser is a new hint identity: bump both together."""
    assert (BESL_O_DISCOVERY_PARSER_VERSION, INNST_O_PARSER_VERSION) == (
        "besl-o-discovery-4",
        "innst-o-header-1",
    )


def _found(version: str) -> dict[str, Any]:
    listing = {
        "key": "2001-2002",
        "source_url": "https://data.stortinget.no/eksport/saker?sesjonid=2001-2002",
        "sha256": "a" * 64,
        "retrieved_at": "2026-11-29T12:00:00+00:00",
        "error": None,
        "proposals": [{"innst_o": {"session_id": "2001-2002", "number": 30}, "sak_ids": [23063]}],
    }
    case = {
        "sak_id": 23063,
        "typed_besl_o": [],
        "source_url": "https://data.stortinget.no/eksport/sak?sakid=23063",
        "sha256": "b" * 64,
        "retrieved_at": "2026-11-29T12:00:00+00:00",
        "parser_version": "sak-besl-o-1",
    }
    return {
        "listings": [listing],
        "cases": [case],
        "parser_version": BESL_O_DISCOVERY_PARSER_VERSION,
        "innst_o_parser_version": version,
    }


def test_the_hint_evidence_hashes_the_innst_o_version_it_was_read_with() -> None:
    one, two = (besl_o_evidence(_found(v), True)[0] for v in ("innst-o-header-1", "x-2"))
    assert one["body_sha256"] == two["body_sha256"]
    assert one["parser_version"] == two["parser_version"] == "besl-o-discovery-4"
    assert one["parsed_identity_sha256"] != two["parsed_identity_sha256"]


def test_the_final_jsonl_binds_every_hint_to_the_innst_o_reading(
    research_cache: Path,  # noqa: F811
) -> None:
    records = _records(build(research_cache, BuildOptions(PRODUCER, besl_o=True)))
    manifest = load_manifest(research_cache)
    laws = law_records(research_cache, manifest["lovdata"], LAWS, innst_o=True)
    hints = [h for r in records.values() for h in _hints(r)]
    assert hints
    assert {h["parser_version"] for h in hints} == {"besl-o-discovery-4"}
    by_id = {law["amending_lov_id"]: law for law in laws}
    for law_id, record in records.items():
        for hint in _hints(record):
            found = besl_o_discovery(research_cache, manifest, by_id[law_id])
            assert found is not None
            key = hint["upstream_id"].removeprefix("saker/")
            (listing,) = (x for x in found["listings"] if x["key"] == key)
            identity = besl_o_hint_identity(
                listing["key"], listing["proposals"], INNST_O_PARSER_VERSION
            )
            assert hint["parsed_identity_sha256"] == identity_sha256(identity)


def test_no_outcome_moves_and_no_attested_is_false(research_cache: Path) -> None:  # noqa: F811
    records = _records(build(research_cache, BuildOptions(PRODUCER, besl_o=True)))
    for law_id, (status, code, sak) in EXPECTED.items():
        record = records[law_id]
        assert (record["status"], record.get("reason_code"), record["sak_id"]) == (
            status,
            code,
            sak,
        ), law_id
