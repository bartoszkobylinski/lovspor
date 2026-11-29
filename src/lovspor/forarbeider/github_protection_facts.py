"""AR7c-1: the facts one observation establishes, parsed by the verifier itself (#1046).

:func:`facts_of` reads the raw responses of an
:class:`~lovspor.forarbeider.github_protection_models.Observation`. It never
trusts a summary, only response bodies, and records:

- what is **missing**: a response absent, not ``200``, or without a field the
  verifier needs;
- what **contradicts**: a ruleset whose list entry and detail disagree, a
  response from another repository, a rule from an unknown ruleset.

A response the verifier did not ask for is ignored. It is never evidence.
"""

import json
from dataclasses import dataclass, field
from datetime import datetime
from hashlib import sha256
from typing import Any, Final

from lovspor.forarbeider.github_protection_models import (
    Actor,
    Observation,
    ProtectionExpectation,
    RulesetSummary,
)

PAGE: Final = 100
OK: Final = 200
#: Fields GitHub returns that say nothing about enforcement, and differ per reader.
VOLATILE: Final = frozenset({"_links", "node_id", "current_user_can_bypass"})


def repo_path(expectation: ProtectionExpectation) -> str:
    return f"/repos/{expectation.repository}"


def rulesets_path(expectation: ProtectionExpectation) -> str:
    return f"{repo_path(expectation)}/rulesets?includes_parents=true&per_page={PAGE}"


def ruleset_path(expectation: ProtectionExpectation, ruleset_id: int) -> str:
    return f"{repo_path(expectation)}/rulesets/{ruleset_id}?includes_parents=true"


def effective_path(expectation: ProtectionExpectation) -> str:
    return f"{repo_path(expectation)}/rules/branches/{expectation.branch}"


def keys_path(expectation: ProtectionExpectation) -> str:
    return f"{repo_path(expectation)}/keys?per_page={PAGE}"


def installation_path(expectation: ProtectionExpectation) -> str:
    return f"{repo_path(expectation)}/installation"


def installation_repos_path(installation_id: int) -> str:
    return f"/user/installations/{installation_id}/repositories?per_page={PAGE}"


def org_rulesets_path(expectation: ProtectionExpectation) -> str:
    return f"/orgs/{expectation.repository.split('/')[0]}/rulesets?per_page={PAGE}"


READER_APP: Final = "/app"
READER_GRANT: Final = "reader_grant"


@dataclass
class Facts:
    """What the verifier could read from one observation, and what it could not."""

    expectation: ProtectionExpectation
    observation: Observation
    repo: dict[str, Any] | None = None
    rulesets: list[dict[str, Any]] = field(default_factory=list)
    unreadable: list[int] = field(default_factory=list)
    effective: list[dict[str, Any]] | None = None
    keys: list[dict[str, Any]] | None = None
    installation: dict[str, Any] | None = None
    installation_repos: dict[str, Any] | None = None
    reader_app: dict[str, Any] | None = None
    reader_grant: dict[str, Any] | None = None
    missing: list[str] = field(default_factory=list)
    contradictions: list[str] = field(default_factory=list)
    listed: bool = False

    @property
    def gaps(self) -> list[str]:
        """Why the set of rulesets may be incomplete: no list, or details that could not be read."""
        unlisted = [] if self.listed else ["ruleset list not read"]
        return unlisted + [f"ruleset {i} not readable" for i in self.unreadable]

    def body(self, path: str, kind: type) -> Any:
        """The JSON body read at ``path``, when it is a ``200`` of ``kind``; else missing."""
        found = [r for r in self.observation.responses if r.path == path]
        if not found or found[0].status != OK or not isinstance(found[0].body, kind):
            status = found[0].status if found else "absent"
            self.missing.append(f"{path} ({status})")
            return None
        return found[0].body


def facts_of(observation: Observation, expectation: ProtectionExpectation) -> Facts:
    facts = Facts(expectation, observation)
    facts.repo = facts.body(repo_path(expectation), dict)
    _read_rulesets(facts)
    facts.effective = facts.body(effective_path(expectation), list)
    facts.keys = _page(facts, keys_path(expectation))
    facts.reader_app = facts.body(READER_APP, dict)
    facts.reader_grant = facts.body(READER_GRANT, dict)
    if expectation.runner is not None:
        facts.installation = facts.body(installation_path(expectation), dict)
        repos = installation_repos_path(expectation.runner.installation_id)
        facts.installation_repos = facts.body(repos, dict)
    if expectation.owner_type == "Organization":
        _page(facts, org_rulesets_path(expectation))
    _check_effective(facts)
    return facts


def _page(facts: Facts, path: str) -> list[dict[str, Any]] | None:
    """One page of a list; a full page means a second one went unread."""
    items: list[dict[str, Any]] | None = facts.body(path, list)
    if items is not None and len(items) >= PAGE:
        facts.missing.append(f"{path} (page 2 unread)")
        return None
    return items


def _read_rulesets(facts: Facts) -> None:
    listed = _page(facts, rulesets_path(facts.expectation))
    facts.listed = listed is not None
    for entry in listed or []:
        ruleset_id = entry.get("id") if isinstance(entry, dict) else None
        if not isinstance(ruleset_id, int):
            facts.missing.append("a ruleset list entry without an id")
            continue
        detail = facts.body(ruleset_path(facts.expectation, ruleset_id), dict)
        if detail is None:
            facts.unreadable.append(ruleset_id)
        elif _agrees(facts, entry, detail):
            facts.rulesets.append(detail)


def _agrees(facts: Facts, entry: dict[str, Any], detail: dict[str, Any]) -> bool:
    """A detail is used only when it is the listed ruleset, unchanged since it was listed."""
    for key in ("id", "name", "target", "source_type", "source", "enforcement", "updated_at"):
        if entry.get(key) != detail.get(key):
            facts.contradictions.append(f"ruleset {entry.get('id')}: {key} changed while read")
            return False
    if not isinstance(detail.get("rules"), list) or not isinstance(detail.get("conditions"), dict):
        facts.missing.append(f"ruleset {detail['id']}: rules or conditions")
        return False
    return True


def _check_effective(facts: Facts) -> None:
    known = {ruleset["id"] for ruleset in facts.rulesets} | set(facts.unreadable)
    for rule in facts.effective or []:
        ruleset_id = rule.get("ruleset_id") if isinstance(rule, dict) else None
        if not isinstance(ruleset_id, int):
            facts.missing.append("an effective rule without its ruleset_id")
        elif ruleset_id not in known:
            facts.contradictions.append(f"effective rule from unlisted ruleset {ruleset_id}")


def bypass_of(ruleset: dict[str, Any]) -> tuple[tuple[Actor, str], ...] | None:
    """The bypass actors with their mode; ``None`` when GitHub did not show them."""
    raw = ruleset.get("bypass_actors")
    if not isinstance(raw, list):
        return None
    try:
        return tuple(
            (
                Actor(actor_type=a["actor_type"], actor_id=a.get("actor_id")),
                a.get("bypass_mode", "always"),
            )
            for a in raw
        )
    except (KeyError, TypeError, ValueError):
        return None


def summary(ruleset: dict[str, Any]) -> RulesetSummary:
    bypass = bypass_of(ruleset)
    return RulesetSummary(
        ruleset_id=ruleset["id"],
        name=str(ruleset.get("name")),
        target=str(ruleset.get("target")),
        source_type=str(ruleset.get("source_type")),
        source=str(ruleset.get("source")),
        enforcement=str(ruleset.get("enforcement")),
        bypass_actors=None if bypass is None else tuple(actor for actor, _ in bypass),
        rule_types=tuple(str(r.get("type")) for r in ruleset["rules"] if isinstance(r, dict)),
    )


def _strip(value: Any, drop: frozenset[str] = VOLATILE) -> Any:
    if isinstance(value, dict):
        return {k: _strip(v, drop) for k, v in sorted(value.items()) if k not in drop}
    if isinstance(value, list):
        return [_strip(item, drop) for item in value]
    return value


#: What a reader without write access is not shown, besides the volatile fields.
BYPASS_FIELDS: Final = VOLATILE | {"bypass_actors"}


def configuration_sha256(facts: Facts) -> str:
    """The digest of everything enforcement depends on, as observed; volatile fields dropped."""
    normalized = {
        "repo": facts.repo,
        "rulesets": sorted(facts.rulesets, key=lambda ruleset: ruleset["id"]),
        "unreadable": sorted(facts.unreadable),
        "effective": facts.effective,
        "keys": facts.keys,
        "installation": facts.installation,
        "installation_repos": facts.installation_repos,
    }
    text = json.dumps(_strip(normalized), sort_keys=True, separators=(",", ":"))
    return sha256(text.encode()).hexdigest()


def instant(value: Any) -> datetime | None:
    """A GitHub timestamp, or ``None`` when it is not one."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def rules_sha256(facts: Facts) -> str:
    """The digest of the rulesets and effective rules as any reader is shown them.

    Bypass lists and volatile fields are left out, so an owner-signed
    observation and a later read-only one of an unchanged configuration agree.
    """
    normalized = {
        "rulesets": sorted(facts.rulesets, key=lambda ruleset: ruleset["id"]),
        "unreadable": sorted(facts.unreadable),
        "effective": facts.effective,
    }
    text = json.dumps(_strip(normalized, BYPASS_FIELDS), sort_keys=True, separators=(",", ":"))
    return sha256(text.encode()).hexdigest()
