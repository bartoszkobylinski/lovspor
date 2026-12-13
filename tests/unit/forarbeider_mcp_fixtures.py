"""Published forarbeider files for the MCP tests, made by the real publication path (#1311).

Every file is the bytes ``lovspor ops forarbeider-publish`` would write:
:func:`lovspor.forarbeider.simple_publish.render` over a document the simple
path's gate passed. A variant changes the extraction before rendering, never
the rendered text, so the front matter is always the renderer's own.
"""

from functools import cache
from pathlib import Path
from typing import Any

from lovspor.forarbeider.simple_publish import Publishable, check_publishable, render
from tests.unit.test_forarbeider_simple_publish import (
    RECORD,
    binding,
    clean_evidence,
    fake,
    staged,
)

DOCUMENTS = Path("forarbeider") / "documents"
FIRST = "regjeringen-9000001"


@cache
def _checked() -> Publishable:
    source = clean_evidence()
    return check_publishable(staged(source), RECORD, fake(binding(source)))


def published(**changes: Any) -> bytes:
    """A published document; ``changes`` replace fields of its extraction before rendering."""
    checked = _checked()
    return render(checked._replace(extraction=checked.extraction.model_copy(update=changes)))


def write(corpus: Path, document_id: str, payload: bytes) -> Path:
    target = corpus / DOCUMENTS / f"{document_id}.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(payload)
    return target


def publish(corpus: Path, document_id: str = FIRST, **changes: Any) -> Path:
    """Write one published document, under its own id, into ``corpus``."""
    return write(corpus, document_id, published(document_id=document_id, **changes))
