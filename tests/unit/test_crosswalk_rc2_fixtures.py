"""The Politik fixture generator runs lovspor's own path and its refusals hold (E19.01, D7)."""

import json
from pathlib import Path

import pytest

from lovspor.crosswalk import approval as approvals
from lovspor.crosswalk.canonical import parse_records
from lovspor.crosswalk.errors import CrosswalkError
from lovspor.crosswalk.release import Approval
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
        raw, Approval.model_validate_json(raw), signature, bundle / "allowed_signers"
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


def test_the_other_variants_differ_from_the_good_bundle_in_one_file(bundles: Path) -> None:
    good = {p.name: p.read_bytes() for p in (bundles / "good").iterdir()}
    for name in ("forged-body-digest", "forged-parsed-identity", "manifest-pin-mismatch"):
        mine = {p.name: p.read_bytes() for p in (bundles / name).iterdir()}
        assert sorted(k for k in good if good[k] != mine.get(k)) != []
        assert len([k for k in good if good[k] != mine.get(k)]) == 1
    assert not (bundles / "unsigned" / "approval.json.sig").exists()
