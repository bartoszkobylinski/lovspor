"""Boundary checks for the reviewed historical identity contract."""

from datetime import date
from typing import Any

import pytest

from lovspor.legaltime import historical_identity as hi
from tests.unit.test_legaltime_1134_pre2001_identity import SPAN, _record, _reviewed_raw


@pytest.mark.parametrize(
    ("through", "expected"),
    [("2000-12-30", hi.GAP), ("2000-12-31", None)],
)
def test_continuity_must_reach_the_day_before_pinned_year(
    through: str, expected: str | None
) -> None:
    raw = _reviewed_raw()
    raw["continuity"]["through"] = through
    raw["continuity"]["amenders"] = [
        amender for amender in raw["continuity"]["amenders"] if amender["law"][4:14] <= through
    ]
    assert hi.refusal(_record(raw), SPAN.horizon, SPAN) == expected


@pytest.mark.parametrize(
    "path",
    [
        ("source", "image", "retrieved_at"),
        ("source", "image_rechecks", 0, "retrieved_at"),
        ("source", "alto", "retrieved_at"),
        ("source", "masthead", "held_copy_mtime"),
        ("rights", "item", "retrieved_at"),
        ("rights", "first_retrieved_at"),
        ("corroboration", 0, "pinned", "retrieved_at"),
    ],
)
def test_review_must_not_predate_any_pinned_retrieval(path: tuple[str | int, ...]) -> None:
    raw = _reviewed_raw()
    target: Any = raw
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = "2026-12-06T00:00:00Z"
    with pytest.raises(hi.IdentityEvidenceError, match="review predates"):
        _record(raw)


def test_decision_at_each_coverage_endpoint_is_allowed() -> None:
    record = _record(_reviewed_raw())
    assert hi.refusal(record, date(1981, 5, 22), SPAN) is None
    assert hi.refusal(record, SPAN.horizon, SPAN) is None
