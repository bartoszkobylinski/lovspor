"""Owner ruling 2026-12-01 (#861, item 2) on the archives pinned that day.

``lti/2022/nl-20220617-045.xml`` (``lov/2022-06-17-45``, member sha256 ``787431d1…0eef7``) in
the 2001-2025 archive pinned 2026-12-01 (``1cacb4bf…``). Operation ``#2:II:22.0`` is attributed
to barnevernsloven and reads "I § 18-2 nr. 16 skal endringen i lov 29. april 2005 nr. 20 om
innkreving av underholdsbidrag mv. § 5 annet ledd annet punktum lyde:". It is outside the closed
grammar (``unsupported``) and names exactly one section of barnevernsloven, so it reaches § 18-2
only: § 18-2 is ``unresolved`` and the operation is no act-level problem.

Runs only where the pinned archives sit in the gitignored cache; a skip is not a pass.
"""

from datetime import date
from pathlib import Path

import pytest

from lovspor.legaltime.archive import collect, file_sha256
from lovspor.legaltime.reach import single_section
from lovspor.legaltime.run import events_for, state_at

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "data/cache/legaltime"
ARCHIVES = [CACHE / "lovtidend-avd1-2001-2025.tar.bz2", CACHE / "lovtidend-avd1-2026.tar.bz2"]
PIN = "1cacb4bf41a154099992d993eb88e01dd7d8a2a36933020fcb4f8ea6c45aa6d1"
MEMBER_SHA = "787431d145fd54f707f4bf4cc66568436caf56e9ebcd88b7aaa2464f71d0eef7"
BARNEVERNSLOVEN = "lov/2021-06-18-97"
OP = "lov/2022-06-17-45#2:II:22.0"
VERBATIM = (
    "I § 18-2 nr. 16 skal endringen i lov 29. april 2005 nr. 20 om innkreving av "
    "underholdsbidrag mv. § 5 annet ledd annet punktum lyde:"
)

pytestmark = pytest.mark.skipif(
    not ARCHIVES[0].exists() or file_sha256(ARCHIVES[0]) != PIN,
    reason="local archives are not the pinned ones",
)


def test_the_motivating_operation_reaches_section_18_2_only() -> None:
    evidence = collect(BARNEVERNSLOVEN, ARCHIVES)
    member = next(d for d in evidence.amenders if d.header.refid == "lov/2022-06-17-45")
    assert member.sha256 == MEMBER_SHA
    events = events_for(evidence)
    op = next(e.operation for e in events if e.operation.id == OP)
    assert (op.kind, op.act, op.instruction) == ("unsupported", BARNEVERNSLOVEN, VERBATIM)
    assert single_section(op) == "§18-2"
    state = state_at(evidence, events, date(2023, 1, 1))
    assert not any(problem.startswith(f"{OP}: ") for problem in state.act_level_problems)
    section = next(p for p in state.provisions if p.key == "§18-2")
    assert section.status == "unresolved"
    assert any(problem.startswith(f"{OP}: ") for problem in section.problems)


FRISKOLELOVA = "lov/2003-07-04-84"
HEADER_MEMBER_SHA = "7c76967adb8cddaaeaad0eae614d587e31a7528ae50c8a6221663980988e7a1e"
HEADERS = {  # header sentence → (its section, the structural child that follows it)
    "lov/2004-11-26-74#0:I:21.0": ("§4-2", "lov/2004-11-26-74#0:I:22.0"),
    "lov/2004-11-26-74#0:I:25.0": ("§4-4", "lov/2004-11-26-74#0:I:26.0"),
}


def test_a_header_reaches_its_section_only_because_its_children_stay_act_level() -> None:
    """``lti/2004/nl-20041126-074.xml`` (sha256 ``7c76967a…7a1e``), amending friskolelova.

    "§ 4-2 endres slik:" is followed by "§ 4-2 andre ledd blir § 6A-4 første ledd."; "§ 4-4
    endres slik:" by "Siste punktum blir § 6A-5.". The headers carry no payload and reach one
    section; the children move text into new sections, are separate operations and stay act-level
    problems. Were the parser to fold a child into its header, this fails.
    """
    evidence = collect(FRISKOLELOVA, ARCHIVES)
    member = next(d for d in evidence.amenders if d.header.refid == "lov/2004-11-26-74")
    assert member.sha256 == HEADER_MEMBER_SHA
    events = events_for(evidence)
    ops = {e.operation.id: e.operation for e in events}
    state = state_at(evidence, events, date(2008, 1, 1))
    act_level = {problem.split(": ", 1)[0] for problem in state.act_level_problems}
    provisions = {p.key: p for p in state.provisions}
    for header_id, (key, child_id) in HEADERS.items():
        header, child = ops[header_id], ops[child_id]
        assert (header.ledd, header.new_provision, single_section(header)) == ((), None, key)
        assert (child.kind, single_section(child)) == ("unsupported", None)
        assert child_id in act_level and header_id not in act_level
        assert any(p.startswith(f"{header_id}: ") for p in provisions[key].problems)
