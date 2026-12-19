"""Session limits for the first Innst. L identity phase (#1373)."""

import pytest

from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.stortinget_identity import parse_publication_id


def test_first_phase_accepts_2016_2017() -> None:
    assert parse_publication_id("inns-201617-001l").session == "2016-2017"


def test_first_phase_refuses_earlier_session_even_with_suffix() -> None:
    with pytest.raises(ForarbeiderRefusedError):
        parse_publication_id("inns-201516-001l")
