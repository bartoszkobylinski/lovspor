"""What a node of a member listing the act instructs, and which acts it names (#1097).

The shape is the archive's: an instruction sentence opens with an address (``I lov …``,
``§ 3 …``, ``Ny § …``, ``Overskrift …``) and carries an amending verb. A header list of
amended acts (``Endringer i følgende lover: …``) names acts and instructs nothing. A citation
inside a quoted term («lov 4. juli 2003 nr. 84 …») is a word, not an act, and an act cited
inside an inline ``lyde:`` payload is that payload's text, not the instruction's target.
"""

import re

from lovspor.legaltime.text import ACT_CITATION, act_refid, split_sentences

_HEADER_LIST = re.compile(r"^Endring\w*\s+i\s+(?:følgende|følgjande)\b", re.I)
_SHAPED = re.compile(
    r"^(?:\d{1,3}\s?[a-z]?[.)]\s*)?(?:I\s+(?:lov|§|kapit|del|følgende|følgjande)|§§?\s*\d"
    r"|[Ll]ov\s+\d|Ny(?:tt|e)?\s|Nåværende|Noverande|Tidligere|Tidlegare|Overskrift)",
)  # how an instruction sentence opens
_VERB = re.compile(
    r"\b(?:lyde|lyda|oppheves|opphevast|oppheva|endres|endrast|endra|erstattes|erstattast"
    r"|byttes|byttast|strykes|utgår|sletta|gjøres|gjerast|gjer|blir|vert|innsettes|innsetjast"
    r"|tilføyes|tilføyast)\b",
    re.I,
)
_OPENS_PAYLOAD = re.compile(r"\blyde(?:\s+slik)?:")
_QUOTED = re.compile(r"«[^«»]*»")
AMENDS_AMENDMENT = re.compile(
    r"\bendringen\s+(?:i|av)\s+lov\b|\boppheves\s+endringen\b|\bopphevast\s+endringa\b"
    r"|\bdel\s+\w+\s+om\s+endring\w*\s+i\s+lov\b|\bi\s+lov\s+[^:]*?\bom\s+endring\w*\s+i\b",
    re.I,
)  # the wording of an amendment of an earlier amendment


def _instructs(sentence: str) -> bool:
    return bool(_SHAPED.match(sentence)) and _VERB.search(sentence) is not None


def instruction(text: str) -> bool:
    """A sentence of ``text`` is instruction-shaped."""
    return any(_instructs(sentence) for sentence in split_sentences(text))


def header_list(text: str) -> bool:
    """A list of the acts a member amends (``Endringer i følgende lover: …``), no instruction."""
    return _HEADER_LIST.match(text) is not None


def shaped(text: str) -> bool:
    """A node whose own text states an instruction (a header list of acts never does)."""
    return not header_list(text) and instruction(text)


def unquoted(text: str) -> str:
    """``text`` without its quoted terms."""
    return _QUOTED.sub("", text)


def mentions(text: str) -> set[str]:
    """The acts ``text`` names outside quoted terms, numbered or by date alone."""
    return {
        refid for m in ACT_CITATION.finditer(unquoted(text)) if (refid := act_refid(m.group(0)))
    }


def names(cited: set[str], act: str) -> bool:
    """``act`` is cited, or an act of its date is when either side carries no number."""
    return any(
        refid == act or act.startswith(refid + "-") or refid.startswith(act + "-")
        for refid in cited
    )


def addresses(text: str, act: str) -> bool:
    """A sentence of ``text`` instructs and names ``act``, outside quotes and before ``lyde:``."""
    for sentence in split_sentences(text):
        payload = _OPENS_PAYLOAD.search(sentence)
        stated = sentence[: payload.end()] if payload else sentence
        if _instructs(stated) and names(mentions(stated), act):
            return True
    return False
