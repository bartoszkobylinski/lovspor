"""Small invented acts whose headers carry the start words of real headers.

The words are the source's own (``<dd class="dateInForce">``, "I kraft fra"); the
acts around them are made up. No Lovdata text is copied here.
"""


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
