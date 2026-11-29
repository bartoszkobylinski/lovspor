"""AR7c-1: each protection requirement, judged from the parsed facts (#1046).

**The rules model.** GitHub applies every active ruleset whose conditions match
a ref, and aggregates them: a ref is as restricted as the strictest of them. A
bypass in one ruleset never lifts another ruleset's rule. So:

- an operation on a ref is **forbidden for everyone** when at least one
  *active* ruleset of the right target type provably covers the ref, carries
  the rule, and lists **no bypass actor at all**. That is the R-integrity
  contract of §9.7, and the one for attestation tags;
- who can **update** ``main``: GitHub does not document whether a bypass in
  one ruleset escapes another, so every actor listed on any covering
  ``update`` ruleset is assumed able to write. That set must be within the
  reviewed writers. The publisher (on path A, the runner App) must be listed
  with mode ``always`` (the default when GitHub omits the mode) on every one
  of them.

Per ruleset:

- an ``evaluate`` or ``disabled`` ruleset protects nothing;
- a ruleset whose coverage cannot be proven protects nothing;
- a ruleset whose bypass list GitHub did not show leaves its requirement
  ``unknown``, unless another ruleset already proves it.

Branch rules never count for tags, and tag rules never count for ``main``. For
``main``, a ruleset counts only when GitHub's effective rules for the branch
report its rule too.
"""

from collections.abc import Callable
from typing import Any

from lovspor.forarbeider.github_protection_facts import Facts, bypass_of
from lovspor.forarbeider.github_protection_models import (
    Actor,
    Requirement,
    RequirementName,
)
from lovspor.forarbeider.github_protection_refs import (
    Target,
    branch_target,
    covers,
    covers_repository,
    tag_target,
)

RUNNER_PERMISSIONS = {"contents": "write", "metadata": "read"}


def _pass(name: RequirementName, rulesets: tuple[int, ...] = ()) -> Requirement:
    return Requirement(name=name, status="pass", rulesets=rulesets)


def _not(name: RequirementName, status: str, *reasons: str) -> Requirement:
    return Requirement(name=name, status=status, reasons=reasons)  # type: ignore[arg-type]


def main_ref(facts: Facts) -> Target:
    return branch_target(facts.expectation.branch)


def tags(facts: Facts) -> Target:
    return tag_target(facts.expectation.tag_prefix)


def _default_branch(facts: Facts) -> str | None:
    branch = (facts.repo or {}).get("default_branch")
    return branch if isinstance(branch, str) else None


def applies(facts: Facts, ruleset: dict[str, Any], target: Target) -> bool:
    """Whether ``ruleset`` is active and provably reaches every ref of ``target``."""
    kind = "tag" if target.family else "branch"
    if ruleset.get("enforcement") != "active" or ruleset.get("target") != kind:
        return False
    if not _from_here(facts, ruleset):
        return False
    return covers(ruleset.get("conditions"), target, _default_branch(facts))


def _from_here(facts: Facts, ruleset: dict[str, Any]) -> bool:
    expectation = facts.expectation
    if ruleset.get("source_type") == "Repository":
        return ruleset.get("source") == expectation.repository
    if ruleset.get("source_type") != "Organization" or expectation.owner_type != "Organization":
        return False
    name = expectation.repository.split("/")[1]
    return covers_repository(ruleset.get("conditions"), name, expectation.repository_id)


def _rule(ruleset: dict[str, Any], rule_type: str) -> bool:
    for rule in ruleset["rules"]:
        if isinstance(rule, dict) and rule.get("type") == rule_type:
            parameters = rule.get("parameters") or {}
            return not (rule_type == "update" and parameters.get("update_allows_fetch_and_merge"))
    return False


def _effective(facts: Facts, ruleset_id: int, rule_type: str) -> bool:
    return any(
        isinstance(rule, dict)
        and (rule.get("ruleset_id"), rule.get("type")) == (ruleset_id, rule_type)
        for rule in facts.effective or []
    )


def forbidden(facts: Facts, name: RequirementName, rule_type: str, target: Target) -> Requirement:
    """Pass when one covering active ruleset carries the rule with no bypass actor at all."""
    candidates = [r for r in facts.rulesets if applies(facts, r, target) and _rule(r, rule_type)]
    proving = [r["id"] for r in candidates if bypass_of(r) == ()]
    if not target.family:
        proving = [i for i in proving if _effective(facts, i, rule_type)]
    if proving:
        return _pass(name, tuple(proving))
    if any(bypass_of(r) is None for r in candidates) or facts.gaps or candidates:
        return _unknown_or_bypassed(facts, name, candidates, target)
    return _not(name, "fail", f"no active {rule_type} rule covers {target.prefix}")


def _unknown_or_bypassed(
    facts: Facts, name: RequirementName, candidates: list[dict[str, Any]], target: Target
) -> Requirement:
    bypassed = [r for r in candidates if bypass_of(r)]
    if bypassed and not facts.gaps and all(bypass_of(r) is not None for r in candidates):
        actors = sorted(
            {f"{a.actor_type}:{a.actor_id}" for r in bypassed for a, _ in bypass_of(r) or ()}
        )
        return _not(name, "fail", *(f"bypass actor {actor}" for actor in actors))
    reasons = list(facts.gaps)
    reasons += [
        f"ruleset {r['id']}: bypass actors not shown" for r in candidates if bypass_of(r) is None
    ]
    if not target.family and not reasons:
        reasons = [f"ruleset {r['id']} not in the effective rules" for r in candidates]
    return _not(name, "unknown", *reasons)


def publishers(facts: Facts) -> frozenset[Actor]:
    """The writers that publish (the App or machine identity), not the admin role."""
    return frozenset(
        actor
        for actor in facts.expectation.writers
        if actor.actor_type not in {"RepositoryRole", "OrganizationAdmin", "Team"}
    )


def _anyone_listed(rulesets: list[dict[str, Any]]) -> frozenset[Actor]:
    """Every actor any of the rulesets lets bypass, in any mode.

    GitHub does not document whether a bypass in one ruleset also escapes
    another, so the worst case is assumed: anyone listed anywhere may write.
    """
    return frozenset(actor for ruleset in rulesets for actor, _ in bypass_of(ruleset) or ())


def _always_everywhere(rulesets: list[dict[str, Any]]) -> frozenset[Actor] | None:
    """The actors with mode ``always`` in every ruleset's bypass list."""
    common: frozenset[Actor] | None = None
    for ruleset in rulesets:
        actors = frozenset(a for a, mode in bypass_of(ruleset) or () if mode == "always")
        common = actors if common is None else common & actors
    return common


def writers_restricted(facts: Facts) -> Requirement:
    name: RequirementName = "main_writers_restricted"
    target = main_ref(facts)
    candidates = [r for r in facts.rulesets if applies(facts, r, target) and _rule(r, "update")]
    updating = [r for r in candidates if _effective(facts, r["id"], "update")]
    if not updating:
        if facts.gaps or candidates:
            return _not(name, "unknown", "no update ruleset is both readable and effective")
        return _not(name, "fail", "updates to main are not restricted")
    if any(bypass_of(r) is None for r in updating):
        return _not(name, "unknown", "bypass actors of an update ruleset not shown")
    return _writers(facts, updating)


def _writers(facts: Facts, updating: list[dict[str, Any]]) -> Requirement:
    name: RequirementName = "main_writers_restricted"
    allowed = _anyone_listed(updating)
    extra = sorted(f"{a.actor_type}:{a.actor_id}" for a in allowed - set(facts.expectation.writers))
    if extra:
        return _not(name, "fail", *(f"unexpected writer {actor}" for actor in extra))
    if not publishers(facts) <= (_always_everywhere(updating) or frozenset()):
        return _not(name, "fail", "the publisher cannot update main")
    return _pass(name, tuple(r["id"] for r in updating))


def tag_creation(facts: Facts) -> Requirement:
    """The publisher must still be able to create attestation tags."""
    name: RequirementName = "tag_runner_can_create"
    blocking = [r for r in facts.rulesets if r.get("target") == "tag" and _rule(r, "creation")]
    blocking = [r for r in blocking if r.get("enforcement") == "active"]
    if facts.gaps:
        return _not(name, "unknown", *facts.gaps)
    if any(bypass_of(r) is None for r in blocking):
        return _not(name, "unknown", "bypass actors of a creation ruleset not shown")
    if blocking and not publishers(facts) <= (_always_everywhere(blocking) or frozenset()):
        return _not(name, "fail", "a creation rule blocks the publisher")
    return _pass(name, tuple(r["id"] for r in blocking))


def effective_rules_agree(facts: Facts) -> Requirement:
    """The rules we computed for ``main`` are exactly the ones GitHub reports as effective."""
    name: RequirementName = "main_effective_rules_agree"
    if facts.effective is None:
        return _not(name, "unknown", "effective rules for main not read")
    target = main_ref(facts)
    computed = {
        (r["id"], str(rule.get("type")))
        for r in facts.rulesets
        if applies(facts, r, target)
        for rule in r["rules"]
        if isinstance(rule, dict)
    }
    reported = {
        (rule.get("ruleset_id"), str(rule.get("type")))
        for rule in facts.effective
        if isinstance(rule, dict)
    }
    if computed != reported:
        diff = sorted(f"{i}:{t}" for i, t in computed ^ reported)
        return _not(name, "unknown", *(f"computed and effective differ on {item}" for item in diff))
    return _pass(name, tuple(sorted({i for i, _ in computed})))


Judge = Callable[[Facts], Requirement]
