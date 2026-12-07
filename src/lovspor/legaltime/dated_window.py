"""#1134 R2 (#1179, #1180): the window manifest of the one approved identity, read from the pins.

``dated_window_2592.csv`` lists every pinned Lovtidend member (``lti/…``), whatever its refid or
path shape, that is published from 2020-04-24 through 2020-12-04, or undated, in
lovtidend-avd1-2001-2025.tar.bz2 and lovtidend-avd1-2026.tar.bz2 of the 2026-12-01 pins: member
path and sha256, paths and hashes only. On the pins that is 1,090 members, 107 laws (``nl-``)
and 983 regulations (``sf-``); none undated. The grant for FOR-2020-12-04-2592 stands only if the
window observed in the archives is exactly this set, byte for byte.

Regulations are pinned by their bytes and not scanned for another name (``dated_scan`` reads the
laws only): a regulation cannot retitle a statute, the owner ruling bars taking a title from a
regulation, any change to one or a new one in the window refuses through this manifest, and the
983 were read in review (rev8; the scan census in the PR). The audit counts them
(``DatedTitle.unscanned``), so the choice is visible.

The file's own sha256 is pinned here: a file edited without this module yields an empty
manifest, and an empty manifest refuses (``dated_titles.window_mismatch``).
"""

import hashlib
from importlib import resources

WINDOW_2592_FILE = "dated_window_2592.csv"
WINDOW_2592_SHA256 = "3599342a7c0da808e963aba6815ef7c5a50be8239509a79dc015b67a467ecdc0"


def parse_manifest(data: bytes, sha256: str) -> tuple[tuple[str, str], ...]:
    """The (member, sha256) rows of a manifest file; empty unless its bytes are the pinned ones."""
    if hashlib.sha256(data).hexdigest() != sha256:
        return ()
    rows = data.decode("utf-8").splitlines()[1:]
    return tuple((member, digest) for member, digest in (row.split(",") for row in rows))


WINDOW_2592: tuple[tuple[str, str], ...] = parse_manifest(
    resources.files(__package__).joinpath(WINDOW_2592_FILE).read_bytes(), WINDOW_2592_SHA256
)
