"""The replay carries out a recorded act-wide decision atomically (#1196 B)."""

from dataclasses import dataclass, field

import pytest

from lovspor.legaltime.actwide_apply import carry_out
from lovspor.legaltime.actwide_decision import ActwideDecision, Replacement
from lovspor.legaltime.document import Ledd
from lovspor.legaltime.run import events_for
from tests.unit.test_legaltime_1196_stage_b_decide import PLAIN, _baseline, _evidence


@dataclass
class Provision:
    heading: str = ""
    ledd: list[Ledd] = field(default_factory=list)
    applied: list[str] = field(default_factory=list)


def _operation():
    evidence = _evidence(_baseline(*PLAIN))
    op = next(
        e.operation for e in events_for(evidence) if e.operation.kind == "substitute_term_act"
    )
    replacements = tuple(
        Replacement(provision=key, where="ledd 1", pair=1, form="friskolelova", count=1)
        for key in ("§1", "§2")
    )
    return op.model_copy(
        update={"actwide": ActwideDecision(outcome="apply", level="act", replacements=replacements)}
    )


def _provision(text: str, xml: str | None = None) -> Provision:
    return Provision(ledd=[Ledd(text=text, xml=xml if xml is not None else f"<p>{text}</p>")])


@pytest.mark.parametrize("mismatch", ["missing", "text", "markup", "stray"])
def test_decision_mismatch_leaves_every_provision_unchanged(mismatch: str) -> None:
    provisions = {"§1": _provision("friskolelova"), "§2": _provision("friskolelova")}
    if mismatch == "missing":
        del provisions["§2"]
    elif mismatch == "text":
        provisions["§2"] = _provision("anna")
    elif mismatch == "markup":
        provisions["§2"] = _provision("friskolelova", "<p>friskole<i>lova</i></p>")
    else:
        provisions["§3"] = _provision("friskolelova")
    before = {key: (p.heading, list(p.ledd), list(p.applied)) for key, p in provisions.items()}

    reason = carry_out(provisions, _operation())

    assert reason is not None and "differs from S⁻" in reason
    assert {key: (p.heading, p.ledd, p.applied) for key, p in provisions.items()} == before


def test_matching_decision_updates_text_markup_and_provenance() -> None:
    provisions = {"§1": _provision("friskolelova"), "§2": _provision("friskolelova")}
    op = _operation()

    assert carry_out(provisions, op) is None
    for provision in provisions.values():
        assert provision.ledd == [Ledd(text="privatskolelova", xml="<p>privatskolelova</p>")]
        assert provision.applied == [op.id]
