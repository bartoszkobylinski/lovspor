"""The coverage report must not count an elided oracle as proof (#1200)."""

from scripts.legal_time_coverage import _verification


def test_elisions_remain_in_denominator_but_not_proven_counts() -> None:
    counts = {"exact_raw": 2, "exact_normalized": 1, "editorial_omission": 4, "unresolved": 3}
    before = {"exact_raw": 3, "editorial_omission": 2, "text_differs": 1}
    report = {
        "verification": [
            {
                "counts": counts,
                "counts_before_blanket": before,
                "sections": [],
                "notes_without_replay_event": [],
                "replay_events_without_note": [],
            }
        ]
    }

    result = _verification(report)

    assert result["counts"] == counts
    assert result["sections_proven"] == "3 of 10"
    assert result["sections_proven_before_blanket"] == "3 of 6"
