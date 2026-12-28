"""Small invented acts whose headers carry the start words of real headers.

The words are the source's own (``<dd class="dateInForce">``, "I kraft fra"); the
acts around them are made up. No Lovdata text is copied here.
"""

from collections.abc import Mapping
from pathlib import Path

from lovspor.storage.manifest import read_manifest, write_manifest

ABOUT = {
    "subject": "act_as_a_whole",
    "does_not_determine": [
        "provision_commencement",
        "provision_legal_validity",
        "provision_in_corpus",
        "citation_validity",
        "applicability",
    ],
}
"""``act_commencement.about``, written out: a published list, so no test takes it from the code."""


def act_xml(title: str, starts: str | None, text: str = "Loven gjelder.") -> bytes:
    """One act with one section; ``starts=None`` gives a header without the field."""
    field = (
        ""
        if starts is None
        else f'<dt class="dateInForce">I kraft fra</dt><dd class="dateInForce">{starts}</dd>'
    )
    return (
        f'<!DOCTYPE html><html lang="nb"><head><title>{title}</title></head>'
        '<body><header class="documentHeader" id="hode"><dl class="data-document-key-info">'
        f"{field}"
        f'<dt class="title">Tittel</dt><dd class="title">{title}</dd>'
        '<dt class="refid">RefID</dt><dd class="refid">lov/2025-06-20-81</dd>'
        f'</dl></header><main id="dokument"><h1>{title}</h1>'
        '<article class="legalArticle"><h3 class="legalArticleHeader">'
        '<span class="legalArticleValue">§ 1</span>. '
        '<span class="legalArticleTitle">Formål</span></h3>'
        f'<article class="legalP">{text}</article></article>'
        "</main></body></html>"
    ).encode()


def tell(root: Path, words: Mapping[str, str | None]) -> None:
    """Put the source's words into the manifest at ``root``, by slug, as a sync does."""
    path = root / "manifest.json"
    manifest = read_manifest(path)
    records = {
        doc_id: record.model_copy(update={"commencement_source": words.get(record.slug or "")})
        for doc_id, record in manifest.documents.items()
    }
    write_manifest(manifest.model_copy(update={"documents": records}), path)
