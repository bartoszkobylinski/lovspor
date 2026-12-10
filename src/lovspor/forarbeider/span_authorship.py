"""FC5 A1: positive evidence that a span is the issuing ministry's own text (#1257).

Two questions, both answered from bytes and never from detector silence:

1. **Who issued the document.** :func:`document_authorship` returns the facts
   only when the family is a government proposition (``prop-l``, ``prop-ls``)
   and every chapter page states the same ministry in **both** its
   content-owner link and ``DC.Creator``. One source alone, or two pages
   naming different ministries, gives ``None``.
2. **Whose words a span gives.** :func:`attribution` resolves every clause with
   a verb of saying (present, past or perfect; straight or inverted word
   order; the verbs that report or assess a view count, not only "say").
   A sentence that opens with a reporting body ("Arbeidsgruppen …",
   "Medlemmene fra …") reports that body. A clause passes only when its
   subject is the verified issuing
   ministry, or a self-reference that can only mean it or its Government
   ("departementet", "regjeringen", "proposisjonen"). Another ministry, a
   named party, a group or pronoun, or any subject the rule cannot resolve
   fails, and so does a consultation term or a long quotation anywhere in
   the span. A span with no verb of saying is a neutral description.
   "Skriver under" (to sign) is not a verb of saying.

The span then keeps ``default_rule`` unless :func:`attribution` passes. The
caller (FC5, rule 8 only) has already let rules 1-7 decide everything they
cover.
"""

import hashlib
import re
from collections.abc import Iterable
from typing import Literal

from lovspor.forarbeider.document_extract import SourcePage
from lovspor.forarbeider.document_models import DocumentExtraction
from lovspor.forarbeider.page import stated_ministries
from lovspor.forarbeider.span_assessment_models import DocumentAuthorship

_CONSULTATION = re.compile(r"høringsinstans|høringsuttalels|høringsinnspill|høringssvar", re.I)
_LONG_QUOTE = re.compile(r"«[^»]{60,}»")
_WORD = re.compile(r"[\wÆØÅæøå][\wÆØÅæøå-]*")
#: Verbs of saying, by form; the second item is the particle the form needs nearby.
_SAYING: dict[str, str | None] = {
    **dict.fromkeys(
        [
            "skriver",
            "skrev",
            "skrevet",
            "uttaler",
            "uttalte",
            "uttalt",
            "mener",
            "mente",
            "ment",
            "påpeker",
            "påpekte",
            "påpekt",
            "anfører",
            "anførte",
            "anført",
            "bemerker",
            "bemerket",
            "bemerka",
            "foreslår",
            "foreslo",
            "foreslått",
            "støtter",
            "støttet",
            "anbefaler",
            "anbefalte",
            "anbefalt",
            "advarer",
            "advarte",
            "advart",
            "understreker",
            "understreket",
            "fremhever",
            "fremhevet",
            "framhever",
            "framhevet",
            "sier",
            "sa",
            "sagt",
            "drøfter",
            "drøftet",
            "vurderer",
            "vurderte",
            "vurdert",
            "konkluderer",
            "konkluderte",
            "konkludert",
            "kommenterer",
            "kommenterte",
            "kommentert",
            "skisserer",
            "skisserte",
            "skissert",
            "hevder",
            "hevdet",
            "opplyser",
            "opplyste",
            "opplyst",
            "argumenterer",
            "argumenterte",
            "etterlyser",
            "etterlyste",
        ]
    ),
    **dict.fromkeys(["viser", "viste", "vist"], "til"),
    **dict.fromkeys(["peker", "pekte", "pekt"], "på"),
    **dict.fromkeys(["legger", "la", "lagt"], "til grunn|vekt"),
    **dict.fromkeys(["stiller", "stilte", "stilt"], "spørsmål"),
    **dict.fromkeys(["ber", "ba", "bedt"], "om"),
    **dict.fromkeys(["tar", "tok", "tatt"], "opp"),
    **dict.fromkeys(["gir", "ga", "gitt"], "uttrykk"),
    **dict.fromkeys(["går", "gikk", "gått"], "imot|fram|frem"),
    **dict.fromkeys(["er", "var", "vært"], "enig|uenig"),
}
#: Passive forms that name no speaker: one asked ("blir bedt om"), an intent ("er ment å").
_PASSIVE_REQUEST = frozenset({"bedt", "ment"})
#: Phrasal uses that are not a view: "skriver under" (signs), "støtter opp om" (underpins).
_NOT_SAYING = {"skriver": "under", "skrev": "under", "skrevet": "under"} | dict.fromkeys(
    ["støtter", "støttet"], "opp"
)
#: Capitalised sentence openers that are adverbials, never a clause's subject.
_OPENERS = frozenset(
    [
        "videre",
        "også",
        "etter",
        "for",
        "i",
        "her",
        "om",
        "både",
        "blant",
        "når",
        "dermed",
        "derfor",
        "dessuten",
        "samtidig",
        "likevel",
        "først",
        "så",
        "til",
        "med",
        "ved",
        "av",
        "på",
        "fra",
        "under",
        "som",
        "ifølge",
        "slik",
    ]
)
_PASSIVE_AUXILIARY = frozenset({"bli", "blir", "ble", "blitt", "er", "var", "vært"})
_SELF = frozenset({"departementet", "regjeringen", "proposisjonen"})
_AMBIGUOUS = frozenset(
    [
        "høringsinstansene",
        "flere",
        "mange",
        "noen",
        "enkelte",
        "andre",
        "samtlige",
        "alle",
        "ingen",
        "de",
        "han",
        "hun",
        "den",
        "det",
        "dette",
        "disse",
        "vi",
        "man",
        "begge",
    ]
)
#: Bodies whose views a proposition reports: as a subject they are never the ministry.
_BODIES = frozenset(
    [
        "arbeidsgruppen",
        "arbeidsgruppa",
        "arbeidsgruppens",
        "utvalget",
        "utvalgets",
        "ekspertgruppen",
        "ekspertgruppens",
        "medlemmene",
        "medlemmer",
        "medlemmet",
        "flertallet",
        "flertallets",
        "mindretallet",
        "mindretallets",
        "instansene",
        "instansen",
    ]
)
_SENTENCE = re.compile(r"(?<=[.!?:])\s+")
_SKIPPED = frozenset(
    ["har", "hadde", "ble", "blir", "er", "var", "ikke", "også", "tidligere", "derfor", "dessuten"]
)
Kind = Literal["own_authority", "other_ministry", "third_party", "ambiguous"]


def document_authorship(
    extraction: DocumentExtraction, pages: Iterable[SourcePage]
) -> DocumentAuthorship | None:
    """The issuing ministry, when every chapter page proves it by both sources; else ``None``."""
    chapters = {part.source_sha256 for part in extraction.parts}
    stated = {
        stated_ministries(page.payload)
        for page in pages
        if hashlib.sha256(page.payload).hexdigest() in chapters
    }
    if len(stated) != 1:
        return None
    owner, creator = stated.pop()
    if not owner or owner != creator:
        return None
    return DocumentAuthorship(family=extraction.document_type, ministry=owner)


def attribution(text: str, ministry: str) -> tuple[str, ...] | None:
    """The reasons ``text`` is the ministry's own text, or ``None`` when it may not be."""
    if _CONSULTATION.search(text) or _LONG_QUOTE.search(text) or _opens_with_body(text):
        return None
    words = [match.group(0) for match in _WORD.finditer(text)]
    kinds = [_clause_kind(words, index, ministry) for index in _saying(words)]
    if any(kind != "own_authority" for kind in kinds):
        return None
    return ("own_authority",) if kinds else ("neutral_description",)


def reports_body(heading: str) -> bool:
    """Whether a heading names a reporting body, so its section reports that body's views."""
    return any(match.group(0).casefold() in _BODIES for match in _WORD.finditer(heading))


def _opens_with_body(text: str) -> bool:
    """Whether a sentence opens with a reporting body, so it reports that body."""
    for sentence in _SENTENCE.split(text):
        first = _WORD.match(sentence.strip())
        if first is not None and first.group(0).casefold() in _BODIES:
            return True
    return False


def _saying(words: list[str]) -> Iterable[int]:
    """The index of every verb of saying with its particle; phrasal and passive uses left out."""
    for index, word in enumerate(words):
        lowered = word.casefold()
        if word.isupper() or lowered not in _SAYING or _not_a_view(words, index, lowered):
            continue
        particle = _SAYING[lowered]
        nearby = " ".join(words[index + 1 : index + 6]).casefold()
        if particle is None or re.search(rf"\b(?:{particle})\b", nearby):
            yield index


def _not_a_view(words: list[str], index: int, lowered: str) -> bool:
    """A phrasal use ("skriver under", "støtter opp") or a passive naming no speaker."""
    following = words[index + 1].casefold() if index + 1 < len(words) else ""
    if _NOT_SAYING.get(lowered) == following:
        return True
    previous = words[index - 1].casefold() if index else ""
    return lowered in _PASSIVE_REQUEST and previous in _PASSIVE_AUXILIARY


def _clause_kind(words: list[str], index: int, ministry: str) -> Kind:
    """The clause's subject: the word before the verb, unless that is an adverbial opener.

    Only after an opener ("Videre mener X") or a non-subject is the word after
    the verb read as an inverted subject, so an object ("vurderer det") never is.
    """
    before = _before(words, index)
    if before and _subject_like(before[-1]) and before[-1].casefold() not in _OPENERS:
        own = (" " + " ".join(before).casefold()).endswith(" " + ministry.casefold())
        return "own_authority" if own else _kind(before[-1])
    after = words[index + 1 : index + 6]
    if after and _subject_like(after[0]):
        own = (" ".join(after).casefold() + " ").startswith(ministry.casefold() + " ")
        return "own_authority" if own else _kind(after[0])
    return _kind(before[-1]) if before else "ambiguous"


def _before(words: list[str], index: int) -> list[str]:
    """The words before the verb, skipping up to three auxiliaries and adverbs."""
    position = index
    for _ in range(3):
        if position > 0 and words[position - 1].casefold() in _SKIPPED:
            position -= 1
    return words[max(0, position - 5) : position]


def _subject_like(word: str) -> bool:
    lowered = word.casefold()
    return (
        lowered in _SELF
        or lowered in _AMBIGUOUS
        or lowered in _BODIES
        or lowered.endswith(("departementet", "departementene"))
        or word[:1].isupper()
    )


def _kind(head: str) -> Kind:
    """The kind of a subject that is not the verified ministry by its exact name."""
    lowered = head.casefold()
    if lowered in _SELF:
        return "own_authority"
    if lowered.endswith(("departementet", "departementene")):
        return "other_ministry"
    if lowered in _BODIES:
        return "third_party"
    if lowered in _AMBIGUOUS:
        return "ambiguous"
    return "third_party" if head[:1].isupper() else "ambiguous"
