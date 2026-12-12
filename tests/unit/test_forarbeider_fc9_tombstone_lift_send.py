"""FC9 slice 3c-2b-iii (#738): a release that carries a tombstone lift, on paths A and B.

The release attestation and the auditor read a release from the remote alone
(``derive_facts``). A release may now add the owner's lift and its signature,
listed in its bot-signed manifest; each carried lift must be the owner's,
judged live at the check time. Anything else under ``withdrawals/`` still makes
the release invalid.
"""

from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest

from lovspor.forarbeider.policy_trust import POLICY_NAMESPACE, RELEASE_NAMESPACE
from lovspor.forarbeider.publication_attestation import derive_facts, touches_withdrawals
from lovspor.forarbeider.publication_audit import _unlisted_lifts, _Walk
from lovspor.forarbeider.publication_audit_models import AuditedCommit
from lovspor.forarbeider.publication_models import ProposedFile, ReleaseManifestFile
from lovspor.forarbeider.publication_remote import RemoteCommit
from lovspor.forarbeider.version_models import canonical_text
from lovspor.forarbeider.withdrawal_lift import TombstoneLift, lift_path, lift_signature_path
from lovspor.forarbeider.withdrawal_verify import WithdrawalFacts
from tests.unit import forarbeider_audit_support as support
from tests.unit.forarbeider_authorization_support import Key, sign
from tests.unit.forarbeider_execution_support import NOW, Rig, _root, make_rig
from tests.unit.forarbeider_release_control_support import OWNER

pytestmark = pytest.mark.usefixtures("pre_mutation_recheck_passes")


@pytest.fixture(params=["A", "B"])
def rig(request: pytest.FixtureRequest, tmp_path: Path) -> Rig:
    return make_rig(tmp_path / "rig", request.param)


def _lift_files(signer: Key) -> dict[str, bytes]:
    lift = TombstoneLift(
        repository="bartoszkobylinski/lovverk-forarbeider",
        document_id="regjeringen-1",
        tombstone_id="a" * 64,
        instruction_sha256="b" * 64,
        reason="withdrawn_in_error",
        signer_principal=OWNER,
        signed_at=NOW - timedelta(hours=1),
        valid_until=NOW + timedelta(days=1),
    )
    record = canonical_text(lift).encode()
    sha = sha256(record).hexdigest()
    return {
        lift_path(sha): record,
        lift_signature_path(sha): sign(signer, record, POLICY_NAMESPACE),
    }


def _listed(files: dict[str, bytes]) -> tuple[ProposedFile, ...]:
    return tuple(
        ProposedFile(
            path=path,
            role="tombstone_lift" if path.endswith(".json") else "tombstone_lift_signature",
            sha256=sha256(data).hexdigest(),
            size_bytes=len(data),
            previous_sha256=None,
        )
        for path, data in sorted(files.items())
    )


def _carrying(rig: Rig, lifts: dict[str, bytes], listed: bool = True) -> RemoteCommit:
    return _carried(rig, lifts, listed)[0]


def _carried(rig: Rig, lifts: dict[str, bytes], listed: bool = True) -> tuple[RemoteCommit, Any]:
    """A genuine next release on ``main`` that also adds ``lifts``, listed in its manifest."""
    history = support.first_release(rig)
    adapters = history.adapters
    template = support.manifest_at(rig, adapters, history.commits[0])
    found = support.next_release(rig, template, support.head(rig, adapters), 2)
    manifest = ReleaseManifestFile.model_validate_json(found.manifest)
    if listed:
        files = tuple(sorted((*manifest.files, *_listed(lifts)), key=lambda item: item.path))
        manifest = manifest.model_copy(update={"files": files})
    raw = canonical_text(manifest).encode()
    release = support.Release(raw, found.files | lifts)
    signature = sign(rig.bot, raw, RELEASE_NAMESPACE)
    oid = support.commit_files(rig, adapters, support.release_files(release, signature))
    commit = support.writer(rig, adapters).main.commit(oid)
    assert commit is not None
    return commit, adapters


def test_a_release_carrying_the_owners_lift_is_a_valid_release(rig: Rig) -> None:
    commit = _carrying(rig, _lift_files(rig.owner))

    facts, reasons = derive_facts(commit, support.expected(rig), NOW)

    assert reasons == ()
    assert facts is not None
    assert any(path.startswith("withdrawals/lifts/") for path in commit.files)


def test_a_carried_lift_another_key_signed_makes_the_release_invalid(rig: Rig) -> None:
    commit = _carrying(rig, _lift_files(rig.stranger))

    facts, reasons = derive_facts(commit, support.expected(rig), NOW)

    assert facts is None
    assert any(r.startswith("lift_invalid:withdrawals/lifts/") for r in reasons), reasons
    assert any(r.endswith(":lift_signature") for r in reasons), reasons


def test_a_lift_outside_the_manifest_makes_the_release_invalid(rig: Rig) -> None:
    commit = _carrying(rig, _lift_files(rig.owner), listed=False)

    facts, reasons = derive_facts(commit, support.expected(rig), NOW)

    assert facts is None and "changed_files_not_the_manifests" in reasons


def test_a_carried_lift_whose_owner_key_was_revoked_since_is_invalid(
    rig: Rig, tmp_path: Path
) -> None:
    commit = _carrying(rig, _lift_files(rig.owner))
    revoked = _root(tmp_path / "revoked", rig.owner, rig.bot, rig.witness_key, (rig.owner,))
    expected = support.expected(rig)._replace(root=revoked)

    facts, reasons = derive_facts(commit, expected, NOW)

    assert facts is None and any(r.endswith(":lift_signature") for r in reasons), reasons


@pytest.mark.parametrize("damage", ["missing_signature", "deleted_signature", "wrong_digest"])
def test_a_carried_lift_must_publish_matching_bytes_and_signature(rig: Rig, damage: str) -> None:
    lifts = _lift_files(rig.owner)
    commit = _carrying(rig, lifts)
    path = next(path for path in lifts if path.endswith(".json"))
    signature_path = path.removesuffix(".json") + ".sig"
    files = dict(commit.files)
    if damage == "missing_signature":
        del files[signature_path]
    elif damage == "deleted_signature":
        files[signature_path] = None
    else:
        files[path] = b"different bytes"

    facts, reasons = derive_facts(commit._replace(files=files), support.expected(rig), NOW)

    assert facts is None
    assert f"lift_not_published:{path}" in reasons


@pytest.mark.parametrize(
    "path",
    ["withdrawals/register.json", "withdrawals/lifts/not-a-digest.json", "withdrawals/other"],
)
def test_only_canonical_lift_paths_are_exempt_from_withdrawal_guard(rig: Rig, path: str) -> None:
    commit = _carrying(rig, _lift_files(rig.owner))

    assert not touches_withdrawals(commit)
    assert touches_withdrawals(commit._replace(files=commit.files | {path: b"data"}))


# --- 3c-2b-iv: the auditor checks a carried lift against the window's register --------------


def test_the_audit_cannot_verify_a_lift_whose_register_lies_before_the_window(rig: Rig) -> None:
    commit, adapters = _carried(rig, _lift_files(rig.owner))

    report = support.run(rig, adapters, commit.parents[0])

    assert f"lift_register_outside_window:{commit.oid}" in report.gaps
    assert report.verdict != "verified_window"


def _audited(oid: str) -> AuditedCommit:
    return AuditedCommit(
        commit=oid, parents=("0" * 40,), classification="release", attestation="attested"
    )


def _withdrawal(oid: str, register: set[str]) -> WithdrawalFacts:
    own = tuple(sorted(register))[:1]
    return WithdrawalFacts(oid, "0" * 40, "c" * 64, "d" * 64, own, frozenset(register), "e" * 64)


def test_a_carried_lift_must_name_a_tombstone_of_the_nearest_older_register() -> None:
    release, older, newer = "1" * 40, "2" * 40, "3" * 40
    commits = (_audited(newer), _audited(release), _audited(older))
    held = _Walk(commits, True, (), (_withdrawal(older, {"t1"}),), ((release, ("t1",)),))
    unknown = held._replace(lifts=((release, ("t9",)),))
    before_release = held._replace(withdrawals=(_withdrawal(newer, {"t9"}),))

    assert _unlisted_lifts(held) == ([], [])
    assert _unlisted_lifts(unknown) == ([f"lift_names_no_tombstone:{release}"], [])
    assert _unlisted_lifts(before_release) == ([], [f"lift_register_outside_window:{release}"])


def test_each_release_uses_its_nearest_older_register_for_every_carried_lift() -> None:
    newest_release, nearest, older_release, oldest = (str(i) * 40 for i in range(1, 5))
    commits = tuple(_audited(oid) for oid in (newest_release, nearest, older_release, oldest))
    walk = _Walk(
        commits,
        True,
        (),
        (_withdrawal(nearest, {"t1", "t2"}), _withdrawal(oldest, {"t1"})),
        ((newest_release, ("t1", "t2")), (older_release, ("t1",))),
    )

    assert _unlisted_lifts(walk) == ([], [])
    # The newer register cannot establish that t2 existed at the older release.
    earlier_unknown = walk._replace(lifts=((older_release, ("t1", "t2")),))
    assert _unlisted_lifts(earlier_unknown) == (
        [f"lift_names_no_tombstone:{older_release}"],
        [],
    )
    # One matching lift must not conceal another lift absent from the register.
    partly_unknown = walk._replace(lifts=((newest_release, ("t1", "t9")),))
    assert _unlisted_lifts(partly_unknown) == (
        [f"lift_names_no_tombstone:{newest_release}"],
        [],
    )
