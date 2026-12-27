"""#1134 rule A, closed template list (owner decision 2026-12-04, recorded on #1134).

A title word untitles nothing only when its whole clause matches one of these templates, each
a shape seen in the pinned Lovtidend members. There is no heuristic beside them: a clause that
matches none fails closed (``retitle``). The templates name units explicitly (``§ 5``,
``kapittel 3``, ``avsnitt II``, ``femte kapittel``) and heading words explicitly
(``overskrift``, a unit's ``tittel``, ``paragraf``/``kapittel``/``del``/``avsnitt``
compounds). Compounds such as "Hovedoverskriften" or "Undertittelen" match none.
"""

import re

from lovspor.legaltime.retitle_prose import PINNED_SENTENCES

_ROMAN = r"[IVXLC]+"
_ORD = (
    r"(?:første|annen|annet|andre|tredje|fjerde|femte|sjette|sjuende|syvende|åttende|niende"
    r"|tiende|ellevte|tolvte|trettende|fjortende|siste|\d+(?:de|te|\.))"
)
_SUFFIX = r"[a-hj-zA-HJ-Z]"  # a section's letter, never the preposition "i"
_NUMBER = rf"\d+[A-Za-z]?(?:-\d+[a-z]?)?(?: ?{_SUFFIX}(?![\wæøå]))?"
_SEC = rf"§§? ?{_NUMBER}(?:(?:,| og| til) (?:ny |nye )?(?:§ ?)?{_NUMBER})*"
_CHAPTER = (
    rf"(?:[Kk]apit+e?l(?:et)?|[Kk]ap\.) ?"
    rf"(?:\d+(?: ?{_SUFFIX}(?![\wæøå]))?(?: {_ROMAN})?|{_ROMAN}(?: ?{_SUFFIX}(?![\wæøå]))?)"
    rf"(?:(?:,| og| til) (?:\d+|{_ROMAN}))*"
)
_SUBUNIT = (
    rf"(?:(?:[Aa]vsnitt|[Pp]unkt|[Dd]el|[Uu]nderkapittel) (?:{_ROMAN}|\d+)(?: ?[A-Z])?"
    rf"(?:(?:,| og) {_ROMAN})*|(?:nytt )?romertall {_ROMAN})"
)
_ORDINAL_UNIT = rf"(?:[Ll]ovens )?(?i:{_ORD}) (?:kapittel|del)"
_BARE_UNIT = rf"(?:{_SEC}|{_CHAPTER}|(?:lovens )?{_SUBUNIT}|{_ORDINAL_UNIT})"
_UNIT = (
    rf"(?:(?:[Nn]ytt|[Nn]ye|[Nn]y|[Nn]åværende) )?{_BARE_UNIT}"
    rf"(?: nr\. \d+)?(?: (?:i |til )?(?:{_CHAPTER}|{_SUBUNIT}))?(?: (?:{_ORD} )+(?:ledd|punktum))?"
)
_PREFIX = (
    r"(?:[Pp]aragraf|[Kk]apittel|[Kk]apitteldel|[Dd]el|[Aa]vsnitts?|[Mm]ellom|[Ss]ide|[Uu]nder)"
)
_HEADING = rf"(?:{_PREFIX}?[Oo]verskrift(?:en|a|ene)?|{_PREFIX}overskrift|[Tt]it+el(?:en)?)"
_NEW = r"(?:(?:[Nn]y|[Nn]ye|[Nn]ytt) )?"
_UNIT_HEADING = rf"{_PREFIX}overskrift(?:en|a|ene)?"
_NO_LAW = r"(?![^.]*\b(?:[Ll]ov|[Ll]ova|[Ll]oven|[Ll]ovens|[Ll]ovas)\b)"
# A free-text slot never crosses a sentence (".", ":", ";", a newline; abbreviations excepted)
# and never holds a title word, in any case and inside compounds.
_STEM = r"(?i:overskrift|navn|namn|tit+e?l|titl|betegnelse|nemning)"
# An abbreviation never ends a sentence: one followed by a capital letter is refused.
_FREE = rf"(?:(?:o\.a\.|m\.v\.|mv\.|m\.m\.)(?!\s*[A-ZÆØÅ])|(?!{_STEM})[^.:;\n«»])"
_QUOTED = rf"«(?:[IVXLC\d]+\. )?{_FREE}+»"
_PARTS = (
    rf"(?:(?:,| og) (?:(?:nytt|nye|ny|{_ORD}|og|til|i|paragrafens) )*(?:ledd|punktum|innledningen"
    rf"|innholdsfortegnelse|innledningen til {_ORD} ledd|nr\. \d+(?: (?:til|og) \d+)?)"
    rf"(?: {_ORD} punktum)?)*"
)
_VERB = (
    r"(?:skal lyde:|skal lyda:|skal lyde slik:|oppheves\.?|vert oppheva\.?|skal opphevast\.?"
    r"|blir oppheva\.?|endres til:)"
)
_ITEM = r"(?:\d+\. )?"
_TERM = rf"(?:(?:betegnelsen|ordet|ordene|uttrykket) )?{_QUOTED} (?:endres til|erstattes med)"
_WHERE = r"(?:til|i|for|på|foran|før|etter|mellom)"
_LOCATION_WORD = re.compile(
    rf"§§?|,|\d+[A-Za-z]?(?:-\d+[a-z]?)?(?:_{_SUFFIX})?|{_ROMAN}|nr\.?|bokstav(?:ene)?_[a-zæøå]|ledd"
    r"|leddet"
    rf"|punktum|punktumet|strekpunkt|og|i|til|[Nn]åværende|nytt|ny|nye|selve|bestemmelsen|\(?to|steder\)?"
    rf"|[Kk]apit+e?l(?:et)?|[Kk]ap|[Aa]vsnitt|[Dd]el|innledningen|(?i:{_ORD})|{_HEADING}"
)
_UNIT_NUMBER = re.compile(rf"\d+[A-Za-z]?(?:-\d+[a-z]?)?(?:_{_SUFFIX})?|{_ROMAN}")
_JOINED = re.compile(rf"(?<=\d) (?={_SUFFIX}(?![\wæøå]))")  # ``§ 52 a``: one unit number
_LETTERS = re.compile(r"\bbokstav(?:ene)? [a-zæøå](?:(?:,| og) [a-zæøå](?![\wæøå]))*")
_ROMAN_WORD = re.compile(_ROMAN)
_ROMAN_UNIT = re.compile(r"[Kk]apit+e?l|[Kk]ap|[Aa]vsnitt|[Dd]el")
_LOCATION_UNIT = re.compile(r"§§?|[Kk]apit+e?l|[Kk]ap|[Aa]vsnitt|[Dd]el")

INSTRUCTION = tuple(
    re.compile(pattern)
    for pattern in (
        # § 5 overskriften skal lyde: / Kapittel 15 avsnitt IV, overskrifta, skal lyde:
        rf"{_ITEM}(?:I |Endringen i )?{_UNIT}\.?,? (?:{_ORD} )?{_NEW}{_HEADING}{_PARTS},? {_VERB}",
        # Overskriften til § 2-3 skal lyde: / Ny overskrift § 1 skal lyde: / Deloverskrift III
        # til kapittel 3 oppheves. / Overskriften til kapittel 18 i loven skal lyde:
        rf"{_ITEM}{_NEW}{_HEADING}(?: {_ROMAN})?{_PARTS}(?: {_WHERE})?"
        rf" (?:lovens |[a-zæøå]+lov(?:en|a) )?{_UNIT}"
        rf"(?: (?:og|til) {_UNIT})?(?: i lov(?:en|a))?{_PARTS} {_VERB}",
        # Mellom kapittel 6 overskriften og § 27 skal ny overskrift lyde: / Etter § 418 skal nytt
        # avsnitt IV overskrifta lyde:
        rf"{_ITEM}(?:Mellom|Foran|Etter) {_UNIT}(?: {_HEADING})?(?: og {_UNIT})? skal"
        rf" (?:{_UNIT} )?{_NEW}{_HEADING}(?: (?:til|foran|i) {_UNIT})? lyde:",
        # I § 5 skal overskriften lyde: / I kapittel 4 skal ny underoverskrift etter § 4-10 og
        # foran nye §§ 4-11 til 4-17 lyde:
        rf"{_ITEM}(?:I )?{_UNIT}(?: {_UNIT})?(?: med {_UNIT})? skal (?:ny |nye )?{_HEADING}"
        rf"(?: {_ROMAN})?"
        rf"(?: (?:og )?{_WHERE} {_UNIT})*{_PARTS} lyde:",
        # §§ 14-1 til 14-6 samt overskriften Utlegg oppheves. (lti/2025/nl-20250425-012)
        rf"{_ITEM}{_UNIT} samt {_HEADING} [A-ZÆØÅ][\wæøå]* {_VERB}",
        # Overskriften til avsnitt IV i kapittel 14 flyttes til etter § 14-17.
        rf"{_ITEM}{_HEADING} til {_UNIT} flyttes til (?:etter|foran|før) {_UNIT}\.",
        # Underoverskriften til kapittel 15 I Omsetningsoppgaven oppheves.
        rf"{_ITEM}{_HEADING} til {_UNIT}(?: {_ROMAN})? [A-ZÆØÅ]{_FREE}* {_VERB}",
        # Overskriften til kapittel III A, plassert umiddelbart foran § 17a, skal lyde:
        rf"{_ITEM}{_HEADING} til {_UNIT}, plassert umiddelbart (?:foran|etter) {_UNIT}, skal lyde:",
        # I kapittel 12 oppheves avsnittsoverskriften «I. Virksomhetskrav for regulerte markeder».
        rf"{_ITEM}I {_UNIT} oppheves {_HEADING} {_QUOTED}\.",
        # Endringane i domstolloven § 53, overskrifta i kapittel 4, §§ 71 og 86 a vert oppheva.
        r"Endring(?:ane|ene) i [a-zæøå]+lov(?:en|a) (?P<where>[^«\n]+) (?:vert oppheva|oppheves)\.",
        # Betegnelsen «kirkelig fellesråd» endres i følgende paragrafer til «…»: § 3 overskriften …
        rf"(?:Betegnelsen|Ordet|Ordene|Uttrykket) {_QUOTED} endres i følgende"
        rf" (?:paragrafer|bestemmelser) til {_QUOTED}: (?P<where>[^\n]+)",
        # Nåværende § 8 a blir ny § 11. Overskriften og første ledd innledningen skal lyde:
        rf"{_ITEM}Nåværende {_UNIT} blir (?:ny )?{_UNIT}\. {_HEADING}{_PARTS}(?: innledningen)?"
        r" skal lyde:",
        # Overskrifta «V. Forsørgingstillegg» i kapittel 3 blir oppheva.
        rf"{_ITEM}{_HEADING} {_QUOTED} i {_UNIT} {_VERB}",
        # 5-8 overskriften skal lyde: (lti/2011/nl-20110624-030, the § left out)
        rf"{_ITEM}\d+-\d+[a-z]? {_HEADING} skal lyde:",
        # I kapittel 1 A oppheves kapitteloverskriften. / I kapittel 5 oppheves overskriftene til
        # avsnitt II, III og IV.
        rf"{_ITEM}I {_UNIT} oppheves {_HEADING}(?: til {_UNIT})?\.",
        # I lov 13. juni 1980 nr. 24 om ligningsforvaltning skal overskriften til § 3 lyde:
        rf"{_ITEM}I lov \d+\. \w+ \d{{4}} nr\. \d+ {_FREE}*? skal (?:{_UNIT} )?{_HEADING}"
        rf"(?: til {_UNIT})?{_PARTS} lyde:",
        # I § 5-8 overskriften og andre ledd skal betegnelsen «x» endres til / I § 19 overskriften
        # skal ordet «x» erstattes med ordet «y».
        rf"{_ITEM}I (?P<where>[^«\n]+) skal {_TERM}(?: (?:ordet |ordene )?{_QUOTED}\.?)?",
        # § 2-6 får tittelen: / Nåværende § 2-2 blir ny § 2-7 som får tittelen: / § 85 skal ha
        # slik ny overskrift: Midlertidige eller transportable bygninger
        rf"{_ITEM}(?:Nåværende {_UNIT} blir (?:ny )?)?{_UNIT}(?: med {_UNIT})?(?: som| og)?"
        rf" (?:får|skal ha) (?:slik |ny |følgende )*{_HEADING}(?::(?: {_NO_LAW}{_FREE}*)?"
        rf"| {_QUOTED}\.?)?",
        # I kapittel 3 får § 3-1 tittelen: Andelseiernes rådighet og ansvar
        rf"{_ITEM}I {_UNIT} får {_UNIT} {_HEADING}:(?: {_NO_LAW}{_FREE}*)?",
        # Nåværende § 3-1 blir § 3-2 og overskriften skal lyde:
        rf"{_ITEM}Nåværende {_UNIT} blir (?:ny )?{_UNIT},? og {_HEADING} skal lyde:",
        # Avgiftsmyndigheten blir kapittel IV med samme overskrift.
        rf"{_NO_LAW}[A-ZÆØÅ]{_FREE}* blir {_UNIT} med (?:samme {_HEADING}|{_HEADING} {_FREE}+)\.",
        # Nåværende § 16-40 med deloverskrift blir ny § 16-41.
        rf"{_ITEM}Nåværende {_UNIT} med {_HEADING} blir (?:ny )?{_UNIT}\.",
        # Kapitteloverskrift flyttes og skal lyde: / Ny kapitteloverskrift skal lyde:
        rf"{_ITEM}{_NEW}{_UNIT_HEADING}(?: flyttes og)? (?:skal lyde:|endres til:?)",
        # Kapitteloverskriftene 1 til 5 oppheves.
        rf"{_ITEM}{_UNIT_HEADING} \d+ til \d+ {_VERB}",
        # Overskrifta til kapittel 4 blir sett inn før § 21 og skal lyde: / Kapitteloverskriften
        # til kapittel 10 plasseres mellom § 9 og § 10 og skal lyde:
        rf"{_ITEM}{_HEADING} til {_UNIT}(?:, som ført opp før {_UNIT},)? (?:blir sett inn"
        rf"|plasseres) {_WHERE} {_UNIT}(?: og {_UNIT})? og skal lyde:",
        # Overskrifta til kapittel 3, som ført opp før § 6, blir oppheva.
        rf"{_ITEM}{_HEADING} til {_UNIT}, som ført opp før {_UNIT}, {_VERB}",
        # Ny § 16-50 og ny deloverskrift skal lyde: / Ny overskrift og nye §§ 16b til 16e
        rf"{_ITEM}{_UNIT} og {_NEW}{_HEADING} skal lyde:",
        rf"{_ITEM}Ny overskrift og nye {_SEC} skal lyde:",
        # Det samme gjelder overskriftene til §§ 1, 2 og 3.
        rf"Det samme gjelder {_HEADING} til {_UNIT}\.",
        # Etter kapitteloverskriften i kapittel 10 skal ny innholdsfortegnelse lyde:
        rf"{_ITEM}Etter {_HEADING} i {_UNIT} skal ny innholdsfortegnelse lyde:",
        # Avsnittets tittel skal lyde: (lti/2001/nl-20010615-041)
        rf"{_ITEM}(?:Avsnittets|Kapitlets|Paragrafens) tittel skal lyde:",
        # § 6-70 med deloverskrift skal lyde: / Kapittel II nr. 4 med kapitteloverskrift oppheves.
        rf"{_ITEM}{_UNIT} med (?:tilhørende |ny )?{_HEADING} {_VERB}",
        # Noten under tittelen første punktum skal lyde:
        rf"{_ITEM}Noten under tittelen(?: {_ORD} punktum)? skal lyde:",
    )
)
_QUOTED_LEAD = re.compile(rf"^{_QUOTED} ?(?:i|på)?:? ?")  # ``«gravplass» i: Overskriften i …``
BARE_BLOCK_HEADING = re.compile(r"(?:Ny )?Overskrift(?:en|a)? skal lyde:")
_CITED_LAW = (
    r"lov \d{1,2}\. [a-zæøå]+ \d{4} nr\. \d+"
    rf"(?: om (?:(?!\b(?:skal|lyd[ae])\b)(?!,)(?!§){_FREE})+?)?"
    rf"(?: §§? \d+[a-z]?(?:-\d+[a-z]?)?(?: (?:{_ORD}|ledd|punktum|og))*)?"
)
REFERENCE = re.compile(  # lti/2005/nl-20050527-031 kapittel 5 item 3: a closed list of laws only
    rf"{_ITEM}Tilvisinga til tittelen på gjeldande [a-zæøå]+ endrast til tittelen på den nye lova"
    rf" i følgjande lover: {_CITED_LAW}(?:(?:, | og ){_CITED_LAW})*\.?"
)


def instruction(clause: str) -> bool:
    """An instruction clause that changes or repeals a unit's heading, and only that."""
    text = clause.strip()
    for template in INSTRUCTION:
        match = template.fullmatch(text)
        if match is not None:
            where = match.groupdict().get("where")
            return where is None or locations(where)
    return False


def locations(clause: str) -> bool:
    """A location list naming only units, their parts and their headings, a unit first: read
    word by word against a closed vocabulary (no backtracking over long lists)."""
    text = _QUOTED_LEAD.sub("", clause.strip()).rstrip(".:;")
    joined = _LETTERS.sub("bokstav_x", _JOINED.sub("_", text))
    words = re.findall(r"§§?|,|[^\s,§]+", joined)  # a comma stays a word: it ends a unit
    if not words or not all(_LOCATION_WORD.fullmatch(word) for word in words):
        return False
    headings = [i for i, word in enumerate(words) if re.fullmatch(_HEADING, word)]
    unit = next((i for i, word in enumerate(words) if _LOCATION_UNIT.fullmatch(word)), None)
    return unit is not None and all(_governed_at(words, i) for i in headings)


def _governed_at(words: list[str], at: int) -> bool:
    """``§ 100 a overskriften``: a unit right before it, nothing between but its number; or
    ``Overskriften i kapittel 1``: the unit right after ``i``/``til``."""
    if (
        at > 0
        and words[at - 1] != ","
        and _numeral_of_its_unit(words, at)
        and _unit_before(words, at)
    ):
        return True  # never across ``§ 3, tittelen`` or a loose numeral (``§§ 3 og 4 II tittelen``)
    preposition, unit = [*words[at + 1 : at + 3], "", ""][:2]
    return preposition in ("i", "til") and bool(_LOCATION_UNIT.fullmatch(unit))


def _numeral_of_its_unit(words: list[str], at: int) -> bool:
    """A roman numeral right before the heading word counts only as the number of the unit word
    right before it (``avsnitt III overskriften``, lti/2026/nl-20260619-045)."""
    if not _ROMAN_WORD.fullmatch(words[at - 1]):
        return True
    return at > 1 and _ROMAN_UNIT.fullmatch(words[at - 2]) is not None


def _unit_before(words: list[str], at: int) -> bool:
    j = at - 1
    while j >= 0 and _UNIT_NUMBER.fullmatch(words[j]):
        j -= 1
    if j < at - 1 and j >= 0 and _LOCATION_UNIT.fullmatch(words[j]):
        return True
    return j < at - 1 and "§§" in words[:at]  # ``§§ 6-2 første ledd, 13-14 overskriften``


def new_text(clause: str) -> bool:
    """New text or the law's own prose that changes no title: a heading template, a location
    list, or exactly one pinned sentence (``retitle_prose``), never a pattern."""
    text = clause.strip()
    if instruction(text) or locations(text):
        return True
    normalised = " ".join(text.split())
    return normalised in PINNED_SENTENCES
