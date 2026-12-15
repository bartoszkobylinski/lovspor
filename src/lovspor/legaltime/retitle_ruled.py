"""#1134 owner ruling R1 (2026-12-05): four pinned sentences that change a heading, not a title.

The owner revised the earlier "no stadnamn exception" ruling for exactly these four sentences of
the 2026-12-01 pins, after primary-source verification that each changes a provision's or a
chapter's heading and no act's title (docs/research/legal-time-replay-861-commencement-lists-
2026-11-30.md, "Owner ruling R1"). Nothing here is a pattern: a sentence counts only in its own
member, with that member's exact sha256, in its own part and at its own node, with its exact
text as the parser reads it (whitespace collapsed, ``text.collapse``). A republished member, a
moved node, or the same words anywhere else still fail closed (``retitle``). No other sentence
is ruled.
"""

from typing import NamedTuple

from lovspor.legaltime.document import Document


class RuledHeading(NamedTuple):
    """One sentence the owner ruled a heading change, where it was read in the pins."""

    member: str
    sha256: str  # the member's bytes as pinned on 2026-12-01
    part: int  # the part's position in the member
    node: int  # the node's position in its part
    sentence: str


RULED_HEADINGS: tuple[RuledHeading, ...] = (
    RuledHeading(  # item 146: § 7's new heading is "Gjenopning"
        "lti/2007/nl-20070126-003.xml",
        "b4b4df1486417a69f90a830cb7579f0e9368e24ea16cbfb0b8e2f83970c4a850",
        0,
        1870,
        "146. I lov 10. juni 2005 nr. 53 om endringar i lov 18. mai 1990 nr. 11 om stadnamn m.m. "
        "skal § 7 overskriften og første ledd første punktum lyde:",
    ),
    RuledHeading(  # part I of the amendment to lov 20. mai 2005 nr. 28 om straff
        "lti/2008/nl-20080307-004.xml",
        "cd9379f9431a9a9fb5ec65a42be23f369133b9fc2c24603ec279a438923e1e99",
        0,
        1,
        "I den alminnelige delen fjernes alle punktum i paragrafoverskriftene, og teksten i "
        "overskriften settes i kursiv.",
    ),
    RuledHeading(  # kapittel 9 item 3, lov 5. mai 1961 om grannegjerde, before § 14
        "lti/2013/nl-20130621-100.xml",
        "ee3a17294f04be75a27dad7580f94ac3ebe15f327f05795eeaf8964f16fbcfc7",
        9,
        84,
        "Overskrifta Gjerdeskjøn skal lyde:",
    ),
    RuledHeading(  # kapittel 9 item 7, lov 29. november 1968 um særlege råderettar, before § 18
        "lti/2013/nl-20130621-100.xml",
        "ee3a17294f04be75a27dad7580f94ac3ebe15f327f05795eeaf8964f16fbcfc7",
        9,
        133,
        "Overskrifta Skjøn blir endra til:",
    ),
)


def ruled_nodes(document: Document) -> set[tuple[int, int]]:
    """(part, node) of each ruled sentence this exact member holds where it was ruled."""
    found: set[tuple[int, int]] = set()
    for ruled in RULED_HEADINGS:
        if (ruled.member, ruled.sha256) != (document.member, document.sha256):
            continue
        nodes = document.parts[ruled.part].nodes if ruled.part < len(document.parts) else ()
        text = nodes[ruled.node].text if ruled.node < len(nodes) else ""
        if text == ruled.sentence:
            found.add((ruled.part, ruled.node))
    return found
