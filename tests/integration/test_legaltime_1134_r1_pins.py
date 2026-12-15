"""#1134 owner ruling R1 (2026-12-05) on the pinned archive: each ruled sentence is where it was
ruled, in the member bytes it was ruled on, and those members untitle no act but their own-title
instructions' acts.

Runs only where the 2026-12-01 pinned Lovtidend archive sits in the gitignored cache, or in the
directory ``LOVSPOR_LEGALTIME_PINS`` names; a skip means the evidence was not replayed here, not a
pass. Raw Lovdata XML never enters the repository.
"""

import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from lovspor.legaltime import retitle
from lovspor.legaltime.archive import file_sha256, read_members
from lovspor.legaltime.document import Document
from lovspor.legaltime.retitle_ruled import RULED_HEADINGS, ruled_nodes

ROOT = Path(__file__).resolve().parents[2]
PINS = Path(os.environ.get("LOVSPOR_LEGALTIME_PINS", ROOT / "data/cache/legaltime"))
ARCHIVE = PINS / "lovtidend-avd1-2001-2025.tar.bz2"
DIGEST = "1cacb4bf41a154099992d993eb88e01dd7d8a2a36933020fcb4f8ea6c45aa6d1"
# What each ruled member still untitles: lti/2007/nl-20070126-003 has two "Lovens tittel skal
# lyde:" instructions, items 9 (lov/1918-08-14-2) and 97 (lov/1992-06-26-86).
STILL_RETITLED = {
    "lti/2007/nl-20070126-003.xml": {"lov/1918-08-14-2", "lov/1992-06-26-86"},
    "lti/2008/nl-20080307-004.xml": set(),
    "lti/2013/nl-20130621-100.xml": set(),
}

pytestmark = pytest.mark.skipif(not ARCHIVE.exists(), reason="no pinned Lovtidend archive")


@pytest.fixture(scope="module")
def members() -> Iterator[dict[str, Document]]:
    if file_sha256(ARCHIVE) != DIGEST:
        pytest.skip("the local archive is not the 2026-12-01 pin")
    yield read_members(ARCHIVE, {ruled.member for ruled in RULED_HEADINGS})


def test_every_ruled_sentence_is_found_where_it_was_ruled(members: dict[str, Document]) -> None:
    for ruled in RULED_HEADINGS:
        document = members[ruled.member]
        assert document.sha256 == ruled.sha256
        assert (ruled.part, ruled.node) in ruled_nodes(document)


def test_the_ruled_members_untitle_only_their_own_title_instructions_acts(
    members: dict[str, Document],
) -> None:
    found = {name: retitle.retitled_acts(document) for name, document in members.items()}
    assert found == STILL_RETITLED
