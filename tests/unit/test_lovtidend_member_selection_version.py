"""Which Lovtidend archive members are read for an act, versioned on its own (#1093).

`LOVTIDEND_MEMBER_SELECTION_VERSION` names the rule `read_lovtidend_members` uses
to keep or drop an archive member; `CHAIN_PARSER_VERSION` names how a kept
member's header identity is parsed. A new capture records the selection version
in its manifest. A capture written before the field existed is read as
`unknown` and is never given the current version or rewritten.

The pinned selection below is bound to the version: a change to the selector
that moves any pinned case fails it until the version is bumped and a new pinned
selection is added. A change that leaves every pinned case alone is not caught.
"""

import io
import tarfile
from pathlib import Path

import pytest
from pytest_httpx import HTTPXMock

from lovspor.crosswalk import capture as cap
from lovspor.crosswalk.build import BuildOptions, build
from lovspor.crosswalk.cache import (
    MEMBER_SELECTION,
    SELECTION_UNKNOWN,
    load_manifest,
    member_selection,
    write_manifest,
)
from lovspor.crosswalk.check import check
from lovspor.errors import ExtractionError
from lovspor.legislative_chain import (
    CHAIN_PARSER_VERSION,
    LOVTIDEND_MEMBER_SELECTION_VERSION,
    read_lovtidend_member,
    read_lovtidend_members,
)
from tests.unit.crosswalk_besl_o_support import LAWS, mock_besl_o_scenario
from tests.unit.crosswalk_support import COMMIT, PRODUCER, FakeClock, make_capture

VALID = "LOV-2003-01-10-3"
OTHER_LOV = "LOV-2004-02-02-4"
NO_LEGACY_ID = "LOV-2005-03-03-5"
BAD_XML = "LOV-2006-04-04-6"
SEVERAL = "LOV-2007-05-05-7"
OTHER_KIND = "LOV-2008-06-06-8"
LOWER_CASE = "LOV-2009-07-07-9"
NO_DASH = "LOV-2010-08-08-10"
NOT_A_FILE = "LOV-2011-09-09-11"
EMPTY_BODY = "LOV-2012-10-10-12"


def _header(legacy_id: str | None, slug: str) -> bytes:
    legacy = f'<dd class="legacyID">{legacy_id}</dd>' if legacy_id else ""
    return (
        '<html lang="no"><body><header class="documentHeader"><dl>'
        f'{legacy}<dd class="dokid">LTI/{slug}</dd>'
        f'<dd class="miscInformation">Lovvedtak 1 (2002-2003).</dd><dd class="refid">{slug}</dd>'
        "</dl></header></body></html>"
    ).encode()


# None is a tar member that is not a regular file (a directory with the act's name).
MEMBERS: dict[str, bytes | None] = {
    "lti/2003/nl-20030110-003.xml": _header(VALID, "lov/2003-01-10-3"),
    "lti/2003/sf-20030110-0003.xml": _header("FOR-2003-01-10-3", "forskrift/2003-01-10-3"),
    "lti/2004/nl-20040202-004.xml": _header("LOV-2004-02-02-5", "lov/2004-02-02-5"),
    "lti/2005/nl-20050303-005.xml": _header(None, "lov/2005-03-03-5"),
    "lti/2006/nl-20060404-006.xml": b"<html><body><header",
    "lti/2007/nl-20070505-007.xml": _header(SEVERAL, "lov/2007-05-05-7"),
    "lti/2007/sf-20070505-0007.xml": _header(SEVERAL, "lov/2007-05-05-7"),
    "lti/2008/nl-20080606-008.xml": _header(OTHER_KIND, "lov/2008-06-06-8"),
    "lti/2008/sf-20080606-0008.xml": _header("DIR-2008-06-06-8", "direktiv/2008-06-06-8"),
    "lti/2009/nl-20090707-009.xml": _header("lov-2009-07-07-9", "lov/2009-07-07-9"),
    "lti/2010/nl-20100808-010.xml": _header("LOV2010-08-08-10", "lov/2010-08-08-10"),
    "lti/2011/nl-20110909-011.xml": None,
    "lti/2011/sf-20110909-0011.xml": _header(NOT_A_FILE, "lov/2011-09-09-11"),
    "lti/2012/nl-20121010-012.xml": b"",
}

# One entry per selection version: the members each act keeps under it.
PINNED_SELECTION = {
    "lovtidend-member-selection-1": {
        VALID: ["lti/2003/nl-20030110-003.xml"],
        OTHER_LOV: ["lti/2004/nl-20040202-004.xml"],
        NO_LEGACY_ID: ["lti/2005/nl-20050303-005.xml"],
        BAD_XML: ["lti/2006/nl-20060404-006.xml"],
        SEVERAL: ["lti/2007/nl-20070505-007.xml", "lti/2007/sf-20070505-0007.xml"],
        OTHER_KIND: ["lti/2008/nl-20080606-008.xml"],
        LOWER_CASE: [],
        NO_DASH: [],
        NOT_A_FILE: ["lti/2011/sf-20110909-0011.xml"],
        EMPTY_BODY: ["lti/2012/nl-20121010-012.xml"],
    },
}


def _archive(path: Path) -> Path:
    with tarfile.open(path, "w:bz2") as tar:
        for name, body in MEMBERS.items():
            info = tarfile.TarInfo(name)
            if body is None:
                info.type = tarfile.DIRTYPE
                tar.addfile(info)
                continue
            info.size = len(body)
            tar.addfile(info, io.BytesIO(body))
    return path


# --- the version is bound to the selector's behaviour ------------------------------


def test_the_selection_version_is_its_own_constant() -> None:
    assert LOVTIDEND_MEMBER_SELECTION_VERSION == "lovtidend-member-selection-1"
    assert LOVTIDEND_MEMBER_SELECTION_VERSION != CHAIN_PARSER_VERSION


def test_the_selector_keeps_exactly_the_pinned_members_of_its_version(tmp_path: Path) -> None:
    """Changing what is kept needs a new version and a new pinned entry, never an edit."""
    archive = _archive(tmp_path / "a.tar.bz2")
    found = read_lovtidend_members(
        archive, list(PINNED_SELECTION[LOVTIDEND_MEMBER_SELECTION_VERSION])
    )
    selected = {law_id: [m.name for m in members] for law_id, members in found.items()}
    assert selected == PINNED_SELECTION[LOVTIDEND_MEMBER_SELECTION_VERSION]


def test_several_kept_candidates_are_never_chosen_between(tmp_path: Path) -> None:
    with pytest.raises(ExtractionError, match="Several Lovtidend members claim"):
        read_lovtidend_member(_archive(tmp_path / "a.tar.bz2"), SEVERAL)


# --- a new capture records it ------------------------------------------------------


def test_a_new_capture_records_the_selection_version(tmp_path: Path, httpx_mock: HTTPXMock) -> None:
    cache = make_capture(tmp_path, httpx_mock)
    manifest = load_manifest(cache)
    assert manifest[MEMBER_SELECTION] == LOVTIDEND_MEMBER_SELECTION_VERSION
    assert member_selection(manifest) == LOVTIDEND_MEMBER_SELECTION_VERSION
    assert MEMBER_SELECTION not in manifest["scope"]


def test_a_besl_o_capture_records_the_selection_version(
    tmp_path: Path, httpx_mock: HTTPXMock
) -> None:
    mock_besl_o_scenario(httpx_mock)
    clock = FakeClock()
    pacer = cap.Pacer(tmp_path / "progress.log", clock=clock, sleep=clock.sleep)
    manifest = cap.capture_with_besl_o(tmp_path / "c", LAWS, COMMIT, cap.Sources(pacer=pacer))
    assert manifest[MEMBER_SELECTION] == LOVTIDEND_MEMBER_SELECTION_VERSION
    assert load_manifest(tmp_path / "c")[MEMBER_SELECTION] == LOVTIDEND_MEMBER_SELECTION_VERSION


# --- a capture from before the field ------------------------------------------------


def _without_selection(cache: Path) -> Path:
    """The capture as it was written before #1093: no selection version at all."""
    manifest = load_manifest(cache)
    del manifest[MEMBER_SELECTION]
    write_manifest(cache, manifest)
    return cache


def test_a_capture_without_the_field_reads_as_unknown(
    tmp_path: Path, httpx_mock: HTTPXMock
) -> None:
    manifest = load_manifest(_without_selection(make_capture(tmp_path, httpx_mock)))
    assert SELECTION_UNKNOWN == "unknown"
    assert member_selection(manifest) == SELECTION_UNKNOWN


def test_reading_an_old_capture_never_rewrites_its_manifest(
    tmp_path: Path, httpx_mock: HTTPXMock
) -> None:
    cache = _without_selection(make_capture(tmp_path, httpx_mock))
    before = (cache / "capture-manifest.json").read_bytes()
    data = build(cache, BuildOptions(producer_commit=PRODUCER))
    assert check(data, cache=cache).passed
    member_selection(load_manifest(cache))
    assert (cache / "capture-manifest.json").read_bytes() == before


def test_the_recorded_version_does_not_change_the_build(
    tmp_path: Path, httpx_mock: HTTPXMock
) -> None:
    cache = make_capture(tmp_path, httpx_mock)
    with_field = build(cache, BuildOptions(producer_commit=PRODUCER))
    assert build(_without_selection(cache), BuildOptions(producer_commit=PRODUCER)) == with_field
