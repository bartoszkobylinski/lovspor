"""A punktum instruction's replacement sentence printed as a bare ``defaultP`` is its payload.

Source: member ``lti/2024/nl-20240625-053.xml`` (lov/2024-06-25-53, part XI), sha256
``1e9ed4aa11f45b69e230ca79e8c8da4d02385cfeba4bce2994d69e658152623b``, from the pinned
archive ``lovtidend-avd1-2001-2025.tar.bz2`` (sha256 ``d55f8a38…``). The instruction and its
replacement sentence sit in one ``change`` article as two ``defaultP``; every ``paragraph``
used to start a new instruction, so the sentence became the unknown-target operations
``#11:XI:12.0`` and ``#11:XI:14.0`` and the instructions before them carried no payload.
"""

import pytest

from lovspor.legaltime.document import parse_document
from lovspor.legaltime.instructions import interpret

_REFID = "lov/2024-06-25-53"
_INTRO = "I lov 18. juni 2021 nr. 97 om barnevern gjøres følgende endringer:"
_S12 = (
    "Plikten til å legge fram politiattest i samsvar med første punktum gjelder også den eller "
    "de som skal ta imot enslige mindreårige i et familiebasert botilbud som nevnt i § 11-1 "
    "femte ledd."
)
_S17 = "Tilsynsansvaret gjelder også familiebaserte botilbud etter § 11-1 femte ledd."


def _change(part: str, *paragraphs: str) -> str:
    inner = "".join(f'<article class="defaultP">{p}</article>' for p in paragraphs)
    return f'<article class="change" data-change-part="lov/2021-06-18-97/{part}">{inner}</article>'


def _member(*changes: str) -> bytes:
    return (
        f'<html><body><header><dl><dd class="refid">{_REFID}</dd></dl></header>'
        '<main><section class="section"><h2>XI</h2>'
        '<article class="document-change" data-document="lov/2021-06-18-97">'
        f'<article class="defaultP">{_INTRO}</article>{"".join(changes)}'
        "</article></section></main></body></html>"
    ).encode()


def _ops(*changes: str) -> list[tuple[str, str, str | None, list[str]]]:
    ops = interpret(parse_document(_member(*changes), "x")).operations
    return [
        (op.id.split("#")[1], op.kind, op.address.section, [x.text for x in op.ledd]) for op in ops
    ]


def test_payload_sentence_in_a_defaultp_belongs_to_the_punktum_instruction() -> None:
    assert _ops(
        _change("§12-11/ledd/6/setning/4", "§ 12-11 sjette ledd fjerde punktum skal lyde:", _S12),
        _change("§17-3/ledd/2/setning/2", "§ 17-3 andre ledd andre punktum skal lyde:", _S17),
    ) == [
        ("0:XI:1.0", "replace_punktum", "§12-11", [_S12]),
        ("0:XI:3.0", "replace_punktum", "§17-3", [_S17]),
    ]


def test_new_punktum_instruction_takes_its_defaultp_sentence() -> None:
    assert _ops(
        _change("§17-3/ledd/2/setning/3", "§ 17-3 andre ledd nytt tredje punktum skal lyde:", _S17)
    ) == [("0:XI:1.0", "insert_punktum", "§17-3", [_S17])]


def test_a_following_instruction_is_never_absorbed() -> None:
    for follower, kind in [
        ("§ 17-3 skal lyde:", "replace_section"),
        ("Ny § 17-4 skal lyde:", "insert_section"),
        ("§ 17-3 tredje ledd oppheves.", "repeal_ledd"),
    ]:
        ops = _ops(_change("§17-3", "§ 17-3 andre ledd andre punktum skal lyde:", follower))
        assert [(op[1], op[3]) for op in ops] == [("replace_punktum", []), (kind, [])], follower


def test_a_shift_or_an_amending_sentence_is_never_absorbed() -> None:
    shift = "Nåværende tredje og fjerde punktum blir fjerde og femte punktum."
    ops = _ops(_change("§17-3", "§ 17-3 andre ledd nytt tredje punktum skal lyde:", shift))
    assert [(op[1], op[3]) for op in ops] == [("insert_punktum", []), ("renumber", [])]
    colon = "Følgende skal gjelde:"
    ops = _ops(_change("§17-3", "§ 17-3 andre ledd andre punktum skal lyde:", colon))
    assert ops[0][3] == []


def test_a_sentence_outside_the_instruction_change_article_is_not_absorbed() -> None:
    ops = _ops(
        _change("§17-3/ledd/2/setning/2", "§ 17-3 andre ledd andre punktum skal lyde:"),
        _change("§17-4", _S17),
    )
    assert [(op[1], op[3]) for op in ops] == [("replace_punktum", []), ("unsupported", [])]


def test_only_the_first_paragraph_is_absorbed() -> None:
    ops = _ops(_change("§17-3", "§ 17-3 andre ledd andre punktum skal lyde:", _S17, _S12))
    assert [(op[1], op[3]) for op in ops] == [("replace_punktum", [_S17]), ("unsupported", [])]


def test_a_ledd_instruction_keeps_its_current_reading() -> None:
    ops = _ops(_change("§17-3/ledd/2", "§ 17-3 andre ledd skal lyde:", _S17))
    assert [(op[1], op[3]) for op in ops] == [("replace_ledd", []), ("unsupported", [])]


@pytest.mark.parametrize(
    "follower",
    [
        "I § 17-3 vert ordet «kommunen» endra til «staten».",
        "Ordet «kommunen» i § 17-3 endres til «staten» der det står.",
        "Tredje ledd endrast tilsvarande.",
        "I § 17-3 tilføyes et nytt ledd.",
        "Annet ledd utgår.",
        "Tredje punktum strykes.",
        "§§ 14 og 15 utgår.",
        "Teksten lyder nå annerledes.",
        "Et nytt ledd settes inn etter annet ledd.",
        "Et nytt punktum tas inn i tredje ledd.",
        "I lov 18. juni 2021 nr. 97 om barnevern vert det gjort følgjande endringar:",
        "Følgjande endringar gjerast i § 17-4:",
    ],
)
def test_a_paragraph_that_may_instruct_is_never_absorbed(follower: str) -> None:
    ops = _ops(_change("§17-3", "§ 17-3 andre ledd andre punktum skal lyde:", follower))
    assert ops[0][1:] == ("replace_punktum", "§17-3", [])
    assert all(op[3] == [] for op in ops)


def test_a_cue_split_across_sentences_still_vetoes_the_paragraph() -> None:
    mis_split = "Det skal ses bort fra nr. 3. Annet ledd skal lyde: Ny tekst."
    ops = _ops(_change("§17-3", "§ 17-3 andre ledd andre punktum skal lyde:", mis_split))
    assert ops[0][3] == []


def test_without_a_change_article_nothing_is_absorbed() -> None:
    body = _member(
        '<article class="defaultP">§ 17-3 andre ledd andre punktum skal lyde:</article>'
        f'<article class="defaultP">{_S17}</article>'
    )
    ops = interpret(parse_document(body, "x")).operations
    assert [(op.kind, len(op.ledd)) for op in ops] == [("replace_punktum", 0), ("unsupported", 0)]
