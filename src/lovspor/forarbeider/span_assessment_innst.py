"""FC5 for an Innst. L: the committee's own text, read from the Storting's XML (#1373).

A Prop. L has one author, the ministry, so FC5 reads "X mener ..." there as
another party's view (:mod:`lovspor.forarbeider.span_assessment`). An Innst.
L is the recommendation of a Storting committee (or the presidentskap), and
its remarks record which members hold which view: "Komiteens flertall,
medlemmene fra A og B, mener ..." is the committee's own text, not a report
of someone else's (owner-approved D10 draft for ``innst-l``, Q1, Q2, C3). This
path is chosen by the extraction's extractor (``stortinget-innst/1``), never
by reading the text, and it leaves the Prop. L path and its bytes untouched.

Who issued the document (:func:`committee_authorship`, rule
:data:`AUTHORSHIP_RULE_COMMITTEE`): the front matter's ``Doktit`` reads
"Innstilling til Stortinget fra <x>komiteen" or "... fra Stortingets
presidentskap", the front part is titled by it, and the ``Ingress`` (the
document's title) opens "Innstilling fra" the very same body. Anything else
gives ``None``, and then no span is the committee's.

Rights per span, by fixed rules in this order (:data:`COMMITTEE_SPAN_RULES`):

1. a part whose markup or boundary is unproved, or a document whose committee
   is not proved: ``unknown``;
2. a third-party marker (©, copyright, a photo credit): ``third_party_work``;
3. law text of a draft decision (inside ``VedtakTilLov``): ``statute_text``;
4. a ``Sitat``: introduced by a colon-ended paragraph naming a hearing
   submission, ``third_party_work``; found word for word in the statute or the
   published forarbeid the paragraph before it names, by
   :data:`~lovspor.forarbeider.quotation_models.QUOTATION_RULE`
   (:mod:`lovspor.forarbeider.quotation_verify`, #1391), ``statute_text`` or
   ``official_text`` / ``verified_quotation`` with its proof; any other,
   ``unknown`` (its origin is not proved);
5. a paragraph opening a quotation just after a colon-ended paragraph: that
   paragraph naming a hearing submission, ``third_party_work``; naming a
   committee proposal or decision ("fremmer følgende forslag:"), rule 7;
   naming a writer ("skriver:", "uttalte:") or anything else, ``unknown``.
   An opened quotation that is not closed carries its class to the paragraphs
   after it until the closing mark;
6. a quotation of 40 characters or more inside a paragraph: with a hearing
   term, ``third_party_work``; with a verb introducing a source's words
   ("skriver", "uttaler", ...), ``unknown``. In a paragraph that ends in a
   colon, a verb after its last such quotation introduces the quotation that
   follows, not that one: the committee's own words introducing a quotation
   ("Flertallet har merket seg at når det gjelder begrepet «...», skriver
   regjeringen i proposisjonen:") stay its text (#1391);
7. everything else, the front matter, headings, every remark whatever its
   speaker words, the summary of the proposition, minority proposals, their
   ``Fra`` and the tilråding: ``official_text`` / ``committee_authorship``.

Speaker words are never resolved or rewritten, and no rule depends on which
party speaks: they stay in the span text exactly as the source writes them.
A gap is always ``unknown``. Privacy is screened as for Prop. L.

Rule 4's verification reads only the sources it is given
(:class:`~lovspor.forarbeider.quotation_models.QuotationSources`, staged as
``quotations.json``, and the Lovtidend announcements a statute quotation's
announced wording is checked against when its wording in force is not proved,
:class:`~lovspor.forarbeider.quotation_announcement_models.AnnouncementSources`,
staged as ``announcements.json``); without them every quotation not of a hearing is
``unknown``, as under ``stortinget-committee-spans/1``. A verified quotation
is new evidence: a policy or D10 that does not name ``verified_quotation``
leaves it omitted.

:func:`assess_innstilling_v2` binds that reading to the FC6 version the stored
API body builds (:class:`~lovspor.forarbeider.version_manifest.StortingetEvidence`),
as a ``span-assessment/2`` record carrying the proved committee.

Nothing is fetched, written, cleared or published here.
"""

import re
from collections.abc import Iterator
from typing import NamedTuple

from lovspor.forarbeider.document_classify import EntryLabel, classify_document
from lovspor.forarbeider.document_models import (
    DocumentExtraction,
    Gap,
    GapCode,
    Part,
    Span,
    text_digest,
)
from lovspor.forarbeider.errors import ForarbeiderRefusedError, RefusalReason
from lovspor.forarbeider.quotation_announcement_models import AnnouncementSources
from lovspor.forarbeider.quotation_models import QuotationSources
from lovspor.forarbeider.quotation_verify import QuoteContext, quote_context, verify_quotation
from lovspor.forarbeider.span_assessment_models import (
    AUTHORSHIP_RULE_COMMITTEE,
    AnyQuotationProof,
    DocumentAuthorship,
    EntryAssessment,
    Evidence,
    RightsClass,
    SpanAssessmentV2,
)
from lovspor.forarbeider.span_privacy import screen, screen_gap
from lovspor.forarbeider.stortinget_extract import INNST_EXTRACTOR_VERSION
from lovspor.forarbeider.version_manifest import (
    StortingetEvidence,
    build_version_manifest,
    innstilling_extraction,
)

#: The span rules of this module; a change to them is the D10 re-assessment trigger R5.
COMMITTEE_SPAN_RULES = "stortinget-committee-spans/2"

#: A committee name as the source writes it, also with joined parts:
#: «justiskomiteen», «energi- og miljøkomiteen», «kirke-, utdannings- og
#: forskningskomiteen» (#1390).
_BODY = r"(?P<body>(?:[a-zæøå]+-,? )*(?:og )?[a-zæøå]+komiteen|Stortingets presidentskap)"
_DOKTIT = re.compile(rf"Innstilling til Stortinget fra {_BODY}")
_INGRESS = re.compile(rf"Innstilling fra {_BODY} om \S")
_UNPROVED = frozenset(
    {
        GapCode.MALFORMED_MARKUP,
        GapCode.BOUNDARY_UNCONFIRMED,
        GapCode.COVERAGE_MISMATCH,
        GapCode.HIDDEN_CONTENT,
    }
)
_MARKER = re.compile(
    r"©|\bcopyright\b|gjengitt med tillatelse|\bfoto:|\billustrasjon:", re.IGNORECASE
)
#: A hearing submission or a statement at the committee's hearing; not the ministry's
#: consultation paper (``høringsnotat``), which is government text.
_HEARING = re.compile(
    r"høringsinstans|høringsuttalels|høringsinnspill|høringssvar|høringsbrev|innspillsnotat"
    r"|(?<!komiteens )(?<!åpen )(?<!åpne )\bhøring(?:en|ene|er)?\b",
    re.IGNORECASE,
)
#: Verbs that introduce someone's own words.
_WRITER = re.compile(
    r"\b(?:skriver|skrev|skrevet|uttaler|uttalte|uttalt|sier|sa|heter det|het det|anfører"
    r"|anførte|påpeker|påpekte)\b",
    re.IGNORECASE,
)
#: The committee's (or a fraction's) own proposal or decision, introduced by a colon.
_PROPOSAL = re.compile(r"\b(?:forslag|vedtak|foreslår)\s*:$", re.IGNORECASE)
_LONG_QUOTE = re.compile('«[^»]{40,}»|\u201c[^\u201d]{40,}\u201d|"[^"]{40,}"')
_OPENING = ("«", "\u201c", '"')
_CLOSING = ("»", "\u201d")

_Verdict = tuple[RightsClass, Evidence, tuple[str, ...], tuple[str, ...]]


class InnstillingAssessment(NamedTuple):
    """The FC5 reading of one Innst. L: its rules, its proved committee, every entry."""

    rules: str
    authorship: DocumentAuthorship | None
    entries: tuple[EntryAssessment, ...]


def committee_authorship(extraction: DocumentExtraction) -> DocumentAuthorship | None:
    """The committee both ``Doktit`` and ``Ingress`` name; ``None`` when they do not agree."""
    if extraction.extractor_version != INNST_EXTRACTOR_VERSION or not extraction.parts:
        return None
    front = extraction.parts[0]
    stated = [e.text for e in front.entries if isinstance(e, Span) and e.locator == "Doktit[1]"]
    if len(stated) != 1 or front.title != stated[0]:
        return None
    doktit, ingress = _DOKTIT.fullmatch(stated[0]), _INGRESS.match(extraction.title)
    if doktit is None or ingress is None or doktit["body"] != ingress["body"]:
        return None
    return DocumentAuthorship(
        family="innst-l",
        source_provider="data.stortinget.no",
        committee=doktit["body"],
        proved_by=("doktit", "ingress"),
        rule=AUTHORSHIP_RULE_COMMITTEE,
    )


def assess_innstilling(
    extraction: DocumentExtraction,
    sources: QuotationSources | None = None,
    announcements: AnnouncementSources | None = None,
) -> InnstillingAssessment:
    """Every entry of an Innst. L extraction, assessed by :data:`COMMITTEE_SPAN_RULES`.

    Raises:
        ForarbeiderRefusedError: ``unsupported_document_type`` for an extraction
            not read from the Storting's XML; ``conflicting_identity`` for
            quotation sources or announcements gathered for another document.
    """
    if extraction.extractor_version != INNST_EXTRACTOR_VERSION:
        raise ForarbeiderRefusedError(
            RefusalReason.UNSUPPORTED_DOCUMENT_TYPE, extraction.extractor_version
        )
    _require_own(extraction, sources, announcements)
    authorship = committee_authorship(extraction)
    labels = {label.entry_id: label for label in classify_document(extraction).entries}
    context = quote_context(extraction, sources, announcements) if sources is not None else None
    entries = [*_parts(extraction, labels, _Judged(authorship is not None, context))]
    entries += [_gap(gap, None, labels[gap.id]) for gap in extraction.gaps]
    return InnstillingAssessment(COMMITTEE_SPAN_RULES, authorship, tuple(entries))


def _require_own(
    extraction: DocumentExtraction,
    sources: QuotationSources | None,
    announcements: AnnouncementSources | None,
) -> None:
    for given in (sources, announcements):
        if given is not None and given.document_id != extraction.document_id:
            raise ForarbeiderRefusedError(RefusalReason.CONFLICTING_IDENTITY, given.document_id)


def assess_innstilling_v2(evidence: StortingetEvidence) -> SpanAssessmentV2:
    """The schema 2 assessment of the stored Innst. L, bound to the version it builds.

    Raises:
        ForarbeiderRefusedError: the refusals of the extractor and of FC6.
    """
    manifest = build_version_manifest(evidence)
    extraction = innstilling_extraction(evidence)
    reading = assess_innstilling(extraction, evidence.quotations, evidence.announcements)
    return SpanAssessmentV2(
        document_id=extraction.document_id,
        version_id=manifest.version_id,
        extraction_sha256=manifest.provenance.extraction_sha256,
        classification_sha256=manifest.provenance.classification_sha256,
        source_sha256s=tuple(dict.fromkeys(part.source_sha256 for part in extraction.parts)),
        source_state=manifest.source.state.value,
        entries=reading.entries,
        authorship=reading.authorship,
    )


class _Judged(NamedTuple):
    """What every part is read with: whether the committee is proved, the quotation sources."""

    authored: bool
    context: QuoteContext | None


def _parts(
    extraction: DocumentExtraction, labels: dict[str, EntryLabel], judged: _Judged
) -> Iterator[EntryAssessment]:
    for number, part in enumerate(extraction.parts):
        reading = _Reading(part, judged, front=number == 0)
        for entry in part.entries:
            if isinstance(entry, Gap):
                reading.passed(entry)
                yield _gap(entry, part, labels[entry.id])
            else:
                yield _span(entry, reading, labels[entry.id])


def _span(span: Span, reading: "_Reading", label: EntryLabel) -> EntryAssessment:
    rights, evidence, reasons, sources = reading.verdict(span)
    privacy, privacy_reasons = screen(
        span.text, quoted=span.quote_group is not None, unproved=reading.unproved
    )
    return EntryAssessment(
        entry_id=span.id,
        entry="span",
        part_id=reading.part.id,
        source_sha256=reading.part.source_sha256,
        text_sha256=span.text_sha256,
        rights=rights,
        evidence=evidence,
        rights_reasons=reasons,
        evidence_entries=sources,
        privacy=privacy,
        privacy_reasons=privacy_reasons,
        candidate_rights=label.rights,
        candidate_privacy=label.privacy,
        quotation=reading.quotations.get(span.id),
    )


def _gap(gap: Gap, part: Part | None, label: EntryLabel) -> EntryAssessment:
    privacy, reasons = screen_gap(gap.text, gap.code.value)
    return EntryAssessment(
        entry_id=gap.id,
        entry="gap",
        part_id=part.id if part else None,
        source_sha256=part.source_sha256 if part else None,
        text_sha256=None if gap.text is None else text_digest(gap.text),
        rights=RightsClass.UNKNOWN,
        evidence=Evidence.INSUFFICIENT,
        rights_reasons=(f"extraction_gap:{gap.code.value}",),
        evidence_entries=(),
        privacy=privacy,
        privacy_reasons=reasons,
        candidate_rights=label.rights,
        candidate_privacy=label.privacy,
    )


class _Reading:
    """One part read in source order: what precedes each quotation, and an open quotation."""

    def __init__(self, part: Part, judged: _Judged, *, front: bool) -> None:
        self.part = part
        self.unproved = any(
            isinstance(e, Gap) and e.scope == "part" and e.code in _UNPROVED for e in part.entries
        )
        self._authored = judged.authored
        self._context = judged.context
        self._front = front
        self._previous: Span | Gap | None = None
        self._intros: dict[int, Span | None] = {}
        self._proofs: dict[int, AnyQuotationProof | None] = {}
        self._before: dict[int, Span | None] = {}
        self.quotations: dict[str, AnyQuotationProof] = {}
        self._open: _Verdict | None = None

    def passed(self, gap: Gap) -> None:
        self._previous = gap

    def verdict(self, span: Span) -> _Verdict:
        found = self._decided(span)
        self._previous = span
        return found

    def _decided(self, span: Span) -> _Verdict:
        settled = self._settled(span)
        if settled is not None:
            return settled
        if span.quote_group is not None:
            return self._sitat(span)
        carried = self._carried(span)
        if carried is not None:
            return carried
        return _inline_quotation(span.text) or _committee(span, front=self._front)

    def _settled(self, span: Span) -> _Verdict | None:
        """Rules 1 to 3; a heading also closes any open quotation."""
        if span.kind == "heading":
            self._open = None
        if self.unproved:
            return RightsClass.UNKNOWN, Evidence.INSUFFICIENT, ("part_unproved",), ()
        if not self._authored:
            return RightsClass.UNKNOWN, Evidence.INSUFFICIENT, ("committee_unproved",), ()
        if _MARKER.search(span.text):
            reasons = ("third_party_marker",)
            return RightsClass.THIRD_PARTY_WORK, Evidence.TEXTUAL_MARKER, reasons, ()
        if any(step.startswith("VedtakTilLov[") for step in span.locator.split("/")):
            return RightsClass.STATUTE_TEXT, Evidence.STRUCTURE, ("draft_decision_law_text",), ()
        return None

    def _sitat(self, span: Span) -> _Verdict:
        """Rule 4: a ``Sitat`` is a hearing submission's or of unproved origin."""
        group = span.quote_group
        if group is not None and group not in self._intros:
            self._intros[group] = self._intro()
        intro = self._intros.get(group) if group is not None else None
        if intro is not None and _HEARING.search(intro.text):
            return _hearing(("quotation", "hearing_submission"), intro)
        verified = self._verified(span)
        if verified is not None:
            return verified
        sources = (intro.id,) if intro is not None else ()
        return RightsClass.UNKNOWN, Evidence.INSUFFICIENT, ("quotation_origin_unproved",), sources

    def _verified(self, span: Span) -> _Verdict | None:
        """Rule 4's verified quotation: the whole quote group, checked once, at its first span."""
        group = span.quote_group
        if self._context is None or group is None:
            return None
        if group not in self._proofs:
            self._proofs[group] = self._group_proof(group)
        proof, before = self._proofs[group], self._before.get(group)
        if proof is None or before is None:
            return None
        self.quotations[span.id] = proof
        return _quoted(proof, before)

    def _group_proof(self, group: int) -> AnyQuotationProof | None:
        """The proof for the group starting here, read whole; ``None`` when it is not one block."""
        entries = self.part.entries
        at = [i for i, e in enumerate(entries) if isinstance(e, Span) and e.quote_group == group]
        block = entries[at[0] : at[-1] + 1]
        before = self._plain_previous()
        self._before[group] = before
        if before is None or self._context is None or len(block) != len(at):
            return None
        quote = [entry.text for entry in block if isinstance(entry, Span)]
        return verify_quotation(quote, before.text, self._context)

    def _plain_previous(self) -> Span | None:
        """The plain paragraph just before, whatever it ends with."""
        previous = self._previous
        if not isinstance(previous, Span) or previous.kind != "paragraph":
            return None
        if previous.quote_group is not None or previous.list_group is not None:
            return None
        return previous

    def _carried(self, span: Span) -> _Verdict | None:
        """Rule 5: an open quotation's class, or that of one opening after a colon."""
        if self._open is not None:
            carried = self._open
            if any(mark in span.text for mark in _CLOSING) or '"' in span.text:
                self._open = None
            return carried
        found = _introduced(span, self._intro())
        if found is not None and _left_open(span.text):
            self._open = found
        return found

    def _intro(self) -> Span | None:
        """The plain paragraph just before, when it ends in a colon."""
        previous = self._previous
        if not isinstance(previous, Span) or previous.kind != "paragraph":
            return None
        if previous.quote_group is not None or previous.list_group is not None:
            return None
        return previous if previous.text.rstrip().endswith(":") else None


def _introduced(span: Span, intro: Span | None) -> _Verdict | None:
    """A paragraph opening a quotation after ``intro``: a hearing's, unproved, or ``None``."""
    if intro is None or span.kind != "paragraph" or not span.text.startswith(_OPENING):
        return None
    if _HEARING.search(intro.text):
        return _hearing(("introduced_quotation", "hearing_submission"), intro)
    if _PROPOSAL.search(intro.text.rstrip()):
        return None
    reasons = ("introduced_quotation", "quotation_origin_unproved")
    return RightsClass.UNKNOWN, Evidence.INSUFFICIENT, reasons, (intro.id,)


def _left_open(text: str) -> bool:
    """Whether ``text`` opens a quotation it does not close.

    A straight ``"`` both opens and closes, so an odd count leaves one open.
    """
    curly = sum(text.count(m) for m in _OPENING[:2]) > sum(text.count(m) for m in _CLOSING)
    return curly or text.count('"') % 2 == 1


def _quoted(proof: AnyQuotationProof, before: Span) -> _Verdict:
    if proof.kind == "statute_announcement":
        rights, reason = RightsClass.STATUTE_TEXT, "verified_statute_announcement"
    elif proof.kind == "statute":
        rights, reason = RightsClass.STATUTE_TEXT, "verified_statute"
    else:
        rights, reason = RightsClass.OFFICIAL_TEXT, "verified_official_document"
    return rights, Evidence.VERIFIED_QUOTATION, ("quotation", reason), (before.id,)


def _hearing(reasons: tuple[str, ...], intro: Span) -> _Verdict:
    return RightsClass.THIRD_PARTY_WORK, Evidence.STATED_ATTRIBUTION, reasons, (intro.id,)


def _inline_quotation(text: str) -> _Verdict | None:
    """Rule 6: a long quotation inside a paragraph, of a hearing or of a named writer."""
    if not _LONG_QUOTE.search(text):
        return None
    if _HEARING.search(text):
        reasons = ("quoted_hearing_submission",)
        return RightsClass.THIRD_PARTY_WORK, Evidence.TEXTUAL_MARKER, reasons, ()
    if _WRITER.search(_up_to_last_quotation(text)):
        reasons = ("quotation_origin_unproved",)
        return RightsClass.UNKNOWN, Evidence.INSUFFICIENT, reasons, ()
    return None


def _up_to_last_quotation(text: str) -> str:
    """``text``, but in a colon-ended paragraph only up to the end of its last long quotation.

    A verb after that quotation introduces the quotation that follows the paragraph.
    """
    if not text.rstrip().endswith(":"):
        return text
    *_, last = _LONG_QUOTE.finditer(text)
    return text[: last.end()]


def _committee(span: Span, *, front: bool) -> _Verdict:
    """Rule 7: the committee's own text, with where in the document it stands."""
    return (
        RightsClass.OFFICIAL_TEXT,
        Evidence.COMMITTEE_AUTHORSHIP,
        ("committee_text", _place(span, front=front)),
        (),
    )


def _place(span: Span, *, front: bool) -> str:
    first = span.locator.split("/")[0]
    if front:
        return "front_matter"
    if span.locator.endswith("/@Fra"):
        return "proposers"
    if first.startswith("Fraksjon["):
        return "minority_proposal"
    if first.startswith(("KomTilrading[", "Sign[")):
        return "tilraading"
    if span.kind == "heading":
        return "heading"
    return "marked_speaker" if span.speaker is not None else "chapter_text"
