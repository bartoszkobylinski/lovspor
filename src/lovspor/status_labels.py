"""The status labels a published forarbeid can carry (owner decisions 2026-12-13, 2026-12-17).

One definition for both sides: the renderer (:mod:`lovspor.forarbeider.publication_render`)
writes a label from it and the MCP server (:mod:`lovspor.mcp_forarbeider`) recognises one by it,
so a label the renderer can write is always one the server serves (#1363). The module sits
outside ``lovspor.forarbeider`` because serving never imports that package.
"""

import re

AMENDED_ACT_REPEALED = (
    "Historisk dokument: Forarbeid til endringer i en lov som senere er opphevet"
    " ({act}, opphevet {on})."
)
NEW_ACT_REPEALED = (
    "Historisk dokument: Forarbeid til en lov som senere er opphevet ({act}, opphevet {on})."
)
NOT_ADOPTED = "Forslaget ble ikke vedtatt"
#: D10 Innst. L C5 (owner decision O3, 2026-12-18, #1373): only for adoption state
#: ``ikke fulgt``, evidence that the whole recommendation was rejected.
INNST_NOT_FOLLOWED = "Innstillingen ble ikke fulgt av Stortinget"
#: D10 Innst. L C4 (owner decision O4): every Innst. L file opens with this notice. It is
#: a notice, not a status label: :func:`label_of` never returns it, so a document's
#: label (``INNST_NOT_FOLLOWED``) is found after it.
INNST_NOTICE = (
    "Dette dokumentet er en innstilling fra en stortingskomité, ikke vedtatt lov."
    " Merknader og forslag uttrykker standpunktene til komiteen eller de medlemmene"
    " som er angitt i teksten. Stortingets endelige standpunkt må fastslås på grunnlag"
    " av vedtakene."
)

#: Every front matter field a label is rendered from, or rests on, starts with this.
FIELD_PREFIX = "historical_"
_ACT = r"LOV-\d{4}-\d{2}-\d{2}-\d{1,4}"
_DAY = r"\d{2}\.\d{2}\.\d{4}"


def _pattern(template: str) -> str:
    filled = re.escape(template)
    return filled.replace(re.escape("{act}"), _ACT).replace(re.escape("{on}"), _DAY)


_LABEL = re.compile(
    "|".join(
        _pattern(item)
        for item in (AMENDED_ACT_REPEALED, NEW_ACT_REPEALED, NOT_ADOPTED, INNST_NOT_FOLLOWED)
    )
)


def quoted(label: str) -> str:
    """The Markdown line a label is published as."""
    return f"> {label}"


def is_notice(line: str) -> bool:
    """Whether ``line`` is exactly the published Innst. L notice (C4)."""
    return line == quoted(INNST_NOTICE)


def label_of(line: str) -> str | None:
    """The label ``line`` publishes, or None when the line is not exactly a label's."""
    text = line.removeprefix("> ")
    return text if text != line and _LABEL.fullmatch(text) else None
