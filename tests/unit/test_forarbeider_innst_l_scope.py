"""A D10 family scope can name the Storting's API and the Innst. L family (#1373)."""

import pytest
from pydantic import ValidationError

from lovspor.forarbeider.legal_assessment_models import AssessmentScope, CoveredPair

COVERS = (CoveredPair(rights_class="official_text", evidence="structure"),)


def test_a_family_scope_names_the_storting_api_and_innst_l() -> None:
    scope = AssessmentScope(
        kind="family",
        source_provider="data.stortinget.no",
        document_types=("innst-l",),
        covers=COVERS,
    )
    assert (scope.source_provider, scope.document_types) == ("data.stortinget.no", ("innst-l",))


def test_the_provider_still_defaults_to_regjeringen() -> None:
    scope = AssessmentScope(kind="family", document_types=("prop-l",), covers=COVERS)
    assert scope.source_provider == "regjeringen.no"


@pytest.mark.parametrize("provider", ["stortinget.no", "www.regjeringen.no", ""])
def test_refuses_any_other_provider(provider: str) -> None:
    with pytest.raises(ValidationError):
        AssessmentScope(
            kind="family", source_provider=provider, document_types=("innst-l",), covers=COVERS
        )


def test_refuses_an_unknown_family() -> None:
    with pytest.raises(ValidationError):
        AssessmentScope(kind="family", document_types=("innst-s",), covers=COVERS)
