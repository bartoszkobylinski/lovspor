"""The research build reads Innst. O. headers; the default build never does.

`law_records(..., innst_o=False)` is the default since #1064: Innst. O. is read
only on the Besl. O. research opt-in. The research build must pass the opt-in,
or every header lacks its Innst. O. and discovery finds no hint. The law records
are observed by wrapping the real `law_records`, which still does all the work.
"""

import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import pytest

from lovspor.crosswalk import build as build_module
from lovspor.crosswalk.build import BuildOptions, build
from lovspor.crosswalk.contract import RESEARCH_SCHEMA_VERSION, SCHEMA_VERSION
from lovspor.legislative_chain import INNST_O_PARSER_VERSION
from tests.unit.crosswalk_support import PRODUCER
from tests.unit.test_crosswalk_besl_o_build import research_cache  # noqa: F401

ATTESTED = "LOV-2002-06-07-18"


def _built(cache: Path, options: BuildOptions, monkeypatch: pytest.MonkeyPatch) -> tuple:
    seen: list[dict[str, Any]] = []
    real = build_module.law_records

    def observed(*args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        laws = real(*args, **kwargs)
        seen.extend(laws)
        return laws

    monkeypatch.setattr(build_module, "law_records", observed)
    records = [json.loads(line) for line in build(cache, options).splitlines()]
    return {law["amending_lov_id"]: law for law in seen}, records


def _schemas(records: Iterable[dict[str, Any]]) -> set[str]:
    return {r["schema_version"] for r in records}


def test_the_research_build_reads_innst_o_and_names_its_parser(
    research_cache: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    laws, records = _built(research_cache, BuildOptions(PRODUCER, besl_o=True), monkeypatch)

    assert INNST_O_PARSER_VERSION == "innst-o-header-1"
    assert laws[ATTESTED]["parser_versions"]["lovtidend_innst_o"] == "innst-o-header-1"
    assert laws[ATTESTED]["header"]["innst_o"]
    assert _schemas(records) == {RESEARCH_SCHEMA_VERSION}


def test_the_default_build_reads_no_innst_o_and_stays_1_0_0_rc(
    research_cache: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    laws, records = _built(research_cache, BuildOptions(PRODUCER), monkeypatch)

    assert laws
    assert all("lovtidend_innst_o" not in law["parser_versions"] for law in laws.values())
    assert all("innst_o" not in law.get("header", {}) for law in laws.values())
    assert _schemas(records) == {SCHEMA_VERSION}
    assert "innst" not in json.dumps(records).lower()
