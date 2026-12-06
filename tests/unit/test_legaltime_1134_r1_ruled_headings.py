"""#1134 owner ruling R1 (2026-12-05): four pinned sentences change a heading, never a title.

The owner revised the "no stadnamn exception" ruling for exactly lti/2007/nl-20070126-003 #1870,
lti/2008/nl-20080307-004 #1 and lti/2013/nl-20130621-100 #84 and #133, after primary-source
verification that each changes a provision's or a chapter's heading. Each classification holds
only in its own member, with that member's pinned sha256, at its own part and node, with its exact
words. The same words anywhere else, a republished member, a moved node, and every near-identical
sentence (lti/2025/nl-20250620-088, another named heading) still fail closed.

The sentences, digests and positions are copied from the 2026-12-01 pins here, independently of
``retitle_ruled``; the members around them are synthetic in the pinned shape and padded so the
sentence sits at its pinned node.
"""

from typing import NamedTuple

import pytest

from lovspor.legaltime import retitle
from lovspor.legaltime.document import Document, Node, Part, parse_document
from lovspor.legaltime.instructions import interpret
from lovspor.legaltime.retitle_ruled import ruled_nodes
from tests.unit.test_legaltime_1134_amended_act_titles import STRL, _header

STADNAMN_AMENDER = "lov/2005-06-10-53"
DISKRIMINERING = "lov/2005-06-10-40"
GJERDE = "lov/1961-05-05"
RADERETT = "lov/1968-11-29"
OTHER_DIGEST = "0" * 64


class Pinned(NamedTuple):
    member: str
    sha256: str
    part: int
    node: int
    sentence: str
    before: tuple[str, ...]  # the pinned nodes right before it, the item intro first
    after: tuple[str, ...]  # its new text and what follows
    changes: tuple[str, ...]


STADNAMN = Pinned(
    "lti/2007/nl-20070126-003.xml",
    "b4b4df1486417a69f90a830cb7579f0e9368e24ea16cbfb0b8e2f83970c4a850",
    0,
    1870,
    "146. I lov 10. juni 2005 nr. 53 om endringar i lov 18. mai 1990 nr. 11 om stadnamn m.m. skal "
    "§ 7 overskriften og første ledd første punktum lyde:",
    (
        "145. I lov 10. juni 2005 nr. 40 om Likestillings- og diskrimineringsombudet og "
        "Likestillings- og diskrimineringsnemnda (diskrimineringsombudsloven) gjøres følgende "
        "endringer:",
        "§ 12 første ledd tredje punktum skal lyde:",
        "Forvaltningsloven § 27 b annet punktum gjelder tilsvarende.",
    ),
    (
        "Gjenopning",
        "Ei sak kan bli gjenopna av dei som er nemnde i § 5 bokstav a til d, dersom det kjem til "
        "nye opplysningar.",
    ),
    (STRL, STADNAMN_AMENDER, DISKRIMINERING),
)
PUNKTUM = Pinned(
    "lti/2008/nl-20080307-004.xml",
    "cd9379f9431a9a9fb5ec65a42be23f369133b9fc2c24603ec279a438923e1e99",
    0,
    1,
    "I den alminnelige delen fjernes alle punktum i paragrafoverskriftene, og teksten i "
    "overskriften settes i kursiv.",
    ("Lov 20. mai 2005 nr. 28 om straff endres slik:",),
    ("§ 3 nytt annet ledd skal lyde:", "Ny tekst."),
    (STRL,),
)
GJERDESKJON = Pinned(
    "lti/2013/nl-20130621-100.xml",
    "ee3a17294f04be75a27dad7580f94ac3ebe15f327f05795eeaf8964f16fbcfc7",
    9,
    84,
    "Overskrifta Gjerdeskjøn skal lyde:",
    (
        "3. I lov 5. mai 1961 om grannegjerde skal det gjerast slike endringar:",
        "§ 10 første ledd skal lyde:",
        "Ny tekst.",
    ),
    ("Avgjerd om gjerdehald", "§ 14 skal lyde:", "Ny tekst."),
    (STRL, GJERDE),
)
SKJON = Pinned(
    "lti/2013/nl-20130621-100.xml",
    "ee3a17294f04be75a27dad7580f94ac3ebe15f327f05795eeaf8964f16fbcfc7",
    9,
    133,
    "Overskrifta Skjøn blir endra til:",
    (
        "7. I lov 29. november 1968 um særlege råderettar over framand eigedom skal det gjerast "
        "slike endringar:",
        "§ 7 andre ledd første punktum skal lyde:",
        "I slike høve skal eigaren, svara vederlag i jord, rettar eller pengar.",
    ),
    ("Avgjerd om omskiping, avskiping eller utvising", "§ 18 skal lyde:", "Ny tekst."),
    (STRL, RADERETT),
)
RULED = (STADNAMN, PUNKTUM, GJERDESKJON, SKJON)
_BLANK = Node(kind="paragraph", css_class="defaultP", text="")


def _member(pin: Pinned) -> Document:
    """A member at ``pin``'s path and sha256 holding its sentence at its part and node, the pinned
    neighbours around it; ``pin._replace`` moves, renames or rewords it."""
    texts = (*pin.before, pin.sentence, *pin.after)
    body = "".join(f'<article class="defaultP">{t}</article>' for t in texts)
    head = _header(pin.changes[-1], "Lov om endringer", "2010-01-01 12:00", pin.changes)
    raw = f'{head}<section class="section"><h2>I</h2>{body}</section></main></body></html>'
    document = parse_document(raw.encode(), pin.member)
    (part,) = document.parts
    nodes = (*(_BLANK,) * (pin.node - len(pin.before)), *part.nodes)
    parts = (*(Part(label="", nodes=()),) * pin.part, Part(label=part.label, nodes=nodes))
    return document.model_copy(update={"sha256": pin.sha256, "parts": parts})


def _every(document: Document) -> set[str]:
    """Fail closed: every act the law changes and every act an operation is attributed to."""
    acts = {op.act for op in interpret(document).operations if op.act}
    return set(document.header.changes_to_documents) | acts


def _ids(pin: Pinned) -> str:
    return f"{pin.member[4:-4]}#{pin.node}"


@pytest.mark.parametrize("pin", RULED, ids=_ids)
def test_a_ruled_sentence_in_its_pinned_member_untitles_nothing(pin: Pinned) -> None:
    """R1: the sentence changes a heading. Before the ruling it untitled every act of the law,
    straffeloven included."""
    document = _member(pin)
    assert document.parts[pin.part].nodes[pin.node].text == pin.sentence
    assert retitle.retitled_acts(document) == set()


@pytest.mark.parametrize("pin", RULED, ids=_ids)
@pytest.mark.parametrize(
    "change",
    [
        {"sha256": OTHER_DIGEST},  # the member republished with other bytes
        {"member": "lti/2025/nl-20250620-088.xml"},  # the same words in another member
        {"member": "lti/2017/nl-20170621-091.xml"},
    ],
    ids=["republished", "2025-088", "2017-091"],
)
def test_a_ruled_sentence_outside_its_pinned_member_still_fails_closed(
    pin: Pinned, change: dict[str, str]
) -> None:
    document = _member(pin._replace(**change))
    assert retitle.retitled_acts(document) >= _every(document) | {STRL}


@pytest.mark.parametrize("pin", RULED, ids=_ids)
@pytest.mark.parametrize("where", [{"node": 1}, {"part": 1}], ids=["node", "part"])
def test_a_ruled_sentence_moved_in_its_member_still_fails_closed(
    pin: Pinned, where: dict[str, int]
) -> None:
    """The same member and digest, the sentence one node or one part further on."""
    moved = pin._replace(**{key: getattr(pin, key) + step for key, step in where.items()})
    document = _member(moved)
    assert retitle.retitled_acts(document) >= _every(document) | {STRL}


NEAR = [
    # lti/2025/nl-20250620-088 part I #1: a heading wording the ruling does not cover
    (PUNKTUM, "I følgende paragrafer oppheves punktumet i paragrafoverskriften:"),
    (PUNKTUM, PUNKTUM.sentence + " Lovens tittel skal lyde:"),
    (PUNKTUM, PUNKTUM.sentence.replace("den alminnelige delen", "den spesielle delen")),
    (GJERDESKJON, "Overskrifta Skjønn skal lyde:"),  # another named heading
    (GJERDESKJON, "Overskrifta Gjerdeskjøn blir endra til:"),
    (GJERDESKJON, "Overskrifta Gjerdeskjøn og § 14 skal lyde:"),
    (SKJON, "Overskrifta Skjøn skal lyde:"),
    (SKJON, "Tittelen Skjøn blir endra til:"),
    (STADNAMN, STADNAMN.sentence.replace("§ 7 overskriften", "tittelen")),
    (STADNAMN, STADNAMN.sentence.replace("146. ", "")),
]


@pytest.mark.parametrize(("pin", "sentence"), NEAR)
def test_a_near_identical_sentence_at_a_ruled_node_still_fails_closed(
    pin: Pinned, sentence: str
) -> None:
    """Exact words only: no pattern grows out of the ruling."""
    document = _member(pin._replace(sentence=sentence))
    assert retitle.retitled_acts(document) >= _every(document) | {STRL}


def test_the_ruling_exempts_only_its_node_never_the_member() -> None:
    """An own-title instruction elsewhere in a ruled member still untitles its act."""
    pin = GJERDESKJON._replace(after=(*GJERDESKJON.after, "Lovens tittel skal lyde:",
                                      "Lov om grannegjerde (grannegjerdelova)"))  # fmt: skip
    assert retitle.retitled_acts(_member(pin)) == {GJERDE}


def test_the_ruling_matches_the_parsed_text_whatever_the_markup_s_whitespace() -> None:
    """The parser collapses line breaks and double spaces, so the node holds the ruled text."""
    spaced = SKJON._replace(sentence="Overskrifta  Skjøn\nblir endra til:")
    assert retitle.retitled_acts(_member(spaced)) == set()


@pytest.mark.parametrize("pin", RULED, ids=_ids)
def test_a_ruled_member_ending_before_its_ruled_part_or_node_is_read_without_error(
    pin: Pinned,
) -> None:
    """A member with the pinned path and digest but fewer parts or nodes: nothing to exempt."""
    document = _member(pin)
    part = document.parts[pin.part]
    cut = part.model_copy(update={"nodes": part.nodes[: pin.node]})
    for parts in (document.parts[: pin.part], (*document.parts[: pin.part], cut)):
        assert retitle.retitled_acts(document.model_copy(update={"parts": parts})) == set()


def test_both_ruled_sentences_of_one_member_are_exempt_together() -> None:
    """lti/2013/nl-20130621-100 holds #84 and #133 in the same part: each is ruled, not only the
    first one found."""
    first, second = _member(GJERDESKJON), _member(SKJON)
    start = SKJON.node - len(SKJON.before)
    head = first.parts[GJERDESKJON.part].nodes
    nodes = (*head, *(_BLANK,) * (start - len(head)), *second.parts[SKJON.part].nodes[start:])
    part = first.parts[GJERDESKJON.part].model_copy(update={"nodes": nodes})
    changes = tuple(sorted({*GJERDESKJON.changes, *SKJON.changes}))
    header = first.header.model_copy(update={"changes_to_documents": changes})
    both = first.model_copy(update={"parts": (*first.parts[:-1], part), "header": header})
    assert retitle.retitled_acts(both) == set()


@pytest.mark.parametrize("changed", [GJERDESKJON, SKJON], ids=_ids)
def test_each_2013_ruling_is_checked_independently(changed: Pinned) -> None:
    """Changing either sentence leaves only the other exact sentence exempt."""
    first, second = _member(GJERDESKJON), _member(SKJON)
    nodes = list(first.parts[GJERDESKJON.part].nodes)
    nodes.extend([_BLANK] * (SKJON.node + 1 - len(nodes)))
    nodes[SKJON.node] = second.parts[SKJON.part].nodes[SKJON.node]
    nodes[changed.node] = nodes[changed.node].model_copy(update={"text": changed.sentence + "!"})
    part = first.parts[GJERDESKJON.part].model_copy(update={"nodes": tuple(nodes)})
    document = first.model_copy(update={"parts": (*first.parts[:-1], part)})
    remaining = SKJON if changed == GJERDESKJON else GJERDESKJON
    assert ruled_nodes(document) == {(remaining.part, remaining.node)}


def test_an_own_title_at_a_ruled_node_number_in_another_part_still_untitles() -> None:
    """lti/2008/nl-20080307-004 rules part I #1 only: an own-title instruction at #1 of the next
    part is read as ever."""
    vold = "lov/2001-04-20-13"
    second = (
        "I lov 20. april 2001 nr. 13 om erstatning fra staten gjøres følgende endringer:",
        "Lovens tittel skal lyde:",
        "Lov om noe annet (annetloven)",
    )
    parts = "".join(
        f'<section class="section"><h2>{label}</h2>'
        + "".join(f'<article class="defaultP">{t}</article>' for t in texts)
        + "</section>"
        for label, texts in (
            ("I", (*PUNKTUM.before, PUNKTUM.sentence, *PUNKTUM.after)),
            ("II", second),
        )
    )
    head = _header("lov/2008-03-07-4", "Lov om endringer", "2008-03-07 12:00", (STRL, vold))
    document = parse_document(f"{head}{parts}</main></body></html>".encode(), PUNKTUM.member)
    document = document.model_copy(update={"sha256": PUNKTUM.sha256})
    assert document.parts[1].nodes[PUNKTUM.node].text == "Lovens tittel skal lyde:"
    assert retitle.retitled_acts(document) == {vold}
