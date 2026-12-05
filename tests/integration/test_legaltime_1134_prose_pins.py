"""#1134: every pinned prose sentence of ``retitle_prose`` is consulted on the pinned archive.

Runs only where the 2026-12-01 pinned Lovtidend archive sits in the gitignored cache, or in the
directory ``LOVSPOR_LEGALTIME_PINS`` names; a skip means the evidence was not replayed here, not a
pass. Raw Lovdata XML never enters the repository. An entry no title word of its cited members
reaches is dead (review of #1141, L3) and fails this test.
"""

import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from lovspor.legaltime import retitle
from lovspor.legaltime import retitle_templates as templates
from lovspor.legaltime.archive import file_sha256, read_members
from lovspor.legaltime.retitle_prose import PINNED_PROSE, PINNED_SENTENCES

ROOT = Path(__file__).resolve().parents[2]
PINS = Path(os.environ.get("LOVSPOR_LEGALTIME_PINS", ROOT / "data/cache/legaltime"))
ARCHIVE = PINS / "lovtidend-avd1-2001-2025.tar.bz2"
DIGEST = "1cacb4bf41a154099992d993eb88e01dd7d8a2a36933020fcb4f8ea6c45aa6d1"

pytestmark = pytest.mark.skipif(not ARCHIVE.exists(), reason="no pinned Lovtidend archive")


@pytest.fixture(scope="module")
def consulted() -> Iterator[set[str]]:
    if file_sha256(ARCHIVE) != DIGEST:
        pytest.skip("the local archive is not the 2026-12-01 pin")
    members = {f"lti/{m}.xml" for cited, _ in PINNED_PROSE for m in cited.split(", ")}
    found: set[str] = set()
    original = templates.new_text

    def spy(clause: str) -> bool:
        normalised = " ".join(clause.split())
        if normalised in PINNED_SENTENCES:
            found.add(normalised)
        return original(clause)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(templates, "new_text", spy)
        for document in read_members(ARCHIVE, members).values():
            retitle.retitled_acts(document)
    yield found


def test_every_pinned_prose_sentence_is_consulted(consulted: set[str]) -> None:
    assert sorted(PINNED_SENTENCES - consulted) == []
