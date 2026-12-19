"""Published forarbeider files for the MCP tests, made by the real publication path (#1311).

Every file is the bytes ``lovspor ops forarbeider-publish`` would write:
:func:`lovspor.forarbeider.simple_publish.render` over a document the simple
path's gate passed. A variant changes the extraction before rendering, never
the rendered text, so the front matter is always the renderer's own.
"""

import json
from functools import cache
from pathlib import Path
from typing import Any

from lovspor.forarbeider.publication_render import render_published
from lovspor.forarbeider.simple_publish import Publishable, check_publishable, render
from lovspor.forarbeider.version_release_models import PolicyReference
from tests.unit import test_forarbeider_innst_l_publish as innst
from tests.unit.test_forarbeider_simple_publish import (
    RECORD,
    binding,
    clean_evidence,
    fake,
    staged,
)

DOCUMENTS = Path("forarbeider") / "documents"
FIRST = "regjeringen-9000001"
POLICY = ("policy_id", "policy_version", "policy_sha256")
PROVENANCE = (
    "d10_assessment_text_sha256",
    "d10_record_sha256",
    "decision_sha256",
    "engine_version",
    "manifest_sha256",
    "publication_path",
    "source_sha256s",
    "completeness",
)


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


def published_with(provenance: dict[str, object], document_id: str = FIRST) -> bytes:
    """``render_published``'s bytes with the simple path's provenance changed by ``provenance``:
    a key mapped to ``None`` is dropped, any other is set (another schema of the same contract)."""
    checked = _checked()
    text = render(checked).decode()
    front = dict(line.split(": ", 1) for line in text.split("---\n")[1].strip().split("\n"))
    policy = PolicyReference.model_validate_json(
        "{" + ",".join(f'"{key}": {front[key]}' for key in POLICY) + "}"
    )
    current = {key: json.loads(front[key]) for key in PROVENANCE}
    merged = {key: value for key, value in {**current, **provenance}.items() if value is not None}
    extraction = checked.extraction.model_copy(update={"document_id": document_id})
    return render_published(extraction, checked.manifest.version_id, policy, merged)


INNST_ID = "stortinget-inns-202425-142l"


def published_innst(rejected: bool = False) -> bytes:
    """Innst. 142 L (2024-2025) as the simple path publishes it from the served XML, linked
    to its case (adopted), or to the constructed rejected case (``ikke fulgt``)."""
    return innst.published(innst.rejected() if rejected else innst.LINKING).encode()
