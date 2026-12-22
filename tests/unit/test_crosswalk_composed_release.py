"""A composed 2.0.0-rc input through check, gate, proof and manifest (E19.01, D3-D6).

Approvals here are SYNTHETIC test data signed with throwaway keys; none is the
owner's, and the owner model is unchanged: same five fields, same namespace.
"""

import json
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from pytest_httpx import HTTPXMock

from lovspor.crosswalk import approval as approvals
from lovspor.crosswalk.canonical import parse_records
from lovspor.crosswalk.check import check, fully_reproduced
from lovspor.crosswalk.composition import load_captures
from lovspor.crosswalk.errors import CrosswalkError
from lovspor.crosswalk.manifest import BLOCKERS_RC2, STORTINGET_SOURCE, build_manifest
from lovspor.crosswalk.release import consent_of, ineligibility, parse_approval, promote
from tests.unit.crosswalk_rc2_support import PINNED_SHA256, Scene, approval, make_scene, rc2
from tests.unit.crosswalk_signing import Signing, approval_dir, new_signer, sign, trust
from tests.unit.test_crosswalk_rc2_contract import besl_o_rc2

FILE_BASES = frozenset({"stated_for_file", "stated_for_dataset"})


@pytest.fixture
def scene(tmp_path: Path, httpx_mock: HTTPXMock) -> Scene:
    return make_scene(tmp_path, httpx_mock)


def _promoted(scene: Scene, r2: str = "rejected") -> tuple[bytes, dict[str, int]]:
    return promote(scene.data, approval(scene.data, r2), scene.source())


def test_a_composed_input_is_reproduced_act_by_act(scene: Scene) -> None:
    report = check(scene.data, cache=scene.source())
    assert report.passed, report.problems
    assert fully_reproduced(report)


def test_the_parts_captures_must_be_given_in_order(scene: Scene) -> None:
    with pytest.raises(CrosswalkError, match="part 1: the capture is not the one the part names"):
        load_captures(scene.composition, [scene.captures.b, scene.captures.a], scene.baseline)
    with pytest.raises(CrosswalkError, match="one --part-cache per part"):
        load_captures(scene.composition, [scene.captures.a], scene.baseline)


def test_the_baseline_the_composition_names_is_required_and_exact(scene: Scene) -> None:
    caches = [scene.captures.a, scene.captures.b]
    with pytest.raises(CrosswalkError, match="give --baseline"):
        load_captures(scene.composition, caches)
    with pytest.raises(CrosswalkError, match="not the release the composition names"):
        load_captures(scene.composition, caches, scene.baseline + b"\n")


def _edited(raw: bytes, change: Any) -> bytes:
    doc = json.loads(raw)
    change(doc)
    return json.dumps(doc).encode()


def test_an_act_no_part_names_is_a_problem(scene: Scene) -> None:
    raw = _edited(scene.composition, lambda d: d["parts"][1]["act_ids"].pop())
    report = check(scene.data, cache=scene.source(raw))
    assert any("no part of the composition reproduces it" in p for p in report.problems)


def test_an_act_moved_to_the_other_part_is_refused(scene: Scene) -> None:
    def move(doc: dict[str, Any]) -> None:
        doc["parts"][0]["act_ids"].append(doc["parts"][1]["act_ids"].pop())

    report = check(scene.data, cache=scene.source(_edited(scene.composition, move)))
    assert "part 1: its decision_kinds is not its records'" in report.problems
    assert "part 2: its records_sha256 is not its records'" in report.problems


def _forged(doc: dict[str, Any]) -> None:
    """The review probe of PR #1409: no baseline, garbage digests, a mislabelled part."""
    doc["baseline"] = None
    doc["output_sha256"] = "0" * 64
    for part in doc["parts"]:
        part["records_sha256"] = "1" * 64
    doc["parts"][0]["decision_kinds"] = ["besl_o"]
    doc["parts"][0]["producer_commits"] = ["forged"]


def test_the_review_probe_composition_is_refused(scene: Scene) -> None:
    raw = _edited(scene.composition, _forged)
    source = load_captures(raw, [scene.captures.a, scene.captures.b])
    report = check(scene.data, cache=source)
    assert set(report.problems) >= {
        "the composition's output_sha256 is not this file's research input",
        "part 1: its decision_kinds is not its records'",
        "part 1: its producer_commits is not its records'",
        "part 1: its records_sha256 is not its records'",
        "part 2: its records_sha256 is not its records'",
    }
    with pytest.raises(CrosswalkError):
        promote(scene.data, approval(scene.data), source)


@pytest.mark.parametrize(
    "field",
    ["output_sha256", "records_sha256", "decision_kinds", "producer_commits", "lovverk_commits"],
)
def test_each_stated_fact_is_recomputed(scene: Scene, field: str) -> None:
    def change(doc: dict[str, Any]) -> None:
        if field == "output_sha256":
            doc[field] = "0" * 64
        else:
            doc["parts"][1][field] = (
                ["lovvedtak"]
                if field == "decision_kinds"
                else ("2" * 64 if field == "records_sha256" else ["c" * 40])
            )

    report = check(scene.data, cache=scene.source(_edited(scene.composition, change)))
    assert not report.passed


def test_an_excluded_act_that_is_in_the_file_is_refused(scene: Scene) -> None:
    def claim(doc: dict[str, Any]) -> None:
        doc["excluded"][0]["act_id"] = doc["parts"][1]["act_ids"][0]

    report = check(scene.data, cache=scene.source(_edited(scene.composition, claim)))
    assert any("listed as excluded, but in the file" in p for p in report.problems)


def test_a_composition_without_a_baseline_never_promotes(scene: Scene) -> None:
    raw = _edited(scene.composition, lambda d: d.__setitem__("baseline", None))
    source = load_captures(raw, [scene.captures.a, scene.captures.b])
    assert check(scene.data, cache=source).passed
    with pytest.raises(CrosswalkError, match="keeps every link of the deployed 1.0.0-rc"):
        promote(scene.data, approval(scene.data), source)


def test_a_single_capture_2_0_0_rc_file_never_promotes(scene: Scene) -> None:
    data = rc2(scene.captures.b)
    assert check(data, cache=scene.captures.b).passed
    with pytest.raises(CrosswalkError, match="keeps every link of the deployed 1.0.0-rc"):
        promote(data, approval(data), scene.captures.b)


def test_a_single_capture_2_0_0_rc_research_manifest_is_still_written(scene: Scene) -> None:
    data = rc2(scene.captures.b)
    manifest = build_manifest(data, "b.jsonl", scene.captures.b)
    assert (manifest["manifest_version"], manifest["release_state"]) == (2, "research_only")


def test_an_act_named_twice_refuses_the_composition(scene: Scene) -> None:
    raw = _edited(
        scene.composition, lambda d: d["parts"][1]["act_ids"].append(d["parts"][0]["act_ids"][0])
    )
    with pytest.raises(CrosswalkError, match="an act is named twice"):
        scene.source(raw)


@pytest.mark.parametrize("field", ["schema_version", "composition_version", "extra"])
def test_a_malformed_composition_is_refused(scene: Scene, field: str) -> None:
    raw = _edited(scene.composition, lambda d: d.__setitem__(field, "2.0.0-research"))
    with pytest.raises(CrosswalkError, match="composition refused"):
        scene.source(raw)


def test_the_gate_promotes_both_kinds_under_one_approval(scene: Scene) -> None:
    promoted, counts = _promoted(scene)
    candidates = [r for r in parse_records(promoted) if r["release_state"] == "release_candidate"]
    kinds = sorted({r["decision"]["kind"] for r in candidates})
    assert kinds == ["besl_o", "lovvedtak"]
    assert counts["promoted"] == len(candidates) == 5
    assert counts["not an active attested record"] > 0
    assert all(r["status"] == "attested" for r in candidates)


def test_the_promoted_file_still_passes_its_composition(scene: Scene) -> None:
    promoted, _ = _promoted(scene)
    report = check(promoted, cache=scene.source())
    assert report.passed, report.problems


def test_an_approval_of_other_bytes_promotes_nothing(scene: Scene) -> None:
    other = approval(scene.data + b"")
    tampered = scene.data.replace(b'"number":45', b'"number":46', 1)
    with pytest.raises(CrosswalkError, match="names other bytes"):
        promote(tampered, other, scene.source())


def test_the_gate_refuses_a_record_breaking_the_release_invariants() -> None:
    record = besl_o_rc2()
    consent = consent_of(approval(b"", ruling="pinned"))
    assert ineligibility(record, FILE_BASES, consent) is None
    record["evidence"][2]["parser_version"] = "besl-o-discovery-4"
    assert ineligibility(record, FILE_BASES, consent) == "breaks a 2.0.0-rc release invariant"
    record["status"] = "ambiguous"
    assert ineligibility(record, FILE_BASES, consent) == "not an active attested record"


@pytest.fixture
def signer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Signing:
    made = new_signer(tmp_path / "keys")
    trust(monkeypatch, made)
    return made


def _proof(scene: Scene, tmp_path: Path, signer: Signing) -> approvals.CandidateProof:
    directory = approval_dir(tmp_path / "proof", scene.data, signer, PINNED_SHA256)
    raw = (directory / approvals.APPROVAL_FILE).read_bytes()
    parsed = parse_approval(raw)
    signed = approvals.signed_approval(raw, parsed, directory / "approval.json.sig", signer.signers)
    promoted, _ = promote(scene.data, parsed, scene.source())
    return approvals.prove_candidates(promoted, scene.data, signed, scene.source())


def test_the_proof_names_the_composition(scene: Scene, tmp_path: Path, signer: Signing) -> None:
    proof = _proof(scene, tmp_path, signer)
    assert proof.capture_manifest_sha256 == sha256(scene.composition).hexdigest()
    assert proof.block["signature_namespace"] == "lovspor-crosswalk-approval"


def _manifest(scene: Scene, tmp_path: Path, signer: Signing) -> dict[str, Any]:
    proof = _proof(scene, tmp_path, signer)
    promoted, _ = promote(scene.data, approval(scene.data), scene.source())
    return build_manifest(promoted, "release-candidate.jsonl", scene.source(), proof)


def test_the_release_manifest_is_version_2(scene: Scene, tmp_path: Path, signer: Signing) -> None:
    manifest = _manifest(scene, tmp_path, signer)
    assert (manifest["manifest_version"], manifest["schema_version"]) == (2, "2.0.0-rc")
    assert manifest["release_state"] == "release_candidate"
    assert STORTINGET_SOURCE in manifest["attribution"]["sources"]
    assert manifest["unresolved_blockers"] == BLOCKERS_RC2
    assert any("ADR-0032" in b for b in BLOCKERS_RC2)
    note = manifest["attribution"]["confirmations"]
    assert "two records of Stortinget's one system" in note
    assert "not two independent institutions" in note
    assert manifest["besl_o_ruling"]["sha256"] == PINNED_SHA256
    assert manifest["approval"]["besl_o_ruling_sha256"] == PINNED_SHA256
    assert manifest["approval"]["pinned_besl_o_ruling_sha256"] == PINNED_SHA256
    assert manifest["approval"]["signer_principal"] == "test-owner@example.invalid"


def test_the_release_manifest_counts_kinds_and_names_its_sources(
    scene: Scene, tmp_path: Path, signer: Signing
) -> None:
    manifest = _manifest(scene, tmp_path, signer)
    kinds = manifest["counts"]["decision_kinds"]
    assert kinds["besl_o"]["attested"] == {"release_candidate": 2}
    assert kinds["lovvedtak"]["attested"] == {"release_candidate": 3}
    provenance = manifest["provenance"]
    assert provenance["composition_sha256"] == sha256(scene.composition).hexdigest()
    caches = [scene.captures.a, scene.captures.b]
    shas = [sha256((c / "capture-manifest.json").read_bytes()).hexdigest() for c in caches]
    assert provenance["capture_manifest_sha256s"] == shas
    assert manifest["composition"]["sha256"] == provenance["composition_sha256"]
    assert manifest["baseline"] == {
        "release_candidate_sha256": sha256(scene.baseline).hexdigest(),
        "schema_version": "1.0.0-rc",
        "preserved_acts": 3,
    }


def test_a_proof_replayed_against_another_composition_is_refused(
    scene: Scene, tmp_path: Path, signer: Signing
) -> None:
    proof = _proof(scene, tmp_path, signer)
    promoted, _ = promote(scene.data, approval(scene.data), scene.source())
    other = scene.source(scene.composition.replace(b"}", b"} ", 1))
    with pytest.raises(CrosswalkError, match="replayed against another capture"):
        build_manifest(promoted, "rc.jsonl", other, proof)


def test_a_wrong_namespace_or_key_is_refused(scene: Scene, tmp_path: Path, signer: Signing) -> None:
    directory = approval_dir(tmp_path / "proof", scene.data, signer, PINNED_SHA256)
    approval_file = directory / approvals.APPROVAL_FILE
    raw = approval_file.read_bytes()
    parsed = parse_approval(raw)
    approvals.signature_path(approval_file).unlink()
    sign(signer, approval_file, namespace="lovspor-other")
    with pytest.raises(CrosswalkError, match="refused"):
        approvals.signed_approval(raw, parsed, directory / "approval.json.sig", signer.signers)
    stranger = new_signer(tmp_path / "stranger")
    approvals.signature_path(approval_file).unlink()
    sign(stranger, approval_file)
    with pytest.raises(CrosswalkError, match="refused"):
        approvals.signed_approval(raw, parsed, directory / "approval.json.sig", signer.signers)


def test_a_research_file_is_refused_by_the_composed_path(scene: Scene) -> None:
    research = scene.data.replace(
        b'"schema_version":"2.0.0-rc"', b'"schema_version":"2.0.0-research"'
    )
    report = check(research, cache=scene.source())
    assert not report.passed


def test_a_release_candidate_revision_in_the_approved_input_is_refused(
    scene: Scene, tmp_path: Path, signer: Signing
) -> None:
    promoted, _ = _promoted(scene)
    directory = approval_dir(tmp_path / "proof", promoted, signer, PINNED_SHA256)
    raw = (directory / approvals.APPROVAL_FILE).read_bytes()
    parsed = parse_approval(raw)
    signed = approvals.signed_approval(raw, parsed, directory / "approval.json.sig", signer.signers)
    with pytest.raises(CrosswalkError, match="carries release_candidate revisions"):
        approvals.prove_candidates(promoted, promoted, signed, scene.source())
