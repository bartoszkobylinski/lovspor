"""#1207: a section is never proven on text the ledd reader did not take.

The reader takes a section's ledd from its direct ``legalP``/``numberedLegalP`` children (and
a ``defaultP`` right after a list). Text anywhere else in the article — a ``document-change``
wrapper, a sibling ``defaultP`` instruction, a bare list, a table — is no ledd. When both the
replay and the oracle lose the same text, they agree on what is left, and the verifier used to
call that `exact_raw`: lov/2024-03-08-9 § 17-2 was proven with 0 ledd, on its heading alone.

Each provision now records how much of its article's material text (every text node except
the heading block, editorial change notes and footnotes) the ledd do not hold, measured by a
plain walk over the raw subtree, not by the reader. A section whose oracle or replay text is
not fully read is never proven: agreement on what was read is `unresolved`, with the unread
amounts named; a disagreement stays `text_differs`.

Pinned excerpts, 2026-12-01 pins; tags stripped, whitespace collapsed, no XML committed. The
markup around them is the members' element structure, rebuilt by hand:
- lovtidend-avd1-2001-2025.tar.bz2 (sha256 1cacb4bf…a6d1), lti/2024/nl-20240308-009.xml,
  sha256 c2de45641f6e497866e4f3b1e37daad1c563fedd9e6986a5cbb9d6507dfe9a6f: § 17-2 HEADING
  and COMMENCEMENT (one ``legalP`` in ``document-change`` > ``change``).
- gjeldende-lover.tar.bz2, nl/nl-20240308-009.xml,
  sha256 beb28d4042bb57a2c77f4a16afbd37bd833af7476936a8565f8869d849c9eb5d: the same, with a
  footnote reference after "tiden" and FOOTNOTE in the article's footer.
Every other text is synthetic.
"""

from datetime import date

import pytest

from lovspor.legaltime import replay, run
from lovspor.legaltime.commencement import Timing
from lovspor.legaltime.document import Document, Provision
from lovspor.legaltime.instructions import Address, Operation
from lovspor.legaltime.verify import PROVEN, SectionVerdict, verify
from tests.unit.test_legaltime_baseline import _act

HEADING = "Ikrafttredelse og opphevelse"
COMMENCEMENT = (
    "Loven trer i kraft fra den tiden Kongen bestemmer. Samtidig oppheves lov 1. april 2005 "
    "nr. 15 om universiteter og høyskoler. Kongen kan sette i kraft de ulike reglene til ulik tid."
)
FOOTNOTE = "Fra 1 aug 2024 iflg. res. 8 mars 2024 nr. 407."
ENACTED = Timing(status="dated", effective=date(2024, 8, 1))
AT = date(2026, 1, 1)
MARK = "\u2013 \u2013 \u2013"  # three en dashes: Lovdata's omitted-text marker


def _letters(text: str) -> int:
    """What the walk counts: every character but whitespace."""
    return len("".join(text.split()))


LETTERS = _letters(COMMENCEMENT)


def _head(key: str, heading: str = HEADING) -> str:
    return (
        f'<h3 class="legalArticleHeader"><span class="legalArticleValue">§ {key[1:]}</span>. '
        f'<span class="legalArticleTitle">{heading}</span></h3>'
    )


def _article(key: str, *inner: str, heading: str = HEADING) -> str:
    opening = f'<article class="legalArticle" data-name="{key}">'
    return f"{opening}{_head(key, heading)}{''.join(inner)}</article>"


def _legal(text: str, css: str = "legalP") -> str:
    return f'<article class="{css}">{text}</article>'


def _change(*inner: str) -> str:
    return (
        '<article class="document-change" data-document="lov/2005-04-01-15">'
        f'<article class="change" data-repeal-part="lov/2005-04-01-15">{"".join(inner)}</article>'
        "</article>"
    )


def _footnoted(text: str) -> str:
    """The oracle's footnote reference after "tiden"; the reference is no text of the law."""
    ref = '<sup class="footnotereference" data-footnotereferencevalue="1">1</sup>'
    return text.replace("tiden ", f"tiden{ref} ", 1)


FOOTER = (
    '<footer class="footnotes"><article class="footnote" data-name="1">'
    f'<span class="footnoteLabel">1</span> {FOOTNOTE}</article></footer>'
)
ENACTING_17_2 = _article("§17-2", _change(_legal(COMMENCEMENT)))
ORACLE_17_2 = _article("§17-2", _change(_legal(_footnoted(COMMENCEMENT))), FOOTER)


def _provision(*articles: str) -> Provision:
    (provision,) = _act(body="".join(articles)).provisions
    return provision


def _check(enacting: str, oracle: str) -> SectionVerdict:
    state = replay.replay(_act(body=enacting), ENACTED, [], AT)
    (section,) = verify(state, _act(body=oracle)).sections
    return section


def _unread(oracle: int, replayed: int) -> str:
    return f"read incomplete: {oracle} oracle and {replayed} replay characters outside the ledd"


def test_17_2_is_not_proven_on_its_heading_alone() -> None:
    """Both sides keep 0 ledd; only the heading was compared, so nothing is proven."""
    assert _provision(ENACTING_17_2).ledd == ()
    section = _check(ENACTING_17_2, ORACLE_17_2)
    assert (section.verdict, section.detail) == ("unresolved", _unread(LETTERS, LETTERS))
    assert section.verdict not in PROVEN


def test_the_walk_counts_the_17_2_text_and_leaves_the_footnote_out() -> None:
    assert _provision(ENACTING_17_2).unread == LETTERS == 149
    assert _provision(ORACLE_17_2).unread == LETTERS


def test_text_only_the_oracle_holds_outside_its_ledd_blocks_proof() -> None:
    """The replay's one ledd equals the oracle's one ledd; the oracle holds more, unread."""
    repeal = "Samtidig oppheves lov 1. april 2005 nr. 15."
    extra = _change(_legal(repeal))
    section = _check(_article("§17-2", _legal("A.")), _article("§17-2", _legal("A."), extra))
    assert (section.verdict, section.detail) == ("unresolved", _unread(_letters(repeal), 0))


def test_text_only_the_enacting_member_holds_outside_its_ledd_blocks_proof() -> None:
    """A sibling instruction the oracle does not print: the replay lost it, nobody compared it."""
    instruction = "I lov nr. 1 skal § 2 lyde:"
    enacting = _article("§9", _legal("A."), _legal(instruction, "defaultP"))
    section = _check(enacting, _article("§9", _legal("A.")))
    assert (section.verdict, section.detail) == ("unresolved", _unread(0, _letters(instruction)))


@pytest.mark.parametrize(
    "lost",
    [
        _legal("Ny tekst.", "defaultP"),
        '<article class="listArticle"><span class="listArticleValue">1.</span>Ny tekst.</article>',
        '<ul class="defaultList"><li>Ny tekst.</li></ul>',
        "<table><tbody><tr><td>Ny tekst.</td></tr></tbody></table>",
        '<div class="indent">Ny tekst.</div>',
        '<article class="centeredP">Ny tekst.</article>',
        '<article class="futureLegalArticle" data-name="§2">' + _legal("Ny tekst.") + "</article>",
        _change(_legal("Ny tekst.")),
    ],
    ids=[
        "defaultP",
        "listArticle",
        "bare-list",
        "table",
        "indent",
        "centeredP",
        "future",
        "change",
    ],
)
def test_every_unread_shape_on_both_sides_blocks_proof(lost: str) -> None:
    """The same text dropped by both readers: what is left agrees and proves nothing."""
    article = _article("§9", _legal("A."), lost)
    section = _check(article, article)
    assert section.verdict == "unresolved"
    assert section.detail.startswith("read incomplete: ")


def test_a_section_with_no_ledd_read_at_all_on_either_side_is_not_proven() -> None:
    article = _article("§9", _legal("Første ledd.", "defaultP"), _legal("Andre ledd.", "defaultP"))
    section = _check(article, article)
    both = _letters("Første ledd.Andre ledd.")
    assert (section.verdict, section.detail) == ("unresolved", _unread(both, both))


def test_a_disagreement_on_what_was_read_stays_text_differs() -> None:
    """Withdrawing proof grants nothing back: a shown difference is still a difference."""
    extra = _legal("Ny tekst.", "defaultP")
    section = _check(_article("§9", _legal("A."), extra), _article("§9", _legal("B."), extra))
    assert (section.verdict, section.detail) == ("text_differs", "ledd 1 differ")


def test_the_same_text_in_another_structure_is_no_proof() -> None:
    """The oracle holds the ledd inside a change wrapper, the replay as a plain ledd."""
    section = _check(_article("§9", _legal("A.")), _article("§9", _change(_legal("A."))))
    assert (section.verdict, section.detail) == ("text_differs", "ledd count 1 vs 0")


def test_unread_text_that_repeats_read_text_still_counts() -> None:
    """Completeness is equality with the walk, not containment: a repeat is not read twice."""
    article = _article("§9", _legal("A."), _legal("A.", "defaultP"))
    assert _provision(article).unread == 2
    assert _check(article, article).verdict == "unresolved"


@pytest.mark.parametrize(
    ("css", "expected"), [("legalP", "exact_raw"), ("numberedLegalP", "exact_raw")]
)
def test_a_fully_read_section_keeps_its_proof(css: str, expected: str) -> None:
    article = _article("§9", _legal("Første ledd.", css), _legal("Andre ledd.", css))
    assert _provision(article).unread == 0
    section = _check(article, article)
    assert (section.verdict, section.detail) == (expected, "")


def test_footnotes_and_change_notes_do_not_block_proof() -> None:
    """Editorial metadata is no text of the law: the oracle's notes leave it fully read."""
    note = '<article class="changesToParent">Endret ved lov 19 juni 2015 nr. 65.</article>'
    oracle = _article("§9", _legal(_footnoted("Den tiden Kongen bestemmer.")), note, FOOTER)
    enacting = _article("§9", _legal("Den tiden Kongen bestemmer."))
    assert _provision(oracle).unread == 0
    assert _check(enacting, oracle).verdict == "exact_normalized"


def test_a_continuation_after_a_list_is_read_and_keeps_its_proof() -> None:
    lead = _legal('Følgende gjelder:<ul class="defaultList"><li>a) en</li></ul>')
    article = _article("§9", lead, _legal("Dette gjelder også andre.", "defaultP"))
    provision = _provision(article)
    assert (len(provision.ledd), provision.unread) == (1, 0)
    assert _check(article, article).verdict == "exact_raw"


def test_a_list_inside_a_ledd_is_read_with_it() -> None:
    article = _article(
        "§9", _legal('Lead:<ol class="defaultList"><li>1. en</li><li>2. to</li></ol>')
    )
    assert _provision(article).unread == 0
    assert _check(article, article).verdict == "exact_raw"


def test_a_read_as_long_as_the_walk_but_with_other_text_is_incomplete() -> None:
    """Equal length is no proof: the ledd print a footnote body the walk leaves out, the walk
    takes an unread paragraph of exactly that length instead."""
    padding = _legal("x" * _letters(FOOTNOTE), "defaultP")
    padded = _article("§9", _legal(f"A.{FOOTER}"), padding)
    assert _provision(padded).unread == 1  # same length on both sides, different text
    assert _check(padded, padded).verdict == "unresolved"


def test_unread_text_does_not_turn_a_markup_only_difference_into_a_text_difference() -> None:
    """The unread rule judges agreement on text, as exact_normalized does, not on markup."""
    extra = _legal("Ny tekst.", "defaultP")
    oracle = _article("§9", _legal('Den <a href="lov/2005-04-01-15">lov</a> gjelder.'), extra)
    enacting = _article("§9", _legal("Den lov gjelder."), extra)
    section = _check(enacting, oracle)
    assert (section.verdict, section.detail) == ("unresolved", _unread(8, 8))


def test_a_ledd_that_holds_a_footnote_body_reads_more_than_the_walk_and_fails_closed() -> None:
    """The walk leaves footnote bodies out; a ledd that prints one is not a clean read."""
    article = _article("§9", _legal(f"A.{FOOTER}"))
    assert _provision(article).unread == 1
    assert _check(article, article).verdict == "unresolved"


def test_a_heading_only_section_with_nothing_else_is_complete() -> None:
    """A repealed section prints its header alone: nothing unread, its proof stands."""
    article = _article("§9", heading="(Opphevet)")
    assert _provision(article).unread == 0
    assert _check(article, article).verdict == "exact_raw"


def test_an_amendment_heading_the_regex_misses_is_caught_by_the_walk() -> None:
    """lov/2003-03-14-15 § 61 shape: "Andre lovendringer", the instructions as siblings."""
    intro = "Fra den tid loven trer i kraft, gjøres følgende endringer i andre lover:"
    instruction = "1. I lov 1. januar 2000 nr. 1 skal § 2 lyde:"
    item = _legal(instruction, "defaultP")
    enacting = _article("§61", _legal(intro), item, heading="Andre lovendringer")
    oracle = _article("§61", _legal(intro), heading="Andre lovendringer")
    section = _check(enacting, oracle)
    assert section.verdict == "unresolved"
    assert section.detail == _unread(0, _letters(instruction))


def test_an_elided_oracle_keeps_its_elision_detail() -> None:
    """#1200's arveloven § 181 shape, the list dropped too: the elision is named first."""
    intro = "Fra den tid loven trer i kraft gjøres følgende endringer i andre lover:"
    item = _legal("1. I lov nr. 1 skal § 2 lyde:", "defaultP")
    enacting = _article("§181", _legal(intro), item, heading="Endringer i andre lover")
    oracle = _article("§181", _legal(f"{intro} {MARK}"), heading="Endringer i andre lover")
    section = _check(enacting, oracle)
    assert section.verdict == "unresolved"
    assert section.detail == "oracle elides text: 1 shown of 1 replayed ledd agree, the rest unread"


def _payload(*inner: str) -> Provision:
    """An amending member's new section: its header sits in a ``futureLegalArticleHeader``."""
    head = (
        '<span class="futureLegalArticleHeader"><span class="legalArticleValue">§ 9</span> '
        '<span class="legalArticleTitle">Ny overskrift</span></span>'
    )
    body = f'<article class="futureLegalArticle" data-name="§9">{head}{"".join(inner)}</article>'
    (node,) = _act(body=body).parts[0].nodes
    assert node.provision is not None
    return node.provision


def test_a_payload_section_header_is_metadata_and_its_ledd_are_read() -> None:
    payload = _payload(_legal("B."))
    assert (payload.heading, payload.unread) == ("Ny overskrift", 0)
    assert _payload(_legal("B."), _legal("Ny tekst.", "defaultP")).unread == _letters("Ny tekst.")


def _working(article: str) -> replay._Working:
    return replay._Working(_act(body=article))


def _replace(payload: Provision, kind: str = "replace_section") -> Operation:
    return Operation(
        id="lov/2025-01-01-1#1", kind=kind, act="lov/2021-06-18-97",  # type: ignore[arg-type]
        address=Address(section=payload.key), instruction="§ 9 skal lyde:", part="I",
        new_provision=payload,
    )  # fmt: skip


INCOMPLETE = _article("§9", _legal("A."), _legal("Ny tekst.", "defaultP"))
COMPLETE = _article("§9", _legal("B."))


def test_a_complete_replacement_clears_the_unread_baseline_text() -> None:
    working = _working(INCOMPLETE)
    assert working.apply_replace_section(_replace(_provision(COMPLETE))) is None
    assert working.map["§9"].freeze("§9").unread == 0


def test_an_incomplete_replacement_carries_its_unread_text() -> None:
    working = _working(COMPLETE)
    assert working.apply_replace_section(_replace(_provision(INCOMPLETE))) is None
    assert working.map["§9"].freeze("§9").unread == _letters("Ny tekst.")


def test_an_inserted_section_carries_its_payload_unread_text() -> None:
    working = _working(COMPLETE)
    new = _provision(INCOMPLETE).model_copy(update={"key": "§10", "label": "§ 10"})
    assert working.apply_insert_section(_replace(new, "insert_section")) is None
    assert working.map["§10"].freeze("§10").unread == _letters("Ny tekst.")


def test_a_repeal_leaves_nothing_unread() -> None:
    working = _working(INCOMPLETE)
    assert working.apply_repeal_section(_replace(_provision(COMPLETE), "repeal_section")) is None
    assert working.map["§9"].freeze("§9").unread == 0


def test_a_ledd_edit_keeps_the_unread_text_of_the_section() -> None:
    """Text outside the ledd is untouched by a ledd edit: it is still unread."""
    working = _working(INCOMPLETE)
    op = _replace(_provision(COMPLETE), "replace_ledd").model_copy(
        update={"address": Address(section="§9", ledd=1), "ledd": _provision(COMPLETE).ledd}
    )
    assert working.apply_replace_ledd(op) is None
    assert working.map["§9"].freeze("§9").unread == _letters("Ny tekst.")


def test_an_inserted_ledd_keeps_the_unread_text_of_the_section() -> None:
    working = _working(INCOMPLETE)
    op = _replace(_provision(COMPLETE), "insert_ledd").model_copy(
        update={"address": Address(section="§9", ledd=2), "ledd": _provision(COMPLETE).ledd}
    )
    assert working.apply_insert_ledd(op) is None
    assert working.map["§9"].freeze("§9").unread == _letters("Ny tekst.")


def test_a_new_heading_keeps_the_unread_text_of_the_section() -> None:
    working = _working(INCOMPLETE)
    op = _replace(_provision(COMPLETE), "replace_heading").model_copy(
        update={"address": Address(section="§9"), "title": "Ny overskrift"}
    )
    assert working.apply_replace_heading(op) is None
    frozen = working.map["§9"].freeze("§9")
    assert (frozen.heading, frozen.unread) == ("Ny overskrift", _letters("Ny tekst."))


def test_an_unread_replay_section_blocks_proof_whatever_the_oracle_holds() -> None:
    working = _working(INCOMPLETE)
    state = replay.ReplayState(
        act="lov/2021-06-18-97", at=AT, status="replayed",
        provisions=(working.map["§9"].freeze("§9"),),
        applied=(), future=(), pending=(), unresolved=(), act_level_problems=(),
    )  # fmt: skip
    oracle: Document = _act(body=_article("§9", _legal("A.")))
    (section,) = verify(state, oracle).sections
    assert (section.verdict, section.detail) == ("unresolved", _unread(0, _letters("Ny tekst.")))


def test_the_replay_version_moves_with_the_verdicts() -> None:
    assert run.REPLAY_VERSION == "legaltime-replay-33"


def test_text_after_excluded_metadata_is_still_counted_as_unread() -> None:
    note = '<article class="changesToParent">Editorial note.</article>'
    article = _article("§9", _legal("A."), note + "  Actual\n text.  ")
    amount = _letters("Actual text.")
    assert _provision(article).unread == amount
    section = _check(article, article)
    assert (section.verdict, section.detail) == ("unresolved", _unread(amount, amount))
