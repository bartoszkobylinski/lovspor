"""#1134 owner ruling R2 (revised 2026-12-06) on the pinned archive: the one approved identity
verifies against the real member bytes and dates lov/2020-12-04-135's operations through
FOR-2020-12-04-2592; the 2004 nynorsk intro is audited and refuses nothing.

Runs only where the 2026-12-01 pinned Lovtidend archive sits in the gitignored cache, or in the
directory ``LOVSPOR_LEGALTIME_PINS`` names; a skip means the evidence was not replayed here, not a
pass. The archive index is cached under the gitignored ``data/cache`` (never beside the pins).
Raw Lovdata XML never enters the repository.
"""

import os
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest

from lovspor.legaltime import run
from lovspor.legaltime.archive import (
    Evidence,
    collect,
    file_sha256,
    index_archive,
    window_members,
)
from lovspor.legaltime.dated_titles import APPROVED, reading
from lovspor.legaltime.dated_window import WINDOW_2592

ROOT = Path(__file__).resolve().parents[2]
PINS = Path(os.environ.get("LOVSPOR_LEGALTIME_PINS", ROOT / "data/cache/legaltime"))
ARCHIVE = PINS / "lovtidend-avd1-2001-2025.tar.bz2"
DIGEST = "1cacb4bf41a154099992d993eb88e01dd7d8a2a36933020fcb4f8ea6c45aa6d1"
INDEX_CACHE = ROOT / "data/cache/legaltime-index"
VOLD = "lov/2001-04-20-13"
STRPL = "lov/1981-05-22-25"
TARGET = "lti/2020/sf-20201204-2592.xml"
NYNORSK = "lti/2004/nl-20040702-061.xml"
WINDOW = (date(2020, 4, 24), date(2020, 12, 4))
AUDITED_MEMBERS = 127  # #1178, #1179: laws listing the act with candidates outside the shapes

pytestmark = pytest.mark.skipif(not ARCHIVE.exists(), reason="no pinned Lovtidend archive")


@pytest.fixture(scope="module")
def evidence() -> Iterator[Evidence]:
    if file_sha256(ARCHIVE) != DIGEST:
        pytest.skip("the local archive is not the 2026-12-01 pin")
    yield collect(VOLD, [ARCHIVE], INDEX_CACHE)


def test_the_approved_member_verifies_against_the_pinned_bytes(evidence: Evidence) -> None:
    (record,) = evidence.dated_titles
    assert record.approval == APPROVED[0]
    assert record.check is None  # the bytes and the window manifest (#1179) both verify
    assert record.unscanned == 983  # #1180: the window's regulations, pinned by bytes, not scanned
    assert [
        b for b in record.blockers if b.reason != "retitles the act"
    ] == []  # #1181: none unseen
    assert window_members([(ARCHIVE, index_archive(ARCHIVE, INDEX_CACHE))], APPROVED[0]) == tuple(
        sorted(WINDOW_2592)
    )
    assert record.evidence is not None
    assert record.evidence.member_sha256 == APPROVED[0].member_sha256
    assert (NYNORSK, "straffeprosesslova") in {(c.member, c.name) for c in record.clauses}
    # Audited with provenance, all outside the window (#1169, #1173, #1178: every candidate
    # outside the pinned shapes is listed): 2004's nynorsk part II intro and 2005's list among them.
    members = {c.member for c in record.contradictions}
    assert len(members) == AUDITED_MEMBERS
    assert {NYNORSK, "lti/2005/nl-20051221-131.xml"} <= members
    assert not any(
        c.published is None or WINDOW[0] <= c.published.date() <= WINDOW[1]
        for c in record.contradictions
    )


def test_the_target_decision_alone_reads_the_identity(evidence: Evidence) -> None:
    (record,) = evidence.dated_titles
    readings = {d.member: reading(record, d) for d in evidence.decisions}
    assert (readings[TARGET].name, readings[TARGET].refusal) == ("straffeprosessloven", None)
    assert {r.name for member, r in readings.items() if member != TARGET} <= {None}


def test_the_target_dates_voldsoffererstatningsloven_s_operation(evidence: Evidence) -> None:
    events = [e for e in run.events_for(evidence) if e.law == "lov/2020-12-04-135"]
    assert [(e.timing.status, e.timing.effective) for e in events] == [("dated", date(2020, 12, 4))]
    assert events[0].timing.proofs[-1].member == TARGET
    assert run.decisions_for(evidence).dated_titles[0].act == STRPL
