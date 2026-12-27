"""`compose`: one 2.0.0-rc input from two verified captures (E19.01, D5).

Each part is checked strictly against its own capture before anything is taken;
an act held by two parts must say the same in both; every candidate link of the
baseline release must be kept. Nothing is silently replaced.
"""

import json
from hashlib import sha256
from pathlib import Path

import pytest
from pytest_httpx import HTTPXMock

from lovspor.crosswalk.build import BuildOptions, build
from lovspor.crosswalk.canonical import parse_records, serialize_records
from lovspor.crosswalk.compose import Part, _take, _Union, compose, render_composition
from lovspor.crosswalk.composition import baseline_candidates
from lovspor.crosswalk.errors import CrosswalkContractError, CrosswalkError
from tests.unit.crosswalk_rc2_support import Captures2, baseline, parts, rc2, two_captures
from tests.unit.crosswalk_support import PRODUCER, attested


@pytest.fixture
def captures(tmp_path: Path, httpx_mock: HTTPXMock) -> Captures2:
    return two_captures(tmp_path, httpx_mock)


def _acts(data: bytes) -> dict[str, dict]:
    return {r["amending_lov_id"]: r for r in parse_records(data)}


def test_the_union_takes_each_part_s_kinds(captures: Captures2) -> None:
    composed = compose(parts(captures))
    acts = _acts(composed.data)
    a, b = _acts(rc2(captures.a)), _acts(rc2(captures.b))
    wanted_a = {k for k, r in a.items() if (r["decision"] or {}).get("kind") == "lovvedtak"}
    wanted_b = {k for k, r in b.items() if (r["decision"] or {}).get("kind") == "besl_o"}
    assert set(acts) == wanted_a | wanted_b
    assert all(acts[k] == a[k] for k in wanted_a) and all(acts[k] == b[k] for k in wanted_b)
    first, second = composed.composition.parts
    assert first.act_ids == sorted(wanted_a) and second.act_ids == sorted(wanted_b)
    assert composed.report["union"] == len(acts)
    assert composed.report["conflicts"] == 0


def test_the_composition_binds_each_part_and_the_output(captures: Captures2) -> None:
    composed = compose(parts(captures))
    for part, given in zip(composed.composition.parts, parts(captures), strict=True):
        manifest = (given.cache / "capture-manifest.json").read_bytes()
        assert part.capture_manifest_sha256 == sha256(manifest).hexdigest()
        mine = [r for r in parse_records(composed.data) if r["amending_lov_id"] in part.act_ids]
        assert part.records_sha256 == sha256(serialize_records(mine)).hexdigest()
        assert part.producer_commits == [PRODUCER]
    assert [p.decision_kinds for p in composed.composition.parts] == [["lovvedtak"], ["besl_o"]]
    assert composed.composition.output_sha256 == sha256(composed.data).hexdigest()
    reported = [p["file_sha256"] for p in composed.report["parts"]]  # type: ignore[index]
    assert reported == [sha256(given.data).hexdigest() for given in parts(captures)]


def test_every_act_left_out_is_listed_with_its_reason(captures: Captures2) -> None:
    composed = compose(parts(captures))
    a, b = _acts(rc2(captures.a)), _acts(rc2(captures.b))
    taken = set(_acts(composed.data))
    left = {x.act_id: x for x in composed.composition.excluded}
    assert set(left) == (set(a) | set(b)) - taken
    assert composed.report["excluded"] == [x.model_dump() for x in composed.composition.excluded]
    several = left["LOV-2001-12-21-112"]
    assert (several.part, several.decision_kind, several.status) == (2, None, "ambiguous")
    assert several.reason.startswith("no single decision by part 2")
    besl = left["LOV-2009-06-19-107"]
    assert (besl.part, besl.decision_kind) == (1, "besl_o")
    assert "decision kind besl_o not taken by part 1" in besl.reason
    counts = [p["not_of_its_kinds"] for p in composed.report["parts"]]  # type: ignore[index]
    assert sum(counts) == len(left)


def test_composing_twice_gives_the_same_bytes(captures: Captures2) -> None:
    one, two = compose(parts(captures)), compose(parts(captures))
    assert one.data == two.data
    assert render_composition(one.composition) == render_composition(two.composition)
    assert json.loads(render_composition(one.composition))["composition_version"] == 1


def test_an_act_in_two_parts_that_agree_is_a_duplicate_kept_once(captures: Captures2) -> None:
    a = Part(rc2(captures.a), captures.a, ("lovvedtak",))
    composed = compose([a, a])
    assert composed.data == compose([a]).data
    taken = composed.composition.parts[0].act_ids
    assert composed.report["duplicates"] == len(taken) < len(parse_records(a.data))
    assert composed.composition.parts[1].act_ids == []
    assert composed.composition.parts[1].decision_kinds == []


def test_an_act_two_parts_disagree_on_is_never_replaced() -> None:
    first = attested()
    other = attested()
    other["sak_id"] = 89017
    same_but_bytes = attested()
    same_but_bytes["evidence"][0]["body_sha256"] = "0" * 64
    union = _Union({}, {}, [], [])
    _take(union, [first], ("lovvedtak",), 0)
    _take(union, [same_but_bytes], ("besl_o",), 1)
    _take(union, [other], ("besl_o",), 2)
    assert union.duplicates == ["LOV-2022-06-17-63"]
    assert union.conflicts == ["LOV-2022-06-17-63"]
    assert union.taken["LOV-2022-06-17-63"] is first


def test_the_baseline_links_are_kept_and_counted(captures: Captures2) -> None:
    rc = baseline(captures.a)
    composed = compose(parts(captures), rc)
    kept = baseline_candidates(parse_records(rc))
    assert composed.composition.baseline is not None
    assert composed.composition.baseline.preserved_acts == len(kept) == 3
    acts = _acts(composed.data)
    for record in kept:
        mine = acts[record["amending_lov_id"]]
        assert (mine["decision"], mine["sak_id"]) == (record["decision"], record["sak_id"])


def test_a_baseline_link_lost_refuses_the_composition(captures: Captures2) -> None:
    only_b = [parts(captures)[1]]
    with pytest.raises(CrosswalkContractError, match="baseline release is missing"):
        compose(only_b, baseline(captures.a))


def test_a_baseline_link_changed_refuses_the_composition(captures: Captures2) -> None:
    rc = baseline(captures.a).replace(b'"number":85', b'"number":86')
    with pytest.raises(CrosswalkContractError, match="baseline release is changed"):
        compose(parts(captures), rc)


def test_a_baseline_of_another_contract_is_refused(captures: Captures2) -> None:
    with pytest.raises(CrosswalkError, match="not a 1.0.0-rc file"):
        compose(parts(captures), rc2(captures.a))


def test_a_part_of_another_contract_is_refused(captures: Captures2) -> None:
    one = Part(build(captures.a, BuildOptions(PRODUCER)), captures.a, ("lovvedtak",))
    with pytest.raises(CrosswalkError, match="not a fresh 2.0.0-rc build"):
        compose([one])


def test_a_part_not_reproduced_by_its_capture_is_refused(captures: Captures2) -> None:
    wrong = Part(rc2(captures.a), captures.b, ("lovvedtak",))
    with pytest.raises(CrosswalkContractError, match="not reproduced from the capture"):
        compose([wrong])


@pytest.mark.parametrize("kinds", [(), ("besl_l",)])
def test_a_part_names_known_decision_kinds(captures: Captures2, kinds: tuple[str, ...]) -> None:
    with pytest.raises(CrosswalkError, match="decision kinds are"):
        compose([Part(rc2(captures.a), captures.a, kinds)])  # type: ignore[arg-type]
