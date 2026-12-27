"""Which acts carry one Besl. O. decision (E18, P4): never a choice among several."""

from pathlib import Path
from typing import Any

import pytest

from lovspor.crosswalk.besl_o import attach_besl_o, besl_o_chain, besl_o_decision
from lovspor.stortinget_case_source import LawDecision


def _law(besl_o: list[dict[str, Any]], kind: str = "besl_o") -> dict[str, Any]:
    return {
        "law_decision": {"status": "unsupported", "kind": kind},
        "header": {"lovvedtak": [], "besl_o": besl_o},
    }


def test_one_besl_o_in_the_header_is_the_decision() -> None:
    law = _law([{"session_id": "2001-2002", "number": 45}])
    assert besl_o_decision(law) == LawDecision("2001-2002", 45)


@pytest.mark.parametrize(
    "besl_o",
    [[], [{"session_id": "2001-2002", "number": 17}, {"session_id": "2001-2002", "number": 29}]],
    ids=["none", "two"],
)
def test_no_or_several_besl_o_is_no_decision(besl_o: list[dict[str, Any]]) -> None:
    assert besl_o_decision(_law(besl_o)) is None


def test_a_lovvedtak_act_is_not_a_besl_o_act() -> None:
    assert besl_o_decision(_law([{"session_id": "2001-2002", "number": 45}], kind="none")) is None


def test_a_header_citing_several_besl_o_is_ambiguous_in_research() -> None:
    law = _law(
        [{"session_id": "2001-2002", "number": 17}, {"session_id": "2001-2002", "number": 29}]
    )
    attach_besl_o(Path("/nowhere"), {}, [law])
    assert law["law_decision"] == {
        "status": "ambiguous",
        "kind": "several",
        "reason": "header cites several Besl. O.",
    }


def test_an_unreadable_candidate_is_named_in_the_reason() -> None:
    found = {"outcome": "incomplete", "reason": None, "sak_ids": [20456], "failed": [20450]}
    assert besl_o_chain(found) == {
        "status": "unresolved",
        "reason": "discovery incomplete: candidate saker not read or not parsed: [20450]",
    }
