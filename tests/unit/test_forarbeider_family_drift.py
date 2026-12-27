"""Every forarbeider family the engine knows is named where a reader looks (#1373).

``identity.DocumentType`` is the engine's list of families. The serving side
cannot import it (ADD-ONLY G4), so it keeps its own, ``DOCUMENT_TYPES``; this
test holds the two equal and checks that each type is named in ``docs/mcp.md``,
in the ``list_forarbeider`` description and in the site's coverage facts and
status pages, so the next family cannot be added in one place and drift
silently in the others.
"""

from pathlib import Path
from typing import get_args

import pytest

from lovspor.forarbeider.identity import DocumentType
from lovspor.mcp_forarbeider import DOCUMENT_TYPES, ForarbeiderDataset
from lovspor.site.coverage import COVERAGE_FIELDS

ROOT = Path(__file__).resolve().parents[2]
FAMILIES = get_args(DocumentType)
STATUS = ROOT / "src" / "lovspor" / "site" / "templates" / "pages"


def test_the_server_knows_every_engine_family() -> None:
    assert sorted(DOCUMENT_TYPES) == sorted(FAMILIES)
    assert len(set(DOCUMENT_TYPES)) == len(DOCUMENT_TYPES)


@pytest.mark.parametrize("document_type", FAMILIES)
def test_docs_mcp_names_the_family(document_type: str) -> None:
    assert f"`{document_type}`" in (ROOT / "docs" / "mcp.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("document_type", FAMILIES)
def test_the_list_forarbeider_description_names_the_family(document_type: str) -> None:
    assert f"``{document_type}``" in (ForarbeiderDataset.list_forarbeider.__doc__ or "")


@pytest.mark.parametrize("document_type", FAMILIES)
def test_site_coverage_counts_the_family(document_type: str) -> None:
    fact_id = f"corpus.coverage.forarbeider.by_type.{document_type}"
    assert fact_id in {field.id for field in COVERAGE_FIELDS}
    for language in ("en", "nb", "pl"):
        page = (STATUS / f"status.{language}.html").read_text(encoding="utf-8")
        assert f'fact("{fact_id}", kind="corpus")' in page, language
