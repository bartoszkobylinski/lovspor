"""M9-1: the ``github_ref`` locator, and every existing log's bytes kept (M9 design §2, §4).

A bootstrap names its authority, so the log id covers it. Adding a locator
kind must leave every ``git_ref`` bootstrap byte-identical (the golden bytes
below were computed before the change), and a ``github_ref`` log, whose
transport is M9-2, must fail closed everywhere: verification, bootstrap and
advance. No GitHub request is made.
"""

from pathlib import Path

import pytest
from pydantic import ValidationError

from lovspor.forarbeider import witness_checkpoint
from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.policy_trust import LOG_NAMESPACE
from lovspor.forarbeider.version_models import canonical_text
from lovspor.forarbeider.witness_checkpoint import TrustedLog, require_current
from lovspor.forarbeider.witness_checkpoint_models import (
    AuthorityLocator,
    GitHubRefLocator,
    LogBootstrap,
    LogBootstrapV2,
    log_id_of,
    parse_bootstrap,
)
from tests.unit.forarbeider_authorization_support import sign
from tests.unit.forarbeider_checkpoint_support import REF, World, make_world

LOCAL = AuthorityLocator(remote="/srv/lovspor/witness.git", ref="refs/heads/witness/anchors")
PIN = GitHubRefLocator(
    repository="bartoszkobylinski/lovspor-witness-pins", ref="refs/heads/witness/anchors"
)
V1_BYTES = (
    '{\n  "authority": {\n    "kind": "git_ref",\n    "ref": "refs/heads/witness/anchors",\n'
    '    "remote": "/srv/lovspor/witness.git"\n  },\n'
    '  "bootstrap_version": "witness-log-bootstrap/1",\n  "nonce": "' + "a" * 64 + '",\n'
    '  "purpose": "control_plane_anchors",\n'
    '  "record_type": "forarbeider_witness_log_bootstrap",\n'
    '  "repository": "bartoszkobylinski/lovverk-forarbeider",\n  "schema_version": 1,\n'
    '  "witness_keys": [\n    "SHA256:' + "A" * 43 + '"\n  ]\n}\n'
)
V1_LOG_ID = "fd9286bc19d1ddc59d321c9088e9eccd128853bcd8819c144aa40f2153f570e4"
V2_LOG_ID = "2ec4ab20870a4d276e6f4f297ae81f36cd4b219eca352e268830b4ebfcc80b36"


def _v1(authority: AuthorityLocator | GitHubRefLocator = LOCAL) -> LogBootstrap:
    return LogBootstrap(
        repository="bartoszkobylinski/lovverk-forarbeider",
        purpose="control_plane_anchors",
        nonce="a" * 64,
        witness_keys=("SHA256:" + "A" * 43,),
        authority=authority,
    )


def _v2(authority: AuthorityLocator | GitHubRefLocator = LOCAL) -> LogBootstrapV2:
    return LogBootstrapV2(
        repository="bartoszkobylinski/lovverk-forarbeider",
        purpose="publication_quarantine",
        quarantine_ledger_id="ledger-1",
        nonce="b" * 64,
        witness_keys=("SHA256:" + "B" * 43,),
        authority=authority,
    )


# --- existing logs keep their bytes and their ids ------------------------------------------------


def test_a_git_ref_bootstrap_keeps_its_bytes_and_log_id() -> None:
    assert canonical_text(_v1()) == V1_BYTES
    assert log_id_of(_v1()) == V1_LOG_ID
    assert log_id_of(_v2()) == V2_LOG_ID


def test_a_git_ref_bootstrap_reads_back_as_the_same_record() -> None:
    for bootstrap in (_v1(), _v2()):
        parsed = parse_bootstrap(canonical_text(bootstrap).encode())
        assert parsed == bootstrap
        assert isinstance(parsed.authority, AuthorityLocator)


# --- the github_ref locator ----------------------------------------------------------------------


def test_a_github_ref_bootstrap_is_a_new_log_of_either_version() -> None:
    for bootstrap in (_v1(PIN), _v2(PIN)):
        raw = canonical_text(bootstrap).encode()
        parsed = parse_bootstrap(raw)
        assert parsed == bootstrap
        assert isinstance(parsed.authority, GitHubRefLocator)
        assert '"kind": "github_ref"' in raw.decode()
    assert log_id_of(_v1(PIN)) != V1_LOG_ID


@pytest.mark.parametrize(
    "repository",
    [
        "lovspor-witness-pins",
        "bartoszkobylinski/",
        "/lovspor-witness-pins",
        "bartoszkobylinski/lovspor-witness-pins/extra",
        "https://github.com/bartoszkobylinski/lovspor-witness-pins",
        "bartoszkobylinski/..",
        "-owner/pins",
    ],
)
def test_a_github_ref_names_exactly_one_owner_and_repository(repository: str) -> None:
    with pytest.raises(ValidationError):
        GitHubRefLocator(repository=repository, ref="refs/heads/witness/anchors")


@pytest.mark.parametrize("ref", ["refs/heads/main", "refs/heads/witness/", "witness/anchors"])
def test_a_github_ref_pins_only_a_witness_ref(ref: str) -> None:
    with pytest.raises(ValidationError):
        GitHubRefLocator(repository="bartoszkobylinski/lovspor-witness-pins", ref=ref)


def test_a_locator_without_its_kind_is_no_locator() -> None:
    raw = canonical_text(_v1()).replace('    "kind": "git_ref",\n', "").encode()

    with pytest.raises(ValidationError):
        parse_bootstrap(raw)


# --- a github_ref log fails closed until its transport exists (M9-2) -----------------------------


@pytest.fixture
def world(tmp_path: Path) -> World:
    return make_world(tmp_path, bootstrap=False)


def _on_github(world: World) -> TrustedLog:
    moved = world.bootstrap.model_copy(
        update={"authority": GitHubRefLocator(repository="bartoszkobylinski/pins", ref=REF)}
    )
    raw = canonical_text(moved).encode()
    return TrustedLog(raw, sign(world.owner, raw, LOG_NAMESPACE), world.root)


def test_a_github_ref_log_is_unsupported_and_never_verified(world: World) -> None:
    log = _on_github(world)

    verdict = world.current(log=log)
    assert verdict.status == "authority_unsupported"
    assert verdict.pinned is None
    with pytest.raises(ForarbeiderRefusedError, match="checkpoint_authority_unsupported"):
        require_current(world.witnessing(log=log))


def test_a_github_ref_log_is_never_bootstrapped_or_advanced(world: World) -> None:
    witnessing = world.witnessing(log=_on_github(world))

    with pytest.raises(ForarbeiderRefusedError, match="checkpoint_authority_unsupported"):
        witness_checkpoint.bootstrap(witnessing, world.signer)
    with pytest.raises(ForarbeiderRefusedError, match="checkpoint_authority_unsupported"):
        witness_checkpoint.advance(witnessing, world.signer, "c" * 64)
    assert [p for p in world.store.location.iterdir() if p.is_dir()] == []
