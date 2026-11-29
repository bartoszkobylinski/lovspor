"""AR7c-1 test support: GitHub REST responses shaped like the real ones (#1046).

:func:`safe_config` is the §9.7 configuration as GitHub's REST API returns it
to the repository owner, who can write rulesets and so is shown
``bypass_actors``:

- R-integrity: force-push, deletion, linear history and signatures on the
  default branch, with no bypass;
- R-writers: updates, bypassed only by the runner App and the admin role;
- R-tags: no update or deletion of ``refs/tags/forarbeider-attestation-*``,
  with no bypass.

:func:`read_only` strips ``bypass_actors`` the way GitHub does for a reader
without write access. Each test mutates one field of a deep copy; nothing is
a constant pass.
"""

import copy
from datetime import UTC, datetime, timedelta
from typing import Any

from lovspor.forarbeider.github_protection_facts import (
    READER_APP,
    effective_path,
    installation_path,
    installation_repos_path,
    keys_path,
    repo_path,
    ruleset_path,
    rulesets_path,
)
from lovspor.forarbeider.github_protection_models import (
    Actor,
    ApiResponse,
    Observation,
    ProtectionExpectation,
)
from lovspor.forarbeider.github_protection_reader import observe
from lovspor.forarbeider.publication_execution_models import AppIdentity

REPO = "bartoszkobylinski/lovverk-forarbeider"
REPO_ID = 1_051_746_203
APP_ID = 1_204_871
INSTALLATION_ID = 66_120_884
READER_APP_ID = 1_204_990
INTEGRITY, WRITERS, TAGS = 5_811_201, 5_811_202, 5_811_203
OBSERVED = datetime(2026, 11, 29, 12, 0, 0, tzinfo=UTC)
UPDATED = "2026-11-28T09:14:03.000+01:00"
RUNNER = Actor(actor_type="Integration", actor_id=APP_ID)
ADMIN = Actor(actor_type="RepositoryRole", actor_id=5)


def expectation(**update: Any) -> ProtectionExpectation:
    fields: dict[str, Any] = {
        "repository_id": REPO_ID,
        "owner_type": "User",
        "path": "A",
        "runner": AppIdentity(
            app_id=APP_ID, slug="lovspor-forarbeider-publisher", installation_id=INSTALLATION_ID
        ),
        "writers": (RUNNER, ADMIN),
        "reader_app_id": READER_APP_ID,
    }
    return ProtectionExpectation(**(fields | update))


def _ruleset(
    ruleset_id: int,
    name: str,
    target: str,
    include: list[str],
    rules: list[dict[str, Any]],
    bypass: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "id": ruleset_id,
        "name": name,
        "target": target,
        "source_type": "Repository",
        "source": REPO,
        "enforcement": "active",
        "node_id": f"RRS_lACqUmVwb3NpdG9yec4{ruleset_id}",
        "bypass_actors": bypass,
        "current_user_can_bypass": "always",
        "conditions": {"ref_name": {"include": include, "exclude": []}},
        "rules": rules,
        "_links": {"self": {"href": f"https://api.github.com/repos/{REPO}/rulesets/{ruleset_id}"}},
        "created_at": "2026-11-28T09:14:03.000+01:00",
        "updated_at": UPDATED,
    }


def _rulesets() -> list[dict[str, Any]]:
    integrity_rules = [
        {"type": t}
        for t in ("non_fast_forward", "deletion", "required_linear_history", "required_signatures")
    ]
    writer_bypass = [
        {"actor_id": APP_ID, "actor_type": "Integration", "bypass_mode": "always"},
        {"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"},
    ]
    return [
        _ruleset(INTEGRITY, "R-integrity", "branch", ["~DEFAULT_BRANCH"], integrity_rules, []),
        _ruleset(
            WRITERS,
            "R-writers",
            "branch",
            ["~DEFAULT_BRANCH"],
            [{"type": "update", "parameters": {"update_allows_fetch_and_merge": False}}],
            writer_bypass,
        ),
        _ruleset(
            TAGS,
            "R-attestation-tags",
            "tag",
            ["refs/tags/forarbeider-attestation-*"],
            [
                {"type": "update", "parameters": {"update_allows_fetch_and_merge": False}},
                {"type": "deletion"},
                {"type": "non_fast_forward"},
            ],
            [],
        ),
    ]


def effective_rules(rulesets: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What ``GET /rules/branches/main`` reports for the active branch rulesets on main."""
    return [
        {**rule, "ruleset_source_type": "Repository", "ruleset_source": REPO, "ruleset_id": r["id"]}
        for r in rulesets
        if r["target"] == "branch" and r["enforcement"] == "active"
        for rule in r["rules"]
    ]


def _list_entry(ruleset: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "id",
        "name",
        "target",
        "source_type",
        "source",
        "enforcement",
        "node_id",
        "_links",
        "created_at",
        "updated_at",
    )
    return {key: ruleset[key] for key in keys}


def safe_config() -> dict[str, Any]:
    """The §9.7 configuration, as one mutable structure tests change before rendering it."""
    return {
        "repo": {
            "id": REPO_ID,
            "node_id": "R_kgDOPrW9Gw",
            "name": "lovverk-forarbeider",
            "full_name": REPO,
            "private": True,
            "visibility": "private",
            "owner": {"login": "bartoszkobylinski", "id": 31_337_042, "type": "User"},
            "default_branch": "main",
            "archived": False,
        },
        "rulesets": _rulesets(),
        "effective": None,
        "keys": [],
        "reader_app": {
            "id": READER_APP_ID,
            "slug": "lovspor-settings-reader",
            "name": "lovspor settings reader",
        },
        "grant": {
            "token": "ghs_not-a-real-token",
            "expires_at": "2026-11-29T13:00:00Z",
            "permissions": {"administration": "read", "metadata": "read"},
            "repository_selection": "selected",
        },
        "installation": {
            "id": INSTALLATION_ID,
            "app_id": APP_ID,
            "app_slug": "lovspor-forarbeider-publisher",
            "target_type": "User",
            "permissions": {"contents": "write", "metadata": "read"},
            "repository_selection": "selected",
            "suspended_at": None,
            "events": [],
        },
        "installation_repos": {
            "total_count": 1,
            "repository_selection": "selected",
            "repositories": [{"id": REPO_ID, "full_name": REPO}],
        },
        "status": {},
    }


def read_only(config: dict[str, Any]) -> dict[str, Any]:
    """The same configuration as a read-only reader receives it: no ``bypass_actors``."""
    for ruleset in config["rulesets"]:
        ruleset.pop("bypass_actors", None)
        ruleset["current_user_can_bypass"] = "never"
    return config


def responses(
    config: dict[str, Any], exp: ProtectionExpectation | None = None
) -> dict[str, tuple[int, Any]]:
    """Every path the reader asks for, with the status and body GitHub would return."""
    exp = exp or expectation()
    effective = (
        config["effective"]
        if config["effective"] is not None
        else effective_rules(config["rulesets"])
    )
    table: dict[str, tuple[int, Any]] = {
        repo_path(exp): (200, config["repo"]),
        rulesets_path(exp): (200, [_list_entry(r) for r in config["rulesets"]]),
        effective_path(exp): (200, effective),
        keys_path(exp): (200, config["keys"]),
        READER_APP: (200, config["reader_app"]),
        installation_path(exp): (200, config["installation"]),
        installation_repos_path(INSTALLATION_ID): (200, config["installation_repos"]),
    }
    for ruleset in config["rulesets"]:
        table[ruleset_path(exp, ruleset["id"])] = (200, ruleset)
    for path, status in config["status"].items():
        table[path] = (status, {"message": "Not Found", "status": str(status)})
    return table


class Clock:
    """A clock that advances one second per reading, starting just before ``OBSERVED``."""

    def __init__(self, end: datetime = OBSERVED) -> None:
        self.now = end - timedelta(seconds=30)

    def __call__(self) -> datetime:
        self.now += timedelta(seconds=1)
        return self.now


def observation_of(
    config: dict[str, Any], exp: ProtectionExpectation | None = None, end: datetime = OBSERVED
) -> Observation:
    """What the reader records for ``config``: GET by GET, through a fixture transport."""
    exp = exp or expectation()
    table = responses(config, exp)

    def get(path: str) -> tuple[int, Any]:
        return table.get(path, (404, {"message": "Not Found"}))

    return observe(exp, get, config["grant"], Clock(end))


def with_response(observation: Observation, path: str, status: int, body: Any) -> Observation:
    """``observation`` with the response at ``path`` replaced (an adversary editing a recording)."""
    kept = tuple(r for r in observation.responses if r.path != path)
    fetched = observation.observed_at - timedelta(seconds=1)
    return observation.model_copy(
        update={
            "responses": (
                *kept,
                ApiResponse(path=path, status=status, fetched_at=fetched, body=body),
            )
        }
    )


def ruleset(config: dict[str, Any], ruleset_id: int) -> dict[str, Any]:
    return next(r for r in config["rulesets"] if r["id"] == ruleset_id)


def fresh(config: dict[str, Any]) -> dict[str, Any]:
    return copy.deepcopy(config)
