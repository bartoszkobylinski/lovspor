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
  corpus. No vedlegg text is ever rendered.

A part's source page is the API URL (:data:`API_URL`), which is the one
Storting URL a ``Source:`` line or an omission marker may link to.
"""

import re
from collections.abc import Mapping

from pydantic import TypeAdapter, ValidationError

from lovspor.forarbeider.attachment_references import AttachmentReference
from lovspor.forarbeider.corpus_render import _inline, _line, _unsafe
from lovspor.forarbeider.document_models import DocumentExtraction
from lovspor.forarbeider.innst_link_models import AdoptionState
from lovspor.status_labels import INNST_NOT_FOLLOWED, INNST_NOTICE, quoted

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
