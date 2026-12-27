"""The Politik fixture generator runs lovspor's own path and its refusals hold (E19.01, D7)."""

import json
from hashlib import sha256
from pathlib import Path

import pytest

from lovspor.crosswalk import approval as approvals
from lovspor.crosswalk.canonical import parse_records
from lovspor.crosswalk.errors import CrosswalkError
from lovspor.crosswalk.release import parse_approval
from tests.unit.crosswalk_rc2_fixtures import DESCRIPTIONS, NOT_A_RELEASE, generate


@pytest.fixture(scope="module")
def bundles(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("fixtures") / "out"
    generate(out, "c" * 40)
    return out


def _verify(bundle: Path) -> approvals.SignedApproval:
    raw = (bundle / approvals.APPROVAL_FILE).read_bytes()
    signature = bundle / "approval.json.sig"
    return approvals.signed_approval(
        raw, parse_approval(raw), signature, bundle / "allowed_signers"
    )


def test_every_bundle_is_written_and_noted(bundles: Path) -> None:
    note = json.loads((bundles / "generator.json").read_bytes())
    assert note["note"] == NOT_A_RELEASE
    assert sorted(note["bundles"]) == sorted(DESCRIPTIONS)
    assert note["lovspor_commit"] == "c" * 40
    assert all((bundles / name).is_dir() for name in DESCRIPTIONS)


def test_the_good_bundle_is_a_signed_2_0_0_rc_release_of_both_kinds(bundles: Path) -> None:
    good = bundles / "good"
    signed = _verify(good)
    assert signed.signer.principal == "throwaway-fixture-signer@example.invalid"
    manifest = json.loads((good / "release-candidate-manifest.json").read_bytes())
    assert (manifest["manifest_version"], manifest["schema_version"]) == (2, "2.0.0-rc")
    candidates = [
        r
        for r in parse_records((good / "release-candidate.jsonl").read_bytes())
        if r["release_state"] == "release_candidate"
    ]
    assert {r["decision"]["kind"] for r in candidates} == {"lovvedtak", "besl_o"}
    assert all("proposal" in r["decision"] for r in candidates if r["decision"]["kind"] == "besl_o")


@pytest.mark.parametrize("name", ["wrong-key", "wrong-namespace", "altered-approval"])
def test_the_signature_variants_are_refused(bundles: Path, name: str) -> None:
    with pytest.raises(CrosswalkError, match="refused"):
        _verify(bundles / name)


def test_the_manifest_pin_variant_differs_in_the_manifest_alone(bundles: Path) -> None:
    good = {p.name: p.read_bytes() for p in (bundles / "good").iterdir()}
    mine = {p.name: p.read_bytes() for p in (bundles / "manifest-pin-mismatch").iterdir()}
    assert [k for k in sorted(good) if good[k] != mine.get(k)] == [
        "release-candidate-manifest.json"
    ]
    assert not (bundles / "unsigned" / "approval.json.sig").exists()


@pytest.mark.parametrize(
    "name", ["forged-body-digest", "forged-parsed-identity", "withheld-promotion"]
)
def test_a_tampered_candidate_passes_the_file_pin_and_fails_the_derivation(
    bundles: Path, name: str
) -> None:
    bundle = bundles / name
    candidate = (bundle / "release-candidate.jsonl").read_bytes()
    manifest = json.loads((bundle / "release-candidate-manifest.json").read_bytes())
    assert manifest["files"][0] == {
        "name": "release-candidate.jsonl",
        "sha256": sha256(candidate).hexdigest(),
        "size_bytes": len(candidate),
    }
    good = (bundles / "good" / "release-candidate.jsonl").read_bytes()
    assert candidate != good
    approved = (bundle / approvals.APPROVED_INPUT_FILE).read_bytes()
    assert approved == (bundles / "good" / approvals.APPROVED_INPUT_FILE).read_bytes()


@pytest.mark.parametrize(
    ("name", "besl_o"),
    [
        ("good", {"release_candidate": 2}),
        ("ruled-but-field-missing", {"research_only": 2}),
        ("field-with-wrong-digest", {"research_only": 2}),
        ("incomplete-session", {"release_candidate": 1, "research_only": 1}),
        ("unruled", {"research_only": 2}),
    ],
)
def test_the_gate_bundles_hold_the_gate_s_own_output(
    bundles: Path, name: str, besl_o: dict[str, int]
) -> None:
    manifest = json.loads((bundles / name / "release-candidate-manifest.json").read_bytes())
    kinds = manifest["counts"]["decision_kinds"]
    assert kinds["besl_o"]["attested"] == besl_o
    assert kinds["lovvedtak"]["attested"] == {"release_candidate": 3}
    assert (manifest["besl_o_ruling"] is None) == (name == "unruled")


@pytest.mark.parametrize("name", ["besl-o-without-confirmation", "confirmation-from-wrong-parser"])
def test_the_tampered_besl_o_bundles_promote_what_the_gate_withholds(
    bundles: Path, name: str
) -> None:
    candidate = parse_records((bundles / name / "release-candidate.jsonl").read_bytes())
    promoted = [
        r
        for r in candidate
        if r["release_state"] == "release_candidate" and r["decision"]["kind"] == "besl_o"
    ]
    assert promoted
    if name == "besl-o-without-confirmation":
        assert all(r["second_confirmation"]["outcome"] == "UNVERIFIABLE" for r in promoted)
    else:
        parsers = {
            e["parser_version"]
            for r in promoted
            for e in r["evidence"]
            if e["role"] == "decision_confirmation"
        }
        assert "lagting-agenda-0" in parsers
