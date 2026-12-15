"""FC5 A1: positive evidence that a span is the issuing ministry's own text (#1257).

The evidence is positive and layered; detector silence alone never grants it.

1. **Who issued the document** (:func:`document_authorship`): the family is a
   government proposition (``prop-l``, ``prop-ls``, ``otprp``) and every chapter page
   states the same ministry in **both** its content-owner link and
   ``DC.Creator``. One source alone, or pages naming different ministries,
   gives ``None``.
2. **Whose section the span is in** (:func:`heading_kind`): the open heading
   chain must hold a heading that is structurally the ministry's own
   ("Hovedinnholdet i proposisjonen", "Bakgrunn", "Gjeldende rett",
   "Departementets vurdering", "Økonomiske og administrative konsekvenser",
   "Merknader til ...", "Tilråding", ...), and no heading that reports
   others: a consultation heading, a reporting body, or a genitive with a
   reporting noun ("Lovutvalgets forslag", "Datatilsynets syn"). A chain of
   topical headings only gives no evidence.
3. **Whose words the span gives** (:func:`attribution`), a filter on top:
   it fails on a consultation term, a quotation of 40 characters or more in
   any quotation marks, "ifølge", a genitive with a reporting noun, a
   sentence that opens with a reporting body ("Medlemmene fra ..."), or any
   clause with a verb of reporting whose subject is not exactly the verified
   ministry or a self-reference ("departementet", "regjeringen",
   "proposisjonen"). The subject is the noun phrase next to the verb: a
   coordination holding any other party, a self-word after a qualifier
   ("den svenske regjeringen") or a preposition ("til departementet"), and a
   self-word inside a fronted adverbial ("Som departementet ...") never count
   as the ministry.

A span failing any layer keeps ``default_rule``.
"""

import hashlib
import re
from collections.abc import Iterable
from typing import Literal

from lovspor.forarbeider.document_extract import SourcePage
from lovspor.forarbeider.document_models import DocumentExtraction
from lovspor.forarbeider.page import stated_ministries
from lovspor.forarbeider.span_assessment_models import DocumentAuthorship

Kind = Literal["own_authority", "other_ministry", "third_party", "ambiguous"]
HeadingKind = Literal["evaluative", "own", "reported", "topical"]

_TOKEN = re.compile("[\\wÆØÅæøå][\\wÆØÅæøå'-]*|[.,;:()\u2013\u2014]")
_PUNCTUATION = frozenset(".,;:()\u2013\u2014")
_CONSULTATION = re.compile(
    r"høringsinstans|høringsuttalels|høringsinnspill|høringssvar|høringsrunde|høringen\b", re.I
)
#: Quotations of 40 characters or more: «...», \u201c...\u201d, "...", \u2018...\u2019.
_QUOTE = re.compile('«[^»]{40,}»|\u201c[^\u201d]{40,}\u201d|"[^"]{40,}"|\u2018[^\u2019]{40,}\u2019')
_REPORTING_NOUN = (
    r"(?:syn|vurdering|vurderinger|oppfatning|forslag|uttalelse|uttalelser|merknad|merknader"
    r"|anførsler|innspill|anbefaling|anbefalinger|kritikk|standpunkt|konklusjon|utredning"
    r"|rapport|mening|brev|innvending|innvendinger|bekymring|bekymringer|synspunkt"
    r"|synspunkter|kommentar|kommentarer|anslag|anslagene|innvending|innvendingene)"
)
_GENITIVE = re.compile(rf"\b([\wÆØÅæøå-]+s)\s+(?:[\wÆØÅæøå-]+\s+){{0,3}}{_REPORTING_NOUN}\b")
#: Headings that are the ministry's own evaluation: they pass "own" on to topical sub-headings.
_EVALUATIVE_HEADING = re.compile(
    r"(?:hovedinnholdet i proposisjonen|proposisjonens hovedinnhold"
    r"|departementets (?:vurdering|vurderinger|forslag|merknader)(?: og forslag)?"
    r"|regjeringens (?:vurdering|vurderinger|forslag)(?: og forslag)?"
    r"|økonomiske og administrative konsekvenser(?: av \w+)?"
    r"|merknader til (?:de enkelte )?(?:bestemmelsene|lovforslaget|endringene)(?: i .+)?"
    r"|tilråding)",
    re.I,
)
#: Headings of the ministry's own exposition: own only as the nearest heading.
_OWN_HEADING = re.compile(
    r"(?:innledning|bakgrunn(?:en)?(?: for (?:lovforslaget|forslaget|proposisjonen))?"
    r"|gjeldende rett|ikrafttredelse(?: og overgangs\w*)?|overgangs\w*)",
    re.I,
)
#: A label opening a span ("Datatilsynet: ..."): whatever follows is that party's.
_LABEL = re.compile(r"^\s*[A-ZÆØÅ][^:.;]{0,60}:\s+\S")
#: A passive with an agent ("støttes av X", "ble anbefalt av X") names who holds the view.
_AGENT = re.compile(r"\b(?:\w+s|(?:ble|blir|er|var|blitt)\s+\w+)\s+av\s+[A-ZÆØÅ]")
#: Support or opposition from a party ("støtte fra kommunene"): that party holds the view.
_BACKING = re.compile(
    r"\b(?:støtte|tilslutning|oppslutning|godkjennelse|godkjenning|aksept|motstand|gehør"
    r"|kritikk|innvending|anslag)\w*\s+(?:fra|hos|av)\s+"
    r"(?!(?:departementet|regjeringen)s?\b)\w",
    re.I,
)
#: Passive forms of the verbs of reporting.
_PASSIVE_SAYING = re.compile(
    r"\b(?:foreslås|anbefales|støttes|påpekes|fremheves|framheves|understrekes|vurderes|anses"
    r"|hevdes|kritiseres|etterlyses|fremholdes|framholdes|anslås|varsles|tviles|savnes)\b",
    re.I,
)
_REPORTS = frozenset({"utredningen", "utredningens", "rapporten", "rapportens"})
_NUMBERING = re.compile(r"^\s*(?:\d+(?:\.\d+)*\.?\s+)?")
_SELF = frozenset({"departementet", "regjeringen", "proposisjonen"})
_OWN_GENITIVE = frozenset({"departementets", "regjeringens", "proposisjonens"})
_BODIES = frozenset(
    {
        "arbeidsgruppen", "arbeidsgruppa", "utvalget", "ekspertgruppen", "medlemmene",
        "medlemmer", "medlemmet", "flertallet", "mindretallet", "instansene", "instansen",
        "kommisjonen", "komiteen", "lovutvalget", "høringsinstansene",
    }
)  # fmt: skip
_AMBIGUOUS = frozenset(
    {
        "flere", "mange", "noen", "enkelte", "andre", "samtlige", "alle", "ingen", "de",
        "han", "hun", "den", "det", "dette", "disse", "vi", "man", "begge",
    }
)  # fmt: skip
#: Words that may stand between a subject and its verb.
_BRIDGE = frozenset(
    {
        "har", "hadde", "ble", "blir", "er", "var", "vil", "skal", "kan", "ikke", "også",
        "tidligere", "derfor", "dessuten", "imidlertid", "likevel", "fortsatt",
    }
)  # fmt: skip
#: Lower-case words that may open a clause just before its subject.
_LEFT_EDGE = _BRIDGE | {"og", "at", "som", "så", "men", "dermed"}
#: Capitalised adverbial openers: never a subject; they front the clause (V2).
_OPENERS = frozenset(
    {
        "videre", "også", "etter", "for", "i", "her", "om", "både", "blant", "når",
        "dermed", "derfor", "dessuten", "samtidig", "likevel", "først", "så", "til", "med",
        "ved", "av", "på", "fra", "under", "som", "ifølge", "slik", "da", "nå",
    }
)  # fmt: skip
_FORMS = (
    "skriver skrev skrevet uttaler uttalte uttalt mener mente ment påpeker påpekte påpekt "
    "anfører anførte anført bemerker bemerket foreslår foreslo foreslått støtter støttet "
    "anbefaler anbefalte anbefalt advarer advarte advart understreker understreket fremhever "
    "fremhevet framhever framhevet sier sa sagt drøfter drøftet vurderer vurderte vurdert "
    "konkluderer konkluderte konkludert kommenterer kommenterte kommentert skisserer skisserte "
    "skissert hevder hevdet opplyser opplyste opplyst argumenterer argumenterte etterlyser "
    "etterlyste konstaterer konstaterte påstår påsto krever krevde presiserer presiserte "
    "fremholder fremholdt framholder framholdt anser anså ansett frykter fryktet ønsker "
    "ønsket kritiserer kritiserte kritisert etterspør etterspurte innvender innvendte "
    "uttrykker uttrykte uttrykt varsler varslet savner savnet anslår anslo anslått "
    "motsetter motsatte protesterer protesterte"
)
#: Verbs of reporting a view, by form; the value is a particle that must follow nearby.
_SAYING: dict[str, str | None] = {
    **dict.fromkeys(_FORMS.split()),
    **dict.fromkeys(["viser", "viste", "vist"], "til"),
    **dict.fromkeys(["peker", "pekte", "pekt"], "på"),
    **dict.fromkeys(["legger", "la", "lagt"], "grunn|vekt"),
    **dict.fromkeys(
        ["stiller", "stilte", "stilt"], "spørsmål|seg (?:bak|kritisk|skeptisk|negativ|positiv)"
    ),
    **dict.fromkeys(["ber", "ba", "bedt"], "om"),
    **dict.fromkeys(["tar", "tok", "tatt"], "opp|orde|avstand"),
    **dict.fromkeys(
        ["gir", "ga", "gitt"], "uttrykk|sin (?:tilslutning|støtte|godkjennelse|oppslutning|aksept)"
    ),
    **dict.fromkeys(["tviler", "tvilte", "tvilt"], "på"),
    **dict.fromkeys(["vil", "ville"], "(?:heller|helst) (?:ha|se|at)"),
    **dict.fromkeys(["deler", "delte", "delt"], "synet|syn|oppfatningen|bekymringen"),
    **dict.fromkeys(["slår", "slo", "slått"], "fast"),
    **dict.fromkeys(
        ["har", "hadde"],
        "innvending|innvendinger|motforestillinger|betenkeligheter|møtt (?:motstand|kritikk)",
    ),
    **dict.fromkeys(["stemmer", "stemte", "stemt"], "mot|for"),
    **dict.fromkeys(["møter", "møtte"], "innvendinger|motstand|kritikk"),
    **dict.fromkeys(["går", "gikk", "gått"], "imot|mot|inn|fram|frem"),
    **dict.fromkeys(["slutter", "sluttet"], "seg"),
    **dict.fromkeys(["tilrår", "tilrådde"], "at"),
    **dict.fromkeys(["kommer", "kom", "kommet"], "til at"),
    **dict.fromkeys(
        ["er", "var", "vært"],
        "enig|enige|uenig|uenige|kritisk|kritiske|positiv|positive|negativ|negative"
        "|bekymret|bekymra|imot|skeptisk|skeptiske|tilhenger|tilhengere|motstander|motstandere"
        "|^(?:ikke )?mot|^(?:ikke )?for (?:forslaget|forslagene|endringen|endringene|dette|en slik"
        "|et slikt)",
    ),
}
#: Passive forms that name no speaker: one asked ("blir bedt om"), an intent ("er ment å"),
#: an estimate ("er anslått til"), a notice ("er varslet"), a lack ("er savnet").
_PASSIVE_ONLY = frozenset({"bedt", "ment", "anslått", "varslet", "savnet"})
_PASSIVE_AUXILIARY = frozenset({"bli", "blir", "ble", "blitt", "er", "var", "vært"})
#: Phrasal uses that are not a view: "skriver under" (signs), "støtter opp om" (underpins).
_NOT_SAYING = {"skriver": "under", "skrev": "under", "skrevet": "under"} | dict.fromkeys(
    ["støtter", "støttet"], "opp"
)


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


def heading_kind(heading: str) -> HeadingKind:
    """The ministry's own evaluation, its own exposition, a report of others, or a topic.

    Own headings are an exact list: a heading that only starts like one
    ("Departementets oppsummering av innspillene") is a topic.
    """
    text = _NUMBERING.sub("", heading).strip().rstrip(".")
    words = {match.group(0).casefold() for match in _TOKEN.finditer(text)}
    if (
        re.search(r"høring", text, re.I)
        or words & (_BODIES | _REPORTS)
        or _reports_by_genitive(text)
    ):
        return "reported"
    if _EVALUATIVE_HEADING.fullmatch(text):
        return "evaluative"
    return "own" if _OWN_HEADING.fullmatch(text) else "topical"


def own_section(kinds: list[HeadingKind]) -> bool:
    """Whether the open heading chain, outermost first, is the ministry's own section.

    No heading in it reports others, and either the nearest heading is own or
    evaluative, or an evaluative heading above passes "own" on to the topics under it.
    """
    if not kinds or "reported" in kinds:
        return False
    return kinds[-1] in {"own", "evaluative"} or "evaluative" in kinds


def attribution(text: str, ministry: str) -> tuple[str, ...] | None:
    """The reasons ``text`` is the ministry's own text, or ``None`` when it may not be."""
    if _marked(text):
        return None
    tokens = [match.group(0) for match in _TOKEN.finditer(text)]
    kinds = [_clause_kind(tokens, index, ministry) for index in _saying(tokens)]
    if any(kind != "own_authority" for kind in kinds):
        return None
    return ("own_authority",) if kinds else ("neutral_description",)


def _marked(text: str) -> bool:
    """A consultation term, a long quotation, "ifølge", a reporting genitive, or a body opening."""
    return bool(
        _CONSULTATION.search(text)
        or _QUOTE.search(text)
        or re.search(r"\bifølge\b", text, re.I)
        or _reports_by_genitive(text)
        or _opens_with_body(text)
        or _LABEL.match(text) is not None
        or _AGENT.search(text) is not None
        or _BACKING.search(text) is not None
        or _reported_agent(text)
        or _reported_by_name(text)
    )


def _reported_agent(text: str) -> bool:
    """A verb of reporting in the passive, up to two words before "av", whose agent
    phrase holds any party but the ministry ("støttes også av politiet",
    "støttes av departementet og politiet")."""
    words = [match.group(0).casefold() for match in _TOKEN.finditer(text)]
    for index, word in enumerate(words):
        before = words[max(0, index - 3) : index]
        if word != "av" or not any(_passive_of_saying(w) for w in before):
            continue
        if any(w.removesuffix("s") not in _SELF for w in _agent_phrase(words[index + 1 :])):
            return True
    return False


#: Words that end an agent phrase: a clause or a following prepositional phrase.
_PHRASE_END = frozenset({"at", "som", "i", "på", "for", "til", "med", "om", "fra", "ved", "etter"})


def _agent_phrase(words: list[str]) -> list[str]:
    """The agent after "av", up to punctuation or a clause or preposition; "og" dropped."""
    phrase: list[str] = []
    for word in words:
        if word in _PUNCTUATION or word in _PHRASE_END:
            break
        if word != "og":
            phrase.append(word)
    return phrase


def _passive_of_saying(word: str) -> bool:
    """An s-passive, or a participle of a plain verb of reporting. A particle verb
    ("tatt med", "gitt", "lagt") reports only with its particle, so its participle
    before "av" is no reporting passive ("tatt med av pedagogiske hensyn")."""
    participle = word.endswith("t") and word in _SAYING and _SAYING[word] is None
    return participle or _PASSIVE_SAYING.fullmatch(word) is not None


def _reported_by_name(text: str) -> bool:
    """A span naming a report or reporting body together with any verb of reporting."""
    words = {match.group(0).casefold() for match in _TOKEN.finditer(text)}
    if not words & (_BODIES | _REPORTS):
        return False
    return bool(_PASSIVE_SAYING.search(text) or words & set(_SAYING))


def _opens_with_body(text: str) -> bool:
    """Whether a sentence opens with a reporting body ("Medlemmene fra ..."), so reports it."""
    for sentence in re.split(r"(?<=[.!?:])\s+", text):
        first = _TOKEN.match(sentence.strip())
        if first is not None and first.group(0).casefold() in _BODIES:
            return True
    return False


def _reports_by_genitive(text: str) -> bool:
    """Whether a genitive other than the ministry's own self-reference heads a reporting noun."""
    return any(match.group(1).casefold() not in _OWN_GENITIVE for match in _GENITIVE.finditer(text))


def _saying(tokens: list[str]) -> Iterable[int]:
    """The index of every verb of reporting with its particle; phrasal and passive uses left out."""
    for index, token in enumerate(tokens):
        lowered = token.casefold()
        if token.isupper() or lowered not in _SAYING or _not_a_view(tokens, index, lowered):
            continue
        particle = _SAYING[lowered]
        nearby = " ".join(tokens[index + 1 : index + 9]).casefold()
        if particle is None or re.search(rf"\b(?:{particle})\b", nearby):
            yield index


def _not_a_view(tokens: list[str], index: int, lowered: str) -> bool:
    """A phrasal use ("skriver under", "støtter opp") or a passive naming no speaker."""
    following = tokens[index + 1].casefold() if index + 1 < len(tokens) else ""
    if _NOT_SAYING.get(lowered) == following:
        return True
    previous = tokens[index - 1].casefold() if index else ""
    return lowered in _PASSIVE_ONLY and previous in _PASSIVE_AUXILIARY


def _clause_kind(tokens: list[str], index: int, ministry: str) -> Kind:
    """The verb's subject: the phrase before it at a clause edge, else the phrase after it."""
    before, left = _run_before(tokens, index)
    if before and _at_clause_edge(left):
        return _phrase_kind(before, ministry)
    after = _run_after(tokens, index)
    return _phrase_kind(after, ministry) if after else "ambiguous"


def _run_before(tokens: list[str], index: int) -> tuple[list[str], str | None]:
    """The subject phrase before the verb (bridging words skipped), and the token left of it."""
    position = index
    while position > 0 and tokens[position - 1].casefold() in _BRIDGE:
        position -= 1
    start = position
    while start > 0 and _in_phrase(tokens[start - 1]):
        start -= 1
    return tokens[start:position], tokens[start - 1] if start else None


def _run_after(tokens: list[str], index: int) -> list[str]:
    """The subject phrase just after the verb (inverted word order)."""
    end = index + 1
    while end < len(tokens) and _in_phrase(tokens[end]):
        end += 1
    return tokens[index + 1 : end]


def _in_phrase(token: str) -> bool:
    """Whether a token can belong to a subject phrase: a name, a self-word, a body, "og"."""
    lowered = token.casefold()
    if token in _PUNCTUATION or (lowered in _OPENERS and token[:1].isupper()):
        return False
    named = token[:1].isupper() or lowered.endswith(("departementet", "departementene"))
    return named or lowered in _SELF | _BODIES | _AMBIGUOUS or lowered == "og"


def _at_clause_edge(left: str | None) -> bool:
    """Whether the phrase before the verb starts a clause, so it is the verb's subject."""
    if left is None or left in _PUNCTUATION:
        return True
    return left.casefold() in _LEFT_EDGE and not left[:1].isupper()


def _phrase_kind(phrase: list[str], ministry: str) -> Kind:
    """Own authority only when the whole phrase is the verified ministry or one self-word."""
    words = [word for word in phrase if word.casefold() != "og"]
    whole = " ".join(phrase).casefold() == ministry.casefold()
    if whole or (len(words) == 1 and words[0].casefold() in _SELF):
        return "own_authority"
    kinds = {_kind(word) for word in words}
    return "third_party" if "third_party" in kinds or len(kinds) != 1 else kinds.pop()


def _kind(word: str) -> Kind:
    """The kind of one word of a subject phrase that is not the verified ministry."""
    lowered = word.casefold()
    if lowered.endswith(("departementet", "departementene")) or lowered in _SELF:
        return "other_ministry"
    if lowered in _AMBIGUOUS:
        return "ambiguous"
    return "third_party"
