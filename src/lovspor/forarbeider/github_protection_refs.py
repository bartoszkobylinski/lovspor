"""AR7c-1: whether a ruleset's conditions provably reach the refs we protect (#1046).

A ruleset protects a ref only when its ``ref_name`` conditions match it. The
verifier must show this for *every* ref the publication uses, not for one example:

- ``refs/heads/main``, a single ref;
- every ``refs/tags/forarbeider-attestation-<40 hex>``, a family.

**Coverage** (:func:`covers`) is proven only for patterns whose meaning is
unambiguous here. Accepted forms:

- ``~ALL``, for ``main`` only: GitHub documents it as "all branches", and its
  meaning in a tag ruleset is undocumented;
- ``~DEFAULT_BRANCH``, for ``main`` when the observed default branch is ``main``;
- the exact ref;
- for the tag family, a literal prefix of ``refs/tags/forarbeider-attestation-``
  followed by one final ``*`` or ``**``. GitHub matches with ``fnmatch`` and
  ``FNM_PATHNAME``, so ``*`` never crosses a ``/``; the tag suffix has none.

Any other glob (``?``, ``[``, ``{``, ``\\``, a ``*`` before the end) is
*unproven*. Unproven never counts as protection.

**Exclusion** (:func:`may_exclude`) is the reverse. An ``exclude`` pattern is
harmless only when it provably matches no ref we protect:

- a literal that is not one of them;
- a pattern whose literal head cannot start any of them.

Anything else may exclude, and a ruleset that may exclude a protected ref does
not count as covering it.

Repository conditions on organization rulesets (:func:`covers_repository`)
follow the same rule. A ``repository_property`` condition cannot be decided
from the observation, so such a ruleset never counts.
"""

import re
from typing import Any, Final, NamedTuple

GLOB: Final = re.compile(r"[*?\[\]{}\\!]")
TAG_SUFFIX: Final = re.compile(r"^[0-9a-f]{40}$")


class Target(NamedTuple):
    """The refs one requirement is about: an exact ref, or a prefix with a fixed suffix."""

    prefix: str
    family: bool

    def member(self, ref: str) -> bool:
        if not self.family:
            return ref == self.prefix
        return ref.startswith(self.prefix) and bool(TAG_SUFFIX.match(ref[len(self.prefix) :]))


def branch_target(branch: str) -> Target:
    return Target(f"refs/heads/{branch}", family=False)


def tag_target(prefix: str) -> Target:
    return Target(f"refs/tags/{prefix}", family=True)


def _head(pattern: str) -> str:
    found = GLOB.search(pattern)
    return pattern if found is None else pattern[: found.start()]


def _trailing_star(pattern: str) -> tuple[str, bool] | None:
    """The literal before one final ``**`` (True: crosses ``/``) or ``*``; else ``None``."""
    for star, crosses in (("**", True), ("*", False)):
        literal = pattern.removesuffix(star)
        if literal != pattern and GLOB.search(literal) is None:
            return literal, crosses
    return None


def _includes(pattern: str, target: Target, default_branch: str | None) -> bool:
    if pattern == "~ALL":
        return not target.family
    if pattern == "~DEFAULT_BRANCH":
        return not target.family and target.prefix == f"refs/heads/{default_branch}"
    if GLOB.search(pattern) is None:
        return not target.family and pattern == target.prefix
    found = _trailing_star(pattern)
    if found is None or not target.prefix.startswith(found[0]):
        return False
    return found[1] or "/" not in target.prefix[len(found[0]) :]


def _excludes(pattern: str, target: Target, default_branch: str | None) -> bool:
    if pattern == "~ALL":
        return True
    if pattern == "~DEFAULT_BRANCH":
        return target.member(f"refs/heads/{default_branch}")
    if GLOB.search(pattern) is None:
        return target.member(pattern)
    head = _head(pattern)
    return head.startswith(target.prefix) or target.prefix.startswith(head)


def _block_covers(block: Any, target: Target, default_branch: str | None) -> bool:
    """Whether an ``include``/``exclude`` block provably includes every ref of ``target``."""
    if not isinstance(block, dict):
        return False
    include, exclude = block.get("include"), block.get("exclude", [])
    if not isinstance(include, list) or not isinstance(exclude, list):
        return False
    if not all(isinstance(item, str) for item in [*include, *exclude]):
        return False
    if not any(_includes(pattern, target, default_branch) for pattern in include):
        return False
    return not any(_excludes(pattern, target, default_branch) for pattern in exclude)


def covers(conditions: Any, target: Target, default_branch: str | None) -> bool:
    """Whether the ``ref_name`` conditions provably include every ref of ``target``."""
    ref_name = conditions.get("ref_name") if isinstance(conditions, dict) else None
    return _block_covers(ref_name, target, default_branch)


def covers_repository(conditions: Any, name: str, repository_id: int) -> bool:
    """Whether an organization ruleset's repository conditions provably include this repository."""
    if not isinstance(conditions, dict) or "repository_property" in conditions:
        return False
    by_id = conditions.get("repository_id")
    if isinstance(by_id, dict):
        ids = by_id.get("repository_ids")
        return isinstance(ids, list) and repository_id in ids
    return _block_covers(conditions.get("repository_name"), Target(name, family=False), None)
