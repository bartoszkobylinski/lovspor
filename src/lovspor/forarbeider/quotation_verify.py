"""Is a quotation in an Innst. L word for word its stated source, as it read then? (#1391)

A quotation is a ``Sitat`` block: every span of one quote group, read together,
and the plain paragraph just before it, which names the source. Only the last
sentence of that paragraph is read, so a reference earlier in it never names
the block. The quotation is admitted by :data:`QUOTATION_RULE` in one of two
ways, and in no other:

1. **A statute** (``statute``). The sentence names exactly one act by its name
   ("naturmangfoldloven", "Grunnloven", "bioteknologilovens") and exactly one
   provision ("§ 18", "jf. § 1-1"), or the quotation opens with that
   provision's heading ("«§ 18. (...)") and the two agree. The name must
   belong to exactly one act in the sources. The version is the one in force
   on the date the committee signed the Innst. (``Sign/Dato``): a lovverk
   version whose last change in force is on or before that day, retrieved on
   or after it. Every such version must give the same text, or none is chosen;
   the proof names the earliest of them.
   A document without one signature date, an act with no version covering
   that day (lovverk's history begins in 2026), or a provision not found once
   in it, leaves the quotation unproved by this way.

   **Origin only** (``statute_announcement``, rule
   :data:`~lovspor.forarbeider.quotation_announcement_models.ORIGIN_RULE`, owner
   decisions 2026-12-22), tried only when the first way fails: the same
   reference and act, and the quotation found in exactly one unit of the staged
   Lovtidend announcements
   (:class:`~lovspor.forarbeider.quotation_announcement_models.AnnouncementSources`):
   that act's provision as one announcement, enacting or amending, printed it,
   published on or before the signature date. A quotation two units hold, or
   that only units of several announcements together would hold, is not
   proved: units are never joined. The proof says ``valid_on: null`` and
   ``in_force_claim: false``: it proves the announced wording, never that the
   wording was in force.
2. **An official document lovverk publishes** (``official_document``). The
   sentence cites exactly one "Prop. N L (YYYY-YYYY)" or "Innst. N L
   (YYYY-YYYY)" (either dash), or says "proposisjonen", which is the Prop. L the Innst.'s
   ``Kildedok`` names; it names no act. Exactly one published document must
   carry that citation.

The quotation must then be a contiguous part of the source's text (the whole
or a part, never pieces of it), at least :data:`MIN_QUOTED` characters long,
after this normalisation only, applied to both sides: Unicode NFC; quotation
marks removed; dashes made one hyphen; Markdown links reduced to their text;
a list marker at the start of a paragraph or list item removed (lovverk
numbers lettered lists); whitespace and line breaks made one space. An elision
("(...)"), an added word or another wording is not a match. The quoted text
itself is never replaced: what is published is the span as the source writes
it.

A verb, a name or a party is never resolved. Nothing is fetched here.
"""

import re
import unicodedata
from collections.abc import Sequence
from datetime import date
from typing import Final, NamedTuple

from lovspor.forarbeider.document_models import DocumentExtraction, Span
from lovspor.forarbeider.quotation_announcement_models import (
    AnnouncedUnit,
    AnnouncementProof,
    AnnouncementSources,
)
from lovspor.forarbeider.quotation_models import (
    QUOTATION_RULE,
    OfficialDocument,
    Provision,
    QuotationProof,
    QuotationSources,
    StatuteVersion,
    sha256_text,
)

#: The shortest normalised quotation that can be matched; a shorter one proves nothing.
MIN_QUOTED: Final = 20
_MONTHS: Final = (
    "januar",
    "februar",
    "mars",
    "april",
    "mai",
    "juni",
    "juli",
    "august",
    "september",
    "oktober",
    "november",
    "desember",
)
_SIGNED = re.compile(r"den (\d{1,2})\.\s*([a-zæøå]+)\s+(\d{4})$")
_ACT = re.compile(r"(?<![\wæøå-])([A-ZÆØÅa-zæøå][a-zæøå-]*?(?:loven|lova))s?(?![\wæøå-])")
_GENERIC = frozenset({"loven", "lova"})
#: "§§ 17 og 18" names several provisions: never one.
_SEVERAL: Final = "§§"
_SECTION = re.compile(r"§\s*(\d+(?:\s*-\s*\d+)?(?:\s?[a-zæøå](?![\wæøå]))?)")
_HEADING = re.compile(r"^«?\s*§\s*(\d+(?:\s*-\s*\d+)?(?:\s?[a-zæøå](?![\wæøå]))?)\s*\.")
_CITATION = re.compile(r"\b(Prop|Innst)\.\s*(\d+)\s*L\s*\((\d{4})\s*[\u2013-]\s*(\d{4})\)")
_OWN = re.compile(r"\bproposisjonen\b", re.IGNORECASE)
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-ZÆØÅ«])")
_QUOTES = str.maketrans("", "", '«»“”„"')
_DASHES = re.compile("[\u2010\u2011\u2012\u2013\u2014\u2212]")
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_LIST_MARK = re.compile(r"^(?:[a-zæøå]|\d{1,2})[.)]\s+")
_SPACE = re.compile(r"\s+")


class Reference(NamedTuple):
    """What the sentence before a quotation names: acts, provisions, documents."""

    acts: frozenset[str]
    sections: frozenset[str]
    citations: frozenset[str]
    own_proposition: bool


class QuoteContext(NamedTuple):
    """What a quotation is checked against: the sources, the signature date, the own Prop.,
    and the staged Lovtidend announcements, if any."""

    sources: QuotationSources
    signed_on: date | None
    own_proposition: str | None
    announcements: AnnouncementSources | None = None


def quote_context(
    extraction: DocumentExtraction,
    sources: QuotationSources,
    announcements: AnnouncementSources | None = None,
) -> QuoteContext:
    signed, own = signature_date(extraction), own_proposition(extraction)
    return QuoteContext(sources, signed, own, announcements)


#: What a statute quotation names: one act's name and one provision.
_Named = tuple[str, str]


def signature_date(extraction: DocumentExtraction) -> date | None:
    """The date in the one ``Sign/Dato`` span ("den 19. april 2017"); ``None`` otherwise."""
    stated = [
        span.text
        for part in extraction.parts
        for span in part.entries
        if isinstance(span, Span) and span.locator.split("/")[-1] == "Dato[1]"
    ]
    found = _SIGNED.search(stated[0].strip()) if len(stated) == 1 else None
    if found is None or found[2] not in _MONTHS:
        return None
    try:
        return date(int(found[3]), _MONTHS.index(found[2]) + 1, int(found[1]))
    except ValueError:
        return None


def own_proposition(extraction: DocumentExtraction) -> str | None:
    """The one Prop. L the front matter's ``Kildedok`` names, as cited; ``None`` otherwise."""
    front = extraction.parts[0].entries if extraction.parts else ()
    stated = [e.text for e in front if isinstance(e, Span) and e.locator == "Kildedok[1]"]
    cited = citations(stated[0]) if len(stated) == 1 else frozenset()
    if len(cited) != 1 or not stated[0].strip().startswith("Prop."):
        return None
    return next(iter(cited))


def citations(text: str) -> frozenset[str]:
    """Every "Prop. N L (YYYY-YYYY)" and "Innst. N L (YYYY-YYYY)" in ``text``, in one form."""
    return frozenset(f"{k}. {n} L ({a}\u2013{b})" for k, n, a, b in _CITATION.findall(text))


def reference(text: str) -> Reference:
    """What the last sentence of ``text`` names."""
    sentence = _SENTENCE.split(text.strip())[-1]
    acts = {name.lower() for name in _ACT.findall(sentence)} - _GENERIC
    sections = {_section(raw) for raw in _SECTION.findall(sentence)}
    return Reference(
        acts=frozenset(acts),
        sections=frozenset(sections | ({_SEVERAL} if "§§" in sentence else set())),
        citations=citations(sentence),
        own_proposition=bool(_OWN.search(sentence)),
    )


def heading_section(text: str) -> str | None:
    """The provision a quotation opens with ("«§ 18. (...)"), if it opens with one."""
    found = _HEADING.match(text)
    return _section(found[1]) if found else None


def _section(raw: str) -> str:
    return _SPACE.sub("", raw)


def normal(segments: Sequence[str]) -> str:
    """The segments, each normalised as the module states, joined by one space."""
    return " ".join(filter(None, (_normal_segment(segment) for segment in segments)))


def _normal_segment(segment: str) -> str:
    text = _LINK.sub(r"\1", unicodedata.normalize("NFC", segment)).translate(_QUOTES)
    text = _SPACE.sub(" ", _DASHES.sub("-", text)).strip()
    return _LIST_MARK.sub("", text)


def verify_quotation(
    quote: Sequence[str], before: str, context: QuoteContext
) -> QuotationProof | AnnouncementProof | None:
    """The proof that ``quote`` is its stated source, or ``None`` when it is not proved."""
    named = reference(before)
    quoted = normal(quote)
    if len(quoted) < MIN_QUOTED:
        return None
    if named.acts:
        return _statute(quote[0], quoted, named, context)
    return _official(quoted, named, context)


def _statute(
    first: str, quoted: str, named: Reference, context: QuoteContext
) -> QuotationProof | AnnouncementProof | None:
    """Rule 1, the wording in force; when it fails, rule 2, the announced wording."""
    provision = _named_provision(first, named)
    if provision is None or context.signed_on is None:
        return None
    return _wording_in_force(quoted, provision, context) or _announced(quoted, provision, context)


def _named_provision(first: str, named: Reference) -> _Named | None:
    """The one act and the one provision the sentence (or the quotation's heading) names."""
    opened = heading_section(first)
    sections = set(named.sections) | ({opened} if opened is not None else set())
    if len(named.acts) != 1 or len(sections) != 1 or named.citations or named.own_proposition:
        return None
    (name,), (section,) = named.acts, sections
    return name, str(section)


def _wording_in_force(
    quoted: str, provision: _Named, context: QuoteContext
) -> QuotationProof | None:
    name, section = provision
    acts = {v.act_id for v in context.sources.statutes if name in v.names}
    if len(acts) != 1 or context.signed_on is None:
        return None
    found = _in_force(context.sources.statutes, acts.pop(), section, context.signed_on)
    if found is None or quoted not in (whole := normal(found[1].text.splitlines())):
        return None
    return _statute_proof(found, context.signed_on, full=quoted == whole)


def _announced(quoted: str, provision: _Named, context: QuoteContext) -> AnnouncementProof | None:
    """Rule 2: the one announced unit of the one named act holding the quotation."""
    name, section = provision
    acts = {(v.act_id, v.ref_id) for v in context.sources.statutes if name in v.names}
    announced, signed = context.announcements, context.signed_on
    if len(acts) != 1 or announced is None or signed is None:
        return None
    ((act_id, ref_id),) = acts
    found = [
        (unit, whole)
        for unit in announced.units
        if unit.act_ref_id == ref_id and unit.section == section and unit.published_on <= signed
        if quoted in (whole := normal(unit.text.splitlines()))
    ]
    if len(found) != 1:
        return None
    ((unit, whole),) = found
    return _announcement_proof(act_id, unit, announced, full=quoted == whole)


def _announcement_proof(
    act_id: str, unit: AnnouncedUnit, announced: AnnouncementSources, *, full: bool
) -> AnnouncementProof:
    return AnnouncementProof(
        source_document_id=act_id,
        locator=f"§ {unit.section}",
        announcement=unit.announcement,
        role=unit.role,
        archive_sha256=announced.archive_sha256,
        member=unit.member,
        member_sha256=unit.member_sha256,
        index_version=announced.index_version,
        source_text_sha256=sha256_text(unit.text),
        match="full" if full else "partial",
    )


def _in_force(
    statutes: Sequence[StatuteVersion], act_id: str, section: str, day: date
) -> tuple[StatuteVersion, Provision] | None:
    """The provision as in force on ``day``: every covering version agreeing, or ``None``."""
    found = [
        (version, provision)
        for version in statutes
        if version.act_id == act_id and version.in_force_from <= day <= version.recorded_on
        for provision in version.provisions
        if provision.section == section
    ]
    texts = {normal(provision.text.splitlines()) for _, provision in found}
    if len(texts) != 1:
        return None
    return min(found, key=lambda item: (item[0].recorded_on, item[0].corpus_commit))


def _statute_proof(
    found: tuple[StatuteVersion, Provision], day: date, *, full: bool
) -> QuotationProof:
    version, provision = found
    return QuotationProof(
        rule=QUOTATION_RULE,
        kind="statute",
        source_document_id=version.act_id,
        locator=f"§ {provision.section}",
        source_version=f"lovverk@{version.corpus_commit}:{version.path}",
        source_text_sha256=sha256_text(provision.text),
        valid_on=day,
        match="full" if full else "partial",
    )


def _official(quoted: str, named: Reference, context: QuoteContext) -> QuotationProof | None:
    cited = set(named.citations)
    if named.own_proposition:
        if context.own_proposition is None:
            return None
        cited.add(context.own_proposition)
    if len(cited) != 1 or named.sections:
        return None
    documents = [d for d in context.sources.documents if d.citation in cited]
    if len(documents) != 1 or quoted not in (whole := normal(documents[0].text.splitlines())):
        return None
    return _document_proof(documents[0], full=quoted == whole)


def _document_proof(document: OfficialDocument, *, full: bool) -> QuotationProof:
    return QuotationProof(
        rule=QUOTATION_RULE,
        kind="official_document",
        source_document_id=document.document_id,
        locator="document",
        source_version=(
            f"lovverk@{document.corpus_commit}:{document.path}#version_id={document.version_id}"
        ),
        source_text_sha256=sha256_text(document.text),
        valid_on=None,
        match="full" if full else "partial",
    )
