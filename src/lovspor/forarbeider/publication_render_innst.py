"""What an Innst. L file adds to the simple path's bytes (#1373, D10 Innst. L draft).

:mod:`lovspor.forarbeider.publication_render` calls these only for an
extraction of type ``innst-l``, so a Prop.'s bytes never move:

- **front matter** (Q1, decided O1): ``basis`` stays "åndsverkloven § 14" and
  ``source_license`` stays null, because the text itself carries no licence.
  The API's terms are a separate fixed field, ``source_terms``
  (:data:`SOURCE_TERMS`), so a reader never takes them for the basis;
- **opening** (C4, C5, C2): the notice first, then the label «Innstillingen ble
  ikke fulgt av Stortinget» only for adoption state ``ikke fulgt``, then the
  attribution "Kilde: Stortinget (data.stortinget.no)" with the document's API
  URL and, when the case's typed reference gives it, the Innst.'s page on
  www.stortinget.no (``stortinget_page_url``). The label strings live in
  :mod:`lovspor.status_labels`;
- **vedlegg** (Q6): each is listed by number with a link to the official PDF
  or to the API body, and the plain statement that its content is not in the
  corpus. No vedlegg text is ever rendered;
- **origin labels** (Q2 rule 2, owner decisions 2026-12-22, #1391 variant D):
  a quotation proved by ``verified-quotation/2`` is followed by its label
  (:data:`lovspor.status_labels.QUOTATION_ORIGIN`), one italic line after the
  quotation's last span, outside the quotation (:func:`origin_labels`). A
  quotation proved by rule 1 carries none.

A part's source page is the API URL (:data:`API_URL`), which is the one
Storting URL a ``Source:`` line or an omission marker may link to.
"""

import re
from collections.abc import Mapping

from pydantic import TypeAdapter, ValidationError

from lovspor.forarbeider.attachment_references import AttachmentReference
from lovspor.forarbeider.corpus_render import _inline, _line, _unsafe
from lovspor.forarbeider.document_models import DocumentExtraction, Span
from lovspor.forarbeider.innst_link_models import AdoptionState
from lovspor.forarbeider.quotation_announcement_models import ORIGIN_RULE
from lovspor.status_labels import (
    INNST_NOT_FOLLOWED,
    INNST_NOTICE,
    origin_label,
    origin_line,
    quoted,
)

INNST = "innst-l"
#: The API's terms (O1): named as the source's licence, never as the basis of the text.
SOURCE_TERMS = {
    "terms": "Norsk lisens for offentlige data (NLOD), data.stortinget.no bruksvilkår",
    "attribution": "Kilde: Stortinget",
}
ATTRIBUTION = "Kilde: Stortinget (data.stortinget.no)"
NOT_IN_CORPUS = "innholdet er ikke i korpuset"
API_URL = re.compile(
    r"https://data\.stortinget\.no/eksport/publikasjon\?publikasjonid=inns-\d{6}-\d{3,4}l"
)
_PAGE_URL = re.compile(
    r"https://www\.stortinget\.no/no/Saker-og-publikasjoner/Publikasjoner/Innstillinger"
    r"/Stortinget/\d{4}-\d{4}/inns-\d{6}-\d{3,4}l/?"
)
_PDF_URL = re.compile(r"https://www\.stortinget\.no/[A-Za-z0-9._~%/-]+\.pdf")
_ADOPTION: TypeAdapter[AdoptionState] = TypeAdapter(AdoptionState)
_REFERENCES = TypeAdapter(tuple[AttachmentReference, ...])


def is_innstilling(extraction: DocumentExtraction) -> bool:
    return extraction.document_type == INNST


def innst_fields(extraction: DocumentExtraction) -> dict[str, object]:
    """The fixed fields an Innst. L adds; none for any other document."""
    return {"source_terms": SOURCE_TERMS} if is_innstilling(extraction) else {}


def api_url(url: str) -> str | None:
    """``url`` as an autolink when it is an Innst. L's API URL; ``None`` otherwise."""
    return f"<{url}>" if API_URL.fullmatch(url) else None


def innst_opening(extraction: DocumentExtraction, provenance: Mapping[str, object]) -> list[str]:
    """The notice, the C5 label for ``ikke fulgt`` only, and the attribution.

    Raises:
        ForarbeiderRefusedError: ``render_unsafe`` for an adoption it cannot read, a
            source URL that is not the API's, or a page URL not on www.stortinget.no.
    """
    if not is_innstilling(extraction):
        return []
    lines = ["", quoted(INNST_NOTICE)]
    if _state(provenance.get("adoption")) == "ikke fulgt":
        lines += ["", quoted(INNST_NOT_FOLLOWED)]
    source = api_url(extraction.source_url)
    if source is None:
        raise _unsafe("source_url")
    page = _page(provenance.get("stortinget_page_url"))
    return [*lines, "", quoted(f"{ATTRIBUTION}, {source}{page}")]


def _page(given: object) -> str:
    """``, <page>`` for a Storting Innstillinger page; nothing when none is given."""
    if given is None:
        return ""
    if not isinstance(given, str) or _PAGE_URL.fullmatch(given) is None:
        raise _unsafe("stortinget_page_url")
    return f", <{given}>"


def _state(adoption: object) -> AdoptionState:
    if not isinstance(adoption, Mapping):
        raise _unsafe("adoption")
    try:
        return _ADOPTION.validate_python(adoption.get("state"))
    except ValidationError as error:
        raise _unsafe("adoption") from error


def innst_vedlegg(given: object) -> bytes:
    """The vedlegg list: number, link and the statement that the content is not here.

    Raises:
        ForarbeiderRefusedError: ``render_unsafe`` for a list it cannot read or a URL
            that is neither the official PDF on www.stortinget.no nor an API URL.
    """
    try:
        references = _REFERENCES.validate_python(given)
    except ValidationError as error:
        raise _unsafe("attachments") from error
    if not references:
        return b""
    lines = ["", "## Vedlegg", "", *(_vedlegg(item) for item in references)]
    return ("\n".join(lines) + "\n").encode()


def _vedlegg(item: AttachmentReference) -> str:
    if _PDF_URL.fullmatch(item.url) is None and API_URL.fullmatch(item.url) is None:
        raise _unsafe("attachment_url")
    title = f"Vedlegg {item.number}" if item.title is None else item.title
    link = f"[{_inline(_line(title, 'attachment_title'))}](<{item.url}>)"
    return f"{item.number}. {link}: {NOT_IN_CORPUS}."


def origin_labels(extraction: DocumentExtraction, given: object) -> dict[tuple[str, str], str]:
    """The origin label line each ``verified-quotation/2`` quotation ends with, keyed by its
    part and its last span, from the front matter's ``quotations`` proofs.

    Raises:
        ForarbeiderRefusedError: ``render_unsafe`` for a proof list it cannot read.
    """
    announced = _announced_spans(given)
    ends: dict[tuple[str, str], str] = {}
    for part in extraction.parts:
        last: dict[int | None, tuple[str, str]] = {}
        for entry in part.entries:
            ref_id = announced.get((part.id, entry.id))
            if isinstance(entry, Span) and ref_id is not None:
                last[entry.quote_group] = (entry.id, ref_id)
        ends.update({(part.id, span): _origin(ref_id) for span, ref_id in last.values()})
    return ends


def _announced_spans(given: object) -> dict[tuple[str, str], str]:
    """``(part, location) -> announcement`` of every origin-only proof in ``given``."""
    if not isinstance(given, list | tuple):
        raise _unsafe("quotations")
    found: dict[tuple[str, str], str] = {}
    for item in given:
        if not isinstance(item, Mapping):
            raise _unsafe("quotations")
        if item.get("rule") != ORIGIN_RULE:
            continue
        part, location, ref_id = (item.get(k) for k in ("part", "location", "announcement"))
        if not (isinstance(part, str) and isinstance(location, str) and isinstance(ref_id, str)):
            raise _unsafe("quotations")
        found[(part, location)] = ref_id
    return found


def _origin(ref_id: str) -> str:
    try:
        return origin_line(origin_label(ref_id))
    except ValueError as error:
        raise _unsafe("quotations") from error
