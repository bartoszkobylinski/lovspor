"""A punktum rewrite whose new sentence the member prints as ``defaultP`` (#1197 E1).

``§ 12-11 sjette ledd fjerde punktum skal lyde:`` carries its sentence as ``legalP`` in most
members. lov/2024-06-25-53 XI prints it as ``defaultP``, the class the same member uses for
instructions, so the reader ended the payload before it: the instruction supplied nothing and
the sentence became an ``unsupported`` operation with no address, an act-level problem.

The paragraph is read as the payload only when every condition below holds. Otherwise the
nodes stay exactly as the reader left them (the instruction supplies nothing, the paragraph is
its own unsupported operation) and ``refusal`` names why. ``data-change-part`` confirms the
act, section, ledd and punktum the instruction and its intro state; it never supplies one.
"""

import re
from collections.abc import Callable

from lovspor.legaltime import attribution
from lovspor.legaltime.document import Ledd, Node
from lovspor.legaltime.text import ordinal, section_key_of, split_sentences

Classify = Callable[[str], tuple[str, dict[str, str | None]]]  # ``instructions.classify``
Grammar = tuple[Classify, Callable[[str], bool]]  # ``classify`` and ``_clause_like``, passed in
_SPANS = ("l2", "p2")  # ``fjerde og femte``: two units; ``(2)`` and ``siste`` leave l1/p1 unset
_WORD = re.compile(r"[^\W\d_]{2,}")  # two letters in a row: the least a new sentence holds
_MARK = re.compile(r"\(?(?:[ivxlcdm]+|[a-zæøå]{1,2})[.)]?", re.I)  # ``III``, ``aa)``: a mark


def _empty(text: str) -> bool:
    """Nothing that can be a new sentence: no two-letter word, or a lettered mark alone.

    ``12``, ``3.`` and ``(2)`` hold no word. Fail-closed on purpose: a one-word sentence spelled
    only in roman letters is refused too. The node text is already collapsed and stripped.
    """
    return _WORD.search(text) is None or _MARK.fullmatch(text) is not None


def _stated(instruction: str, grammar: Grammar) -> str | None:
    """``§12-11/ledd/6/setning/4``: the one punktum a plain ``… skal lyde:`` names, else None."""
    if not instruction.endswith(" skal lyde:"):  # the anchored grammar reads one sentence
        return None
    kind, groups = grammar[0](instruction)
    first_ledd, first_punktum, section = groups.get("l1"), groups.get("p1"), groups.get("sec")
    if kind != "replace_punktum" or any(groups.get(key) for key in _SPANS):
        return None
    if first_ledd is None or first_punktum is None or section is None:
        return None
    ledd, punktum = ordinal(first_ledd), ordinal(first_punktum)
    return f"{section_key_of(section)}/ledd/{ledd}/setning/{punktum}"


def _run(nodes: list[Node], start: int, change: str) -> list[Node]:
    """The unbroken run of nodes right after the instruction that sit in its change article.

    Unbroken: a nested change article ends it, so the run never skips to a later node.
    """
    run: list[Node] = []
    for node in nodes[start:]:
        if node.change != change:
            break
        run.append(node)
    return run


def _instructs(text: str, classify: Classify) -> bool:
    """The paragraph reads as an instruction or an intro, or opens a payload of its own.

    Every ``attribution.opens_block`` shape ends in a colon, so the colon covers it.
    """
    opens = attribution.is_intro(text) or text.endswith(":")
    return opens or classify(text)[0] != "unsupported"


def _text_refusal(text: str, grammar: Grammar) -> str | None:
    """Why the paragraph's text is not one new sentence; None when it is."""
    if _empty(text):  # ``split_sentences("")`` is [""], so the count alone would take it
        return "empty payload"
    if _instructs(text, grammar[0]):
        return "the paragraph instructs"
    if grammar[1](text):  # the reader files it under clauses, never as a payload
        return "the paragraph is a commencement clause"
    return "not one sentence" if len(split_sentences(text)) != 1 else None


def _payload_refusal(run: list[Node], grammar: Grammar) -> str | None:
    if not run or run[0].kind != "paragraph":  # only a ``defaultP`` is read as a paragraph
        return "no paragraph follows"
    if len(run) != 1:
        return "not one paragraph"
    refused = _text_refusal(run[0].text, grammar)
    if refused is not None:
        return refused
    return "read incomplete" if run[0].as_ledd is None else None


def refusal(nodes: list[Node], start: int, act: str | None, grammar: Grammar) -> str | None:
    """Why the paragraph after ``nodes[start - 1]`` is not its payload; None when it is.

    ``act`` is the act the reader's intro bound; the change address must name that act.
    """
    instruction = nodes[start - 1]
    stated = _stated(instruction.text, grammar)
    if stated is None:
        return "not one punktum rewrite"
    if instruction.change is None:
        return "no change article"
    refused = _payload_refusal(_run(nodes, start, instruction.change), grammar)
    if refused is not None:
        return refused
    confirmed = act is not None and instruction.change_part == (f"{act}/{stated}",)
    return None if confirmed else "address not confirmed"


def extend(nodes: list[Node], span: tuple[int, int], act: str | None, grammar: Grammar) -> int:
    """Where the payload of ``nodes[start - 1]`` ends, ``span`` being (start, stop) as scanned.

    The scan stops at every paragraph, so a paragraph ``refusal`` accepts at ``start`` is
    where it stopped; that one paragraph is taken in.
    """
    start, stop = span
    return start + 1 if refusal(nodes, start, act, grammar) is None else stop


def ledd_of(payload: tuple[Node, ...]) -> tuple[Ledd, ...]:
    """Each payload node's ledd; a paragraph is in a payload only when ``extend`` took it."""
    read = (node.as_ledd if node.kind == "paragraph" else node.ledd for node in payload)
    return tuple(ledd for ledd in read if ledd is not None)
