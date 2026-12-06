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
from lovspor.legaltime.archive import Evidence, collect, file_sha256
from lovspor.legaltime.dated_titles import APPROVED, reading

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
AUDITED = {
    NYNORSK,
    "lti/2005/nl-20050520-028.xml",
    "lti/2005/nl-20050617-087.xml",
    "lti/2005/nl-20051221-131.xml",
    "lti/2006/nl-20060630-053.xml",
    "lti/2007/nl-20070629-075.xml",
    "lti/2008/nl-20081212-094.xml",
    "lti/2011/nl-20110624-032.xml",
    "lti/2014/nl-20140829-062.xml",
    "lti/2015/nl-20150619-065.xml",
    "lti/2016/nl-20160617-053.xml",
    "lti/2016/nl-20160812-077.xml",
    "lti/2017/nl-20170616-054.xml",
    "lti/2020/nl-20201218-149.xml",
}

pytestmark = pytest.mark.skipif(not ARCHIVE.exists(), reason="no pinned Lovtidend archive")


@pytest.fixture(scope="module")
def evidence() -> Iterator[Evidence]:
    if file_sha256(ARCHIVE) != DIGEST:
        pytest.skip("the local archive is not the 2026-12-01 pin")
    yield collect(VOLD, [ARCHIVE], INDEX_CACHE)


def test_the_approved_member_verifies_against_the_pinned_bytes(evidence: Evidence) -> None:
    (record,) = evidence.dated_titles
    assert record.approval == APPROVED[0]
    assert record.check is None
    assert record.evidence is not None
    assert record.evidence.member_sha256 == APPROVED[0].member_sha256
    assert (NYNORSK, "straffeprosesslova") in {(c.member, c.name) for c in record.clauses}
    # Audited with provenance, all outside the window (#1169, #1173: every text and form is read):
    # 2004's part II intro, the nynorsk list of lti/2005/nl-20051221-131 (sha256 926797f8…),
    # nynorsk, genitive and abbreviated forms, and clauses after the act's number that carry
    # another name-like token (fail closed).
    assert {c.member for c in record.contradictions} == AUDITED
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
