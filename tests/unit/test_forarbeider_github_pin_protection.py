"""M9-2: the pin protection judgment and the bounded declaration, without I/O (#738; §0.2, §4).

The integrity ruleset forbids deletion, non-fast-forward updates and
non-linear history with **no** bypass actor; the writer ruleset restricts
creations and updates with the witness App as its **only** bypass actor
(owner decision §0.2). Anything else is not the declared protection.
"""

from datetime import timedelta
from typing import Any

import pytest
from pydantic import ValidationError

from lovspor.forarbeider.pin_protection import (
    PIN_PATTERN,
    ReaderView,
    declared,
    reader_rules,
    ruleset_of,
)
from lovspor.forarbeider.version_models import canonical_text
from lovspor.forarbeider.witness_checkpoint_models import (
    AuthorityLocator,
    GitHubRefLocator,
    LogBootstrapV3,
    parse_bootstrap,
)
from tests.unit.forarbeider_github_pin_stub import (
    INTEGRITY_ID,
    PIN_REPO,
    WRITER_ID,
    PinGitHub,
    integrity_ruleset,
    writer_ruleset,
)
from tests.unit.forarbeider_github_pin_support import DECLARED_AT, declaration

NAMES = ("witness-integrity", "witness-writer")


def _judged(integrity: dict[str, Any], writer: dict[str, Any], *more: dict[str, Any]) -> str | None:
    found = [ruleset_of(body) for body in (integrity, writer, *more)]
    assert all(r is not None for r in found)
    return declared(tuple(sorted(r for r in found if r is not None)), declaration())


def test_the_runbook_rulesets_are_exactly_the_declared_protection() -> None:
    assert _judged(integrity_ruleset(), writer_ruleset()) is None


@pytest.mark.parametrize(
    ("actors", "reason"),
    [
        (
            [{"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}],
            "integrity_bypass_not_empty",
        ),
        (
            [{"actor_id": 1_300_101, "actor_type": "Integration", "bypass_mode": "always"}],
            "integrity_bypass_not_empty",
        ),
    ],
)
def test_any_integrity_bypass_actor_is_refused(actors: list[dict[str, Any]], reason: str) -> None:
    integrity = integrity_ruleset() | {"bypass_actors": actors}

    assert _judged(integrity, writer_ruleset()) == reason


@pytest.mark.parametrize(
    "actors",
    [
        [],
        [{"actor_id": 999, "actor_type": "Integration", "bypass_mode": "always"}],
        [{"actor_id": 1_300_101, "actor_type": "Integration", "bypass_mode": "pull_request"}],
        writer_ruleset()["bypass_actors"]
        + [{"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}],
    ],
)
def test_a_writer_bypass_other_than_exactly_the_witness_app_is_refused(
    actors: list[dict[str, Any]],
) -> None:
    writer = writer_ruleset() | {"bypass_actors": actors}

    assert _judged(integrity_ruleset(), writer) == "writer_bypass_not_exactly_the_witness_app"


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"enforcement": "evaluate"}, "ruleset_witness-integrity_not_an_active_branch_ruleset"),
        ({"target": "tag"}, "ruleset_witness-integrity_not_an_active_branch_ruleset"),
        (
            {"conditions": {"ref_name": {"include": ["refs/heads/*"], "exclude": []}}},
            f"ruleset_witness-integrity_not_targeting_{PIN_PATTERN}",
        ),
        ({"rules": [{"type": "deletion"}]}, "integrity_rules_not_the_declared_ones"),
    ],
)
def test_an_integrity_ruleset_that_protects_less_is_refused(
    change: dict[str, Any], reason: str
) -> None:
    assert _judged(integrity_ruleset() | change, writer_ruleset()) == reason


def test_a_writer_that_allows_fetch_and_merge_updates_is_refused() -> None:
    writer = writer_ruleset()
    writer["rules"][1]["parameters"]["update_allows_fetch_and_merge"] = True

    assert _judged(integrity_ruleset(), writer) == "writer_update_allows_fetch_and_merge"


def test_a_third_ruleset_or_a_missing_one_is_not_the_declared_two() -> None:
    third = integrity_ruleset() | {"id": 9_999, "name": "something-else"}
    found = ruleset_of(integrity_ruleset())
    assert found is not None

    assert _judged(integrity_ruleset(), writer_ruleset(), third) == (
        "rulesets_not_exactly_the_declared_two"
    )
    assert declared((found,), declaration()) == "rulesets_not_exactly_the_declared_two"


def test_a_ruleset_body_without_bypass_actors_is_unusable() -> None:
    body = integrity_ruleset()
    del body["bypass_actors"]

    assert ruleset_of(body) is None


# --- the reader's rules --------------------------------------------------------------------------


def _view(github: PinGitHub) -> ReaderView:
    return ReaderView(
        github.get(f"/repos/{PIN_REPO}/rulesets")[1],
        github.get(f"/repos/{PIN_REPO}/rules/branches/witness/anchors")[1],
    )


def test_the_reader_sees_every_rule_of_both_rulesets_on_the_ref() -> None:
    assert reader_rules(_view(PinGitHub()), NAMES, (INTEGRITY_ID, WRITER_ID)) is None
    assert reader_rules(_view(PinGitHub()), NAMES, None) is None


def test_a_reader_that_sees_a_ruleset_twice_or_not_at_all_refuses() -> None:
    twice = PinGitHub()
    twice.rulesets.append(integrity_ruleset() | {"id": 9_103})
    missing = PinGitHub()
    missing.rulesets.pop(1)

    assert reader_rules(_view(twice), NAMES, None) == (
        "reader_sees_no_single_ruleset_witness-integrity"
    )
    assert reader_rules(_view(missing), NAMES, None) == (
        "reader_sees_no_single_ruleset_witness-writer"
    )


def test_a_rule_that_does_not_apply_to_the_ref_refuses() -> None:
    github = PinGitHub()
    github.rulesets[1]["rules"] = [{"type": "creation"}]

    assert reader_rules(_view(github), NAMES, None) == (
        "reader_sees_rules_missing_on_the_ref: update"
    )


# --- the bounded declaration and bootstrap v3 ----------------------------------------------------


def test_a_declaration_is_valid_for_at_most_seven_days() -> None:
    assert declaration(bootstrap_valid_until=DECLARED_AT + timedelta(days=7))
    with pytest.raises(ValidationError, match="at most MAX_DECLARATION_DAYS"):
        declaration(bootstrap_valid_until=DECLARED_AT + timedelta(days=7, seconds=1))
    with pytest.raises(ValidationError, match="at most MAX_DECLARATION_DAYS"):
        declaration(bootstrap_valid_until=DECLARED_AT)


def test_a_declaration_names_two_rulesets_and_no_integrity_bypass() -> None:
    with pytest.raises(ValidationError, match="two rulesets"):
        declaration(writer_ruleset="witness-integrity")
    with pytest.raises(ValidationError):
        declaration(integrity_bypass_actors=(5,))


def _v3(**changes: Any) -> LogBootstrapV3:
    fields: dict[str, Any] = {
        "repository": PIN_REPO,
        "purpose": "github_protection",
        "quarantine_ledger_id": None,
        "expected_protection": declaration(),
        "nonce": "a" * 64,
        "witness_keys": ("SHA256:" + "A" * 43,),
        "authority": GitHubRefLocator(repository=PIN_REPO, ref="refs/heads/witness/protection"),
    }
    return LogBootstrapV3(**(fields | changes))


def test_a_v3_bootstrap_reads_back_as_itself_by_its_version() -> None:
    approved = _v3()

    assert parse_bootstrap(canonical_text(approved).encode()) == approved


def test_only_a_github_pinned_protection_log_carries_a_declaration() -> None:
    local = AuthorityLocator(remote="/srv/pins.git", ref="refs/heads/witness/protection")
    with pytest.raises(ValidationError, match="declares protection"):
        _v3(expected_protection=None)
    with pytest.raises(ValidationError, match="declares protection"):
        _v3(authority=local)
    with pytest.raises(ValidationError, match="declares protection"):
        _v3(purpose="control_plane_anchors")
    assert _v3(purpose="control_plane_anchors", expected_protection=None)


def test_a_declaration_names_the_repository_that_pins_the_log() -> None:
    elsewhere = GitHubRefLocator(repository="bartoszkobylinski/other", ref="refs/heads/witness/p")

    with pytest.raises(ValidationError, match="names the repository that pins the log"):
        _v3(authority=elsewhere)
