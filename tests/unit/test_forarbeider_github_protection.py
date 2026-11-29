"""AR7c-1: the GitHub protection verifier is independent and fails closed (#1046, #738).

Every case starts from the §9.7 configuration as GitHub's REST API returns it
(``forarbeider_github_protection_support``) and changes one thing. Nothing
writes to GitHub: the reader is driven by a GET-only fixture transport.

**The verdict cannot be ``verified`` today.** GitHub shows ``bypass_actors``
only to a caller with write access to the ruleset. A reader that cannot change
configuration therefore cannot prove who may bypass:

- the owner-shaped configuration passes every other requirement and stays
  ``incomplete``;
- a read-only observation leaves every protection requirement ``unknown``.
"""

from datetime import timedelta
from typing import Any

import pytest

from lovspor.forarbeider.errors import ForarbeiderRefusedError
from lovspor.forarbeider.github_protection import recheck, require_verified, verify
from lovspor.forarbeider.github_protection_facts import (
    READER_APP,
    effective_path,
    keys_path,
    org_rulesets_path,
    repo_path,
    ruleset_path,
    rulesets_path,
)
from lovspor.forarbeider.github_protection_models import (
    REQUIREMENTS,
    Actor,
    ProtectionExpectation,
    ProtectionVerdict,
    Requirement,
    verdict_status,
)
from lovspor.forarbeider.github_protection_reader import observe
from tests.unit.forarbeider_github_protection_support import (
    APP_ID,
    INTEGRITY,
    OBSERVED,
    READER_APP_ID,
    REPO_ID,
    RUNNER,
    TAGS,
    WRITERS,
    Clock,
    effective_rules,
    expectation,
    observation_of,
    read_only,
    responses,
    ruleset,
    safe_config,
    with_response,
)

NOW = OBSERVED + timedelta(seconds=5)
PROTECTIONS = (
    "main_no_force_push",
    "main_no_deletion",
    "main_linear_history",
    "main_signed_commits",
    "main_writers_restricted",
    "tag_no_update",
    "tag_no_deletion",
)


def judged(config: dict[str, Any], exp: ProtectionExpectation | None = None) -> ProtectionVerdict:
    return verify(observation_of(config, exp), exp or expectation(), NOW)


def status(verdict: ProtectionVerdict, name: str) -> tuple[str, tuple[str, ...]]:
    found = next(r for r in verdict.requirements if r.name == name)
    return found.status, found.reasons


def not_passing(verdict: ProtectionVerdict) -> dict[str, str]:
    return {r.name: r.status for r in verdict.requirements if r.status != "pass"}


# --- the honest ceiling ------------------------------------------------------------------------


def test_the_safe_configuration_passes_everything_but_independent_bypass_evidence() -> None:
    verdict = judged(safe_config())

    assert not_passing(verdict) == {"independent_bypass_evidence": "unknown"}
    assert verdict.status == "incomplete"
    assert (verdict.missing, verdict.contradictions) == ((), ())
    assert status(verdict, "tag_no_update")[0] == "pass"
    assert next(r for r in verdict.requirements if r.name == "tag_no_update").rulesets == (TAGS,)
    assert verdict.checked_refs == (
        "refs/heads/main",
        "refs/tags/forarbeider-attestation-<commit>",
    )


def test_a_read_only_reader_cannot_prove_any_protection() -> None:
    verdict = judged(read_only(safe_config()))

    assert verdict.status == "incomplete"
    assert set(PROTECTIONS) <= set(not_passing(verdict))
    assert {not_passing(verdict)[name] for name in PROTECTIONS} == {"unknown"}
    assert "bypass actors not shown" in " ".join(status(verdict, "tag_no_update")[1])
    assert status(verdict, "reader_read_only") == ("pass", ())


def test_the_gate_refuses_the_ceiling_and_never_takes_a_supplied_verdict() -> None:
    with pytest.raises(ForarbeiderRefusedError, match="github_protection_incomplete"):
        require_verified(observation_of(safe_config()), expectation(), NOW)


def test_verified_needs_every_requirement_and_nothing_missing() -> None:
    every = tuple(Requirement(name=name, status="pass") for name in REQUIREMENTS)
    one_unknown = (
        *every[:-1],
        Requirement(name=REQUIREMENTS[-1], status="unknown", reasons=("x",)),
    )

    assert verdict_status(every, (), ()) == "verified"
    assert verdict_status(every, ("a path",), ()) == "incomplete"
    assert verdict_status(every, (), ("changed",)) == "incomplete"
    assert verdict_status(one_unknown, (), ()) == "incomplete"


def test_a_verdict_claiming_more_than_its_requirements_cannot_be_built() -> None:
    honest = judged(safe_config())

    with pytest.raises(ValueError, match="follows from the requirements"):
        ProtectionVerdict.model_validate({**honest.model_dump(), "status": "verified"})
    with pytest.raises(ValueError, match="every requirement"):
        ProtectionVerdict.model_validate(
            {**honest.model_dump(), "requirements": honest.model_dump()["requirements"][1:]}
        )


# --- tag protection -----------------------------------------------------------------------------


@pytest.mark.parametrize("enforcement", ["disabled", "evaluate"])
def test_a_tag_ruleset_that_is_not_active_protects_nothing(enforcement: str) -> None:
    config = safe_config()
    ruleset(config, TAGS)["enforcement"] = enforcement

    verdict = judged(config)

    assert status(verdict, "tag_no_update")[0] == "fail"
    assert status(verdict, "tag_no_deletion")[0] == "fail"
    assert verdict.status == "unsafe"


def test_without_a_tag_ruleset_branch_protection_does_not_protect_tags() -> None:
    config = safe_config()
    config["rulesets"] = [r for r in config["rulesets"] if r["id"] != TAGS]
    ruleset(config, INTEGRITY)["conditions"]["ref_name"]["include"] = [
        "~ALL",
        "refs/tags/forarbeider-attestation-*",
    ]

    verdict = judged(config)

    assert status(verdict, "tag_no_update") == (
        "fail",
        ("no active update rule covers refs/tags/forarbeider-attestation-",),
    )
    assert status(verdict, "main_no_force_push")[0] == "pass"
    assert verdict.status == "unsafe"


def test_a_branch_ruleset_naming_the_tag_pattern_still_does_not_protect_tags() -> None:
    config = safe_config()
    disguised = {**ruleset(config, TAGS), "target": "branch", "name": "tags, as a branch rule"}
    config["rulesets"] = [r for r in config["rulesets"] if r["id"] != TAGS] + [disguised]

    verdict = judged(config)

    assert status(verdict, "tag_no_update")[0] == "fail"
    assert status(verdict, "tag_no_deletion")[0] == "fail"


@pytest.mark.parametrize("rule", ["update", "deletion"])
def test_a_tag_ruleset_missing_a_rule_lets_tags_move_or_vanish(rule: str) -> None:
    config = safe_config()
    tags = ruleset(config, TAGS)
    tags["rules"] = [r for r in tags["rules"] if r["type"] != rule]

    verdict = judged(config)

    assert (
        status(verdict, {"update": "tag_no_update", "deletion": "tag_no_deletion"}[rule])[0]
        == "fail"
    )


@pytest.mark.parametrize(
    "include",
    [
        ["refs/tags/release-*"],
        ["refs/tags/forarbeider-*-attestation"],
        ["refs/tags/forarbeider-attestation-?*"],
        ["forarbeider-attestation-*"],
        ["refs/tags/*/forarbeider-attestation-*"],
        ["~ALL"],
        ["~DEFAULT_BRANCH"],
        ["refs/tags/forarbeider-attestation-0*"],
        ["refs/*"],
        ["refs/t*"],
    ],
)
def test_a_pattern_that_does_not_provably_cover_every_attestation_tag_fails(
    include: list[str],
) -> None:
    config = safe_config()
    ruleset(config, TAGS)["conditions"]["ref_name"]["include"] = include

    assert status(judged(config), "tag_no_update")[0] == "fail"


@pytest.mark.parametrize(
    "exclude",
    [
        ["refs/tags/forarbeider-attestation-0000000000000000000000000000000000000000"],
        ["refs/tags/forarbeider-*"],
        ["refs/tags/*"],
        ["~ALL"],
    ],
)
def test_an_exclude_that_may_reach_an_attestation_tag_fails(exclude: list[str]) -> None:
    config = safe_config()
    ruleset(config, TAGS)["conditions"]["ref_name"]["exclude"] = exclude

    assert status(judged(config), "tag_no_update")[0] == "fail"


@pytest.mark.parametrize(
    "include",
    [
        ["refs/tags/forarbeider-attestation-*"],
        ["refs/tags/**"],
        ["refs/tags/*"],
        ["refs/tags/forarbeider-*"],
    ],
)
def test_a_trailing_wildcard_over_the_attestation_prefix_covers_the_family(
    include: list[str],
) -> None:
    config = safe_config()
    ruleset(config, TAGS)["conditions"]["ref_name"]["include"] = include
    ruleset(config, TAGS)["conditions"]["ref_name"]["exclude"] = [
        "refs/tags/release-*",
        "refs/tags/v1.0",
    ]

    assert status(judged(config), "tag_no_update")[0] == "pass"


def test_a_creation_rule_that_blocks_the_runner_breaks_attestation() -> None:
    config = safe_config()
    ruleset(config, TAGS)["rules"].append({"type": "creation"})

    assert status(judged(config), "tag_runner_can_create") == (
        "fail",
        ("a creation rule blocks the publisher",),
    )


# --- main ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("rule", "requirement"),
    [
        ("non_fast_forward", "main_no_force_push"),
        ("deletion", "main_no_deletion"),
        ("required_linear_history", "main_linear_history"),
        ("required_signatures", "main_signed_commits"),
    ],
)
def test_main_without_an_integrity_rule_is_unsafe(rule: str, requirement: str) -> None:
    config = safe_config()
    integrity = ruleset(config, INTEGRITY)
    integrity["rules"] = [r for r in integrity["rules"] if r["type"] != rule]

    verdict = judged(config)

    assert status(verdict, requirement)[0] == "fail"
    assert verdict.status == "unsafe"


@pytest.mark.parametrize("mode", ["always", "exempt", "pull_request"])
def test_the_runner_app_on_the_integrity_bypass_list_is_unsafe(mode: str) -> None:
    config = safe_config()
    ruleset(config, INTEGRITY)["bypass_actors"] = [
        {"actor_id": APP_ID, "actor_type": "Integration", "bypass_mode": mode}
    ]

    verdict = judged(config)

    assert status(verdict, "main_no_force_push") == (
        "fail",
        (f"bypass actor Integration:{APP_ID}",),
    )
    assert verdict.status == "unsafe"


def test_even_the_admin_role_may_not_bypass_integrity_or_tags() -> None:
    config = safe_config()
    admin = [{"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}]
    ruleset(config, INTEGRITY)["bypass_actors"] = admin
    ruleset(config, TAGS)["bypass_actors"] = admin

    verdict = judged(config)

    assert status(verdict, "main_no_deletion")[0] == "fail"
    assert status(verdict, "tag_no_deletion")[0] == "fail"


def test_a_bypassed_ruleset_is_harmless_beside_one_without_bypass() -> None:
    config = safe_config()
    second = {**ruleset(config, TAGS), "id": 5_811_299, "name": "loose tags"}
    second["bypass_actors"] = [
        {"actor_id": APP_ID, "actor_type": "Integration", "bypass_mode": "always"}
    ]
    config["rulesets"].append(second)

    verdict = judged(config)

    assert status(verdict, "tag_no_update")[0] == "pass"
    assert next(r for r in verdict.requirements if r.name == "tag_no_update").rulesets == (TAGS,)


@pytest.mark.parametrize(
    "actor",
    [
        {"actor_id": 42, "actor_type": "User", "bypass_mode": "always"},
        {"actor_id": 2_000_001, "actor_type": "Integration", "bypass_mode": "always"},
        {"actor_id": 4, "actor_type": "RepositoryRole", "bypass_mode": "pull_request"},
    ],
)
def test_an_unexpected_writer_on_main_is_unsafe(actor: dict[str, Any]) -> None:
    config = safe_config()
    ruleset(config, WRITERS)["bypass_actors"].append(actor)

    reasons = status(judged(config), "main_writers_restricted")

    assert reasons == ("fail", (f"unexpected writer {actor['actor_type']}:{actor['actor_id']}",))


def test_main_without_an_update_rule_lets_anyone_with_write_push() -> None:
    config = safe_config()
    config["rulesets"] = [r for r in config["rulesets"] if r["id"] != WRITERS]

    assert status(judged(config), "main_writers_restricted") == (
        "fail",
        ("updates to main are not restricted",),
    )


def test_the_runner_must_bypass_updates_with_mode_always() -> None:
    config = safe_config()
    ruleset(config, WRITERS)["bypass_actors"][0]["bypass_mode"] = "pull_request"

    assert status(judged(config), "main_writers_restricted") == (
        "fail",
        ("the publisher cannot update main",),
    )


def test_a_default_branch_other_than_main_is_not_main() -> None:
    config = safe_config()
    config["repo"]["default_branch"] = "trunk"

    verdict = judged(config)

    assert status(verdict, "repository_identity")[0] == "fail"
    assert status(verdict, "main_no_force_push")[0] != "pass"
    assert verdict.status == "unsafe"


def test_effective_rules_that_disagree_with_the_rulesets_leave_main_unproven() -> None:
    config = safe_config()
    config["effective"] = [
        rule for rule in observation_effective(config) if rule["type"] != "deletion"
    ]

    verdict = judged(config)

    assert status(verdict, "main_effective_rules_agree") == (
        "unknown",
        (f"computed and effective differ on {INTEGRITY}:deletion",),
    )
    assert status(verdict, "main_no_deletion")[0] == "unknown"


def observation_effective(config: dict[str, Any]) -> list[dict[str, Any]]:
    return effective_rules(config["rulesets"])


def test_an_effective_rule_from_an_unlisted_ruleset_contradicts() -> None:
    config = safe_config()
    config["effective"] = [
        *observation_effective(config),
        {
            "type": "deletion",
            "ruleset_source_type": "Repository",
            "ruleset_source": "x/y",
            "ruleset_id": 99,
        },
    ]

    verdict = judged(config)

    assert "effective rule from unlisted ruleset 99" in verdict.contradictions
    assert verdict.status == "incomplete"


# --- organization rules -------------------------------------------------------------------------


def _org(config: dict[str, Any]) -> tuple[dict[str, Any], ProtectionExpectation]:
    config["repo"]["owner"]["type"] = "Organization"
    return config, expectation(owner_type="Organization")


def test_inaccessible_organization_rules_are_incomplete() -> None:
    config, exp = _org(safe_config())
    config["status"][org_rulesets_path(exp)] = 403

    verdict = judged(config, exp)

    assert status(verdict, "observation_complete")[0] == "unknown"
    assert any("orgs/bartoszkobylinski/rulesets" in m for m in verdict.missing)
    assert verdict.status == "incomplete"


def test_an_organization_rule_with_an_unprovable_repository_scope_does_not_protect() -> None:
    config, exp = _org(safe_config())
    tags = ruleset(config, TAGS)
    tags.update({"source_type": "Organization", "source": "bartoszkobylinski"})
    tags["conditions"]["repository_name"] = {"include": ["~ALL"], "exclude": []}
    tags["conditions"]["repository_property"] = {
        "include": [{"name": "tier", "property_values": ["release"]}]
    }
    config["status"][org_rulesets_path(exp)] = 200

    assert status(judged(config, exp), "tag_no_update")[0] == "fail"


def test_an_organization_rule_with_bypass_does_not_cancel_a_repository_rule_without() -> None:
    config, exp = _org(safe_config())
    loose = {
        **ruleset(config, TAGS),
        "id": 9_100_001,
        "source_type": "Organization",
        "source": "bartoszkobylinski",
    }
    loose["conditions"] = {
        **loose["conditions"],
        "repository_name": {"include": ["~ALL"], "exclude": []},
    }
    loose["bypass_actors"] = [
        {"actor_id": APP_ID, "actor_type": "Integration", "bypass_mode": "always"}
    ]
    config["rulesets"].append(loose)

    verdict = judged(config, exp)

    assert status(verdict, "tag_no_update")[0] == "pass"


def test_a_user_owned_repository_never_counts_an_organization_ruleset() -> None:
    config = safe_config()
    ruleset(config, TAGS).update({"source_type": "Organization", "source": "bartoszkobylinski"})

    assert status(judged(config), "tag_no_update")[0] == "fail"


# --- identity, readers and credentials ----------------------------------------------------------


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("id", REPO_ID + 1),
        ("full_name", "bartoszkobylinski/lovverk-forarbeider-old"),
        ("archived", True),
    ],
)
def test_another_repository_is_unsafe(field: str, value: object) -> None:
    config = safe_config()
    config["repo"][field] = value

    verdict = judged(config)

    assert status(verdict, "repository_identity")[0] == "fail"
    assert verdict.status == "unsafe"


def test_a_ruleset_from_another_repository_never_counts() -> None:
    config = safe_config()
    ruleset(config, TAGS)["source"] = "bartoszkobylinski/lovverk"

    assert status(judged(config), "tag_no_update")[0] == "fail"


@pytest.mark.parametrize(
    "permission",
    [("administration", "write"), ("contents", "write"), ("organization_administration", "admin")],
)
def test_a_reader_that_can_change_settings_is_unsafe(permission: tuple[str, str]) -> None:
    config = safe_config()
    config["grant"]["permissions"][permission[0]] = permission[1]

    verdict = judged(config)

    assert status(verdict, "reader_read_only") == (
        "fail",
        (f"reader token can {permission[1]} {permission[0]}",),
    )
    assert verdict.status == "unsafe"


def test_the_observation_must_come_from_the_reviewed_reader_app() -> None:
    config = safe_config()
    config["reader_app"]["id"] = APP_ID

    assert status(judged(config), "reader_read_only")[0] == "fail"


def test_the_reader_app_can_never_be_the_runner() -> None:
    with pytest.raises(ValueError, match="never the runner"):
        expectation(reader_app_id=APP_ID)


def test_the_recorded_grant_never_holds_the_token() -> None:
    observed = observation_of(safe_config())

    grant = next(r for r in observed.responses if r.path == "reader_grant")
    assert "token" not in grant.body
    assert "ghs_" not in observed.model_dump_json()


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("app_id", APP_ID + 1),
        ("app_slug", "someone-else"),
        ("permissions", {"contents": "write", "metadata": "read", "administration": "write"}),
        ("permissions", {"contents": "write", "metadata": "read", "workflows": "write"}),
        ("repository_selection", "all"),
        ("suspended_at", "2026-11-29T11:00:00Z"),
    ],
)
def test_a_runner_installation_other_than_the_pinned_one_is_unsafe(
    field: str, value: object
) -> None:
    config = safe_config()
    config["installation"][field] = value

    assert status(judged(config), "runner_identity")[0] == "fail"


def test_a_runner_installed_on_a_second_repository_is_unsafe() -> None:
    config = safe_config()
    config["installation_repos"]["total_count"] = 2
    config["installation_repos"]["repositories"].append(
        {"id": 1, "full_name": "bartoszkobylinski/lovverk"}
    )

    assert status(judged(config), "runner_identity")[0] == "fail"


def test_a_write_deploy_key_or_a_deploy_key_bypass_is_unsafe_on_path_a() -> None:
    keyed, bypassed = safe_config(), safe_config()
    keyed["keys"] = [
        {"id": 7, "key": "ssh-ed25519 AAAA", "title": "ci", "read_only": False, "verified": True}
    ]
    ruleset(bypassed, WRITERS)["bypass_actors"].append(
        {"actor_id": None, "actor_type": "DeployKey", "bypass_mode": "always"}
    )

    assert status(judged(keyed), "deploy_keys") == ("fail", ("1 write deploy keys [7]",))
    assert status(judged(bypassed), "deploy_keys") == (
        "fail",
        (f"ruleset {WRITERS} lets every deploy key bypass",),
    )


def test_a_read_only_deploy_key_is_harmless() -> None:
    config = safe_config()
    config["keys"] = [{"id": 8, "key": "ssh-ed25519 AAAA", "title": "mirror", "read_only": True}]

    assert status(judged(config), "deploy_keys") == ("pass", ())


def test_path_b_identity_is_out_of_scope_and_never_passes() -> None:
    exp = expectation(
        path="B",
        runner=None,
        writers=(
            Actor(actor_type="User", actor_id=42),
            Actor(actor_type="RepositoryRole", actor_id=5),
        ),
    )

    assert status(judged(safe_config(), exp), "runner_identity")[0] == "unknown"


# --- missing, partial and stale evidence ---------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        repo_path,
        rulesets_path,
        effective_path,
        keys_path,
        lambda _: READER_APP,
    ],
)
def test_a_missing_response_is_never_verified(path: Any) -> None:
    config = safe_config()
    config["status"][path(expectation())] = 403

    verdict = judged(config)

    assert status(verdict, "observation_complete")[0] == "unknown"
    assert verdict.status != "verified"


def test_an_unreadable_ruleset_leaves_what_it_might_govern_unknown() -> None:
    config = safe_config()
    config["status"][ruleset_path(expectation(), TAGS)] = 404

    verdict = judged(config)

    assert status(verdict, "tag_no_update")[0] == "unknown"
    assert status(verdict, "main_no_force_push")[0] == "pass"


def test_a_ruleset_without_its_rules_is_missing_evidence() -> None:
    config = safe_config()
    del ruleset(config, TAGS)["rules"]

    verdict = judged(config)

    assert f"ruleset {TAGS}: rules or conditions" in verdict.missing


def test_an_effective_rule_without_a_ruleset_id_is_missing_evidence() -> None:
    config = safe_config()
    config["effective"] = [
        {k: v for k, v in r.items() if k != "ruleset_id"} for r in observation_effective(config)
    ]

    verdict = judged(config)

    assert "an effective rule without its ruleset_id" in verdict.missing
    assert verdict.status == "incomplete"


def test_a_full_page_of_rulesets_means_a_second_page_went_unread() -> None:
    config = safe_config()
    template = ruleset(config, TAGS)
    config["rulesets"] += [
        {**template, "id": 7_000_000 + i, "enforcement": "disabled"} for i in range(97)
    ]

    verdict = judged(config)

    assert any("page 2 unread" in m for m in verdict.missing)
    assert verdict.status != "verified"


def test_a_stale_observation_is_never_verified() -> None:
    late = OBSERVED + timedelta(seconds=121)

    observed = observation_of(safe_config())

    verdict = verify(observed, expectation(), late)

    assert status(verdict, "observation_fresh")[0] == "unknown"
    assert verdict.valid_until == observed.observed_at + timedelta(seconds=120)


def test_a_ruleset_updated_after_the_observation_is_not_trusted() -> None:
    config = safe_config()
    ruleset(config, TAGS)["updated_at"] = "2026-11-29T12:00:30Z"

    assert status(judged(config), "observation_fresh")[0] == "unknown"


def test_a_ruleset_that_changed_between_list_and_detail_contradicts() -> None:
    config = safe_config()
    observed = observation_of(config)
    changed = {
        **ruleset(config, TAGS),
        "updated_at": "2026-11-29T11:59:59Z",
        "enforcement": "disabled",
    }

    verdict = verify(
        with_response(observed, ruleset_path(expectation(), TAGS), 200, changed), expectation(), NOW
    )

    assert any(c.startswith(f"ruleset {TAGS}:") for c in verdict.contradictions)
    assert status(verdict, "tag_no_update")[0] == "fail"


def test_a_check_before_a_ruleset_change_never_vouches_for_after_it() -> None:
    before = judged(safe_config())
    weakened = safe_config()
    ruleset(weakened, TAGS)["bypass_actors"] = [
        {"actor_id": APP_ID, "actor_type": "Integration", "bypass_mode": "always"}
    ]
    ruleset(weakened, TAGS)["updated_at"] = "2026-11-29T12:01:00Z"
    later = OBSERVED + timedelta(seconds=90)

    again = recheck(
        before, observation_of(weakened, end=later), expectation(), later + timedelta(seconds=5)
    )

    assert again.configuration_sha256 != before.configuration_sha256
    assert f"configuration changed since {before.observed_at.isoformat()}" in again.contradictions
    assert again.status == "unsafe"


def test_an_unchanged_recheck_adds_no_contradiction_but_an_older_one_does() -> None:
    before = judged(safe_config())
    later = OBSERVED + timedelta(seconds=60)

    same = recheck(before, observation_of(safe_config(), end=later), expectation(), later)
    replayed = recheck(before, observation_of(safe_config()), expectation(), NOW)

    assert same.configuration_sha256 == before.configuration_sha256
    assert same.contradictions == ()
    assert replayed.contradictions == (
        f"not a newer observation than {before.observed_at.isoformat()}",
    )


def test_the_configuration_digest_ignores_what_differs_per_reader_only() -> None:
    owner = safe_config()
    other = safe_config()
    for r in other["rulesets"]:
        r["current_user_can_bypass"] = "never"
        r["node_id"] = "different"

    assert judged(owner).configuration_sha256 == judged(other).configuration_sha256


# --- the reader ---------------------------------------------------------------------------------


def test_the_reader_asks_only_for_what_the_verifier_needs() -> None:
    asked: list[str] = []
    table = responses(safe_config())

    def get(path: str) -> tuple[int, Any]:
        asked.append(path)
        return table[path]

    observed = observe(expectation(), get, safe_config()["grant"], Clock())

    assert sorted(asked) == sorted(table)
    assert [r.path for r in observed.responses][-1] == "reader_grant"
    assert observed.observed_at >= max(r.fetched_at for r in observed.responses)


def test_an_injected_extra_response_is_ignored() -> None:
    observed = with_response(
        observation_of(read_only(safe_config())),
        "/repos/bartoszkobylinski/lovverk-forarbeider/rulesets/1?verdict=verified",
        200,
        {"id": 1, "bypass_actors": [], "verdict": "verified"},
    )

    verdict = verify(observed, expectation(), NOW)

    assert {r.ruleset_id for r in verdict.rulesets} == {INTEGRITY, WRITERS, TAGS}
    assert verdict.status == "incomplete"


def test_the_expectation_pins_the_runner_as_a_writer_on_path_a() -> None:
    with pytest.raises(ValueError, match="runner App is a writer"):
        expectation(writers=(Actor(actor_type="RepositoryRole", actor_id=5),))
    assert RUNNER in expectation().writers
    assert expectation().reader_app_id == READER_APP_ID
