"""The deployed RC 1518 and the 2026-12-18 capture, replayed by this code (E19.01, D3).

Runs only where the owner's private release workspace and the two captures are
mounted; a skip is not a pass. Nothing here signs: the RC 1518 approval proof is
the owner's own, and it is only verified, by the trusted signers shipped with
the engine. The paths default to the operator's layout and can be moved with
LOVSPOR_RC1518_DIR, LOVSPOR_RC1518_CAPTURE and LOVSPOR_FULL_CAPTURE.
"""

import os
from hashlib import sha256
from pathlib import Path

import pytest

from lovspor.crosswalk import approval as approvals
from lovspor.crosswalk.build import BuildOptions, build
from lovspor.crosswalk.commands import read_signed_approval
from lovspor.crosswalk.manifest import build_manifest, render_manifest
from lovspor.crosswalk.release import promote

RELEASE = Path(
    os.environ.get(
        "LOVSPOR_RC1518_DIR", Path.home() / "lovspor-ops/e18-95-crosswalk-release/final-1518"
    )
)
CAPTURE = Path(
    os.environ.get("LOVSPOR_RC1518_CAPTURE", "/Volumes/T7/crosswalk-rc-1518-2026-12-19/capture")
)
FULL = Path(os.environ.get("LOVSPOR_FULL_CAPTURE", "/Volumes/T7/crosswalk-full-2026-12-18"))
INPUT_SHA256 = "b3c46d6072028a6dd4836f42b518c79db2f96b20da7067e639c87fcaf6819d9e"
CANDIDATE_SHA256 = "64d4621901e20ba57f3f5a3852b343dc7371a480857a74e652a04738c2dc1986"
MANIFEST_SHA256 = "ee5b94ccc13974a0d3a719a1fc318fbca86c889070347983fa3c42d842be33e7"
FULL_PRODUCER = "d01e406298f09a6930ab578433928fb1d19e5329"
FULL_BUILDS = {
    "build-1.0.jsonl": "ed155d89918d923540090bc13a4c0f0b97c3352aca341520dba7578bc90bc888",
    "build-research.jsonl": "6610faeac7a0b881a62793ee92f63c92efa6861df483e6d42b142a3ad7b995f9",
}
needs_rc = pytest.mark.skipif(
    not (RELEASE / "proof" / "approval.json.sig").exists()
    or not (CAPTURE / "capture-manifest.json").exists(),
    reason="no RC 1518 release workspace and capture here",
)
needs_full = pytest.mark.skipif(
    not (FULL / "cache" / "capture-manifest.json").exists(), reason="no 2026-12-18 capture here"
)
pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def replayed() -> tuple[bytes, approvals.SignedApproval]:
    data = (RELEASE / "input.jsonl").read_bytes()
    assert sha256(data).hexdigest() == INPUT_SHA256
    signed = read_signed_approval(RELEASE / "proof" / approvals.APPROVAL_FILE)
    promoted, counts = promote(data, signed.approval, CAPTURE)
    assert counts == {"promoted": 1518}
    return promoted, signed


@needs_rc
def test_the_signed_rc_1518_replays_byte_for_byte(
    replayed: tuple[bytes, approvals.SignedApproval],
) -> None:
    promoted, _ = replayed
    assert sha256(promoted).hexdigest() == CANDIDATE_SHA256
    assert promoted == (RELEASE / "release-candidate.jsonl").read_bytes()


@needs_rc
def test_the_rc_1518_manifest_is_reproduced_byte_for_byte(
    replayed: tuple[bytes, approvals.SignedApproval],
) -> None:
    promoted, signed = replayed
    approved = (RELEASE / "proof" / approvals.APPROVED_INPUT_FILE).read_bytes()
    proof = approvals.prove_candidates(promoted, approved, signed, CAPTURE)
    manifest = render_manifest(build_manifest(promoted, "release-candidate.jsonl", CAPTURE, proof))
    assert sha256(manifest).hexdigest() == MANIFEST_SHA256
    assert manifest == (RELEASE / "release-candidate-manifest.json").read_bytes()


@needs_full
@pytest.mark.parametrize("name", sorted(FULL_BUILDS))
def test_the_default_and_research_builds_are_unchanged(name: str) -> None:
    options = BuildOptions(FULL_PRODUCER, besl_o=name == "build-research.jsonl")
    data = build(FULL / "cache", options)
    assert sha256(data).hexdigest() == FULL_BUILDS[name]
