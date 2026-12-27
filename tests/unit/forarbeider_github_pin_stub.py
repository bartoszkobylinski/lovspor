"""M9-2 test support: a stub of the GitHub pin repository's API (#738). Not GitHub.

It holds Git objects under their real Git ids (blobs and trees hash as Git
hashes them; a commit's id is the hash of a Git commit object), refs, and the
two rulesets of runbook R3/R6, and answers what
:mod:`~lovspor.forarbeider.github_pin_git` and
:mod:`~lovspor.forarbeider.github_pin_authority` send:

- REST GETs: the repository, a ref, commits, trees, blobs, the ruleset list
  (without bypass lists, as GitHub shows a reader), a ruleset in full (bypass
  lists only through :meth:`PinGitHub.observer`), and a branch's rules;
- REST POSTs: blobs, trees, commits;
- GraphQL: ``createRef`` (refused when the ref exists) and
  ``createCommitOnBranch`` (refused with GitHub's ``STALE_DATA`` answer unless
  the head is exactly ``expectedHeadOid``).

Tests change its state to stand in for an owner acting out of band (a deleted
or force-moved ref, a changed ruleset), a lost object, or an unreachable host.
"""

import base64
import copy
import re
from dataclasses import dataclass, field
from typing import Any

from lovspor.forarbeider.github_pin_git import git_hash, tree_hash
from lovspor.forarbeider.pin_authority import PinAuthorityUnavailableError

PIN_REPO = "bartoszkobylinski/lovspor-witness-pins"
PIN_REPO_ID = 1_207_771_900
PIN_NODE_ID = "R_kgDOPinRepo"
WITNESS_APP_ID = 1_300_101
INTEGRITY_ID = 9_101
WRITER_ID = 9_102
UPDATED = "2026-12-10T09:00:00.000+01:00"
NOT_FOUND = (404, {"message": "Not Found"})


def integrity_ruleset() -> dict[str, Any]:
    return {
        "id": INTEGRITY_ID,
        "name": "witness-integrity",
        "target": "branch",
        "source_type": "Repository",
        "source": PIN_REPO,
        "enforcement": "active",
        "bypass_actors": [],
        "conditions": {"ref_name": {"include": ["refs/heads/witness/*"], "exclude": []}},
        "rules": [
            {"type": "deletion"},
            {"type": "non_fast_forward"},
            {"type": "required_linear_history"},
        ],
        "updated_at": UPDATED,
    }


def writer_ruleset(witness_app_id: int = WITNESS_APP_ID) -> dict[str, Any]:
    return {
        "id": WRITER_ID,
        "name": "witness-writer",
        "target": "branch",
        "source_type": "Repository",
        "source": PIN_REPO,
        "enforcement": "active",
        "bypass_actors": [
            {"actor_id": witness_app_id, "actor_type": "Integration", "bypass_mode": "always"}
        ],
        "conditions": {"ref_name": {"include": ["refs/heads/witness/*"], "exclude": []}},
        "rules": [
            {"type": "creation"},
            {"type": "update", "parameters": {"update_allows_fetch_and_merge": False}},
        ],
        "updated_at": UPDATED,
    }


@dataclass
class PinGitHub:
    """The stub pin repository; :meth:`get` and :meth:`post` are the reader's and witness's."""

    blobs: dict[str, bytes] = field(default_factory=dict)
    trees: dict[str, dict[str, str]] = field(default_factory=dict)
    commits: dict[str, tuple[str, tuple[str, ...]]] = field(default_factory=dict)
    refs: dict[str, str] = field(default_factory=dict)
    rulesets: list[dict[str, Any]] = field(
        default_factory=lambda: [integrity_ruleset(), writer_ruleset()]
    )
    reachable: bool = True
    requests: list[tuple[str, str, Any]] = field(default_factory=list)
    #: A path whose answer is replaced (status, body) once, to stand in for a lying API.
    override: dict[str, tuple[int, Any]] = field(default_factory=dict)

    # --- the reader (and the observer) -----------------------------------------------------------

    def get(self, path: str) -> tuple[int, Any]:
        return self._get(path, observer=False)

    def observer(self, path: str) -> tuple[int, Any]:
        """The observer's GETs: like the reader's, but rulesets in full show their bypass lists."""
        return self._get(path, observer=True)

    def _get(self, path: str, observer: bool) -> tuple[int, Any]:
        self._reach("GET", path, None)
        if path in self.override:
            return self.override.pop(path)
        base = f"/repos/{PIN_REPO}"
        if path == base:
            return 200, {"id": PIN_REPO_ID, "node_id": PIN_NODE_ID, "full_name": PIN_REPO}
        rest = path.removeprefix(base + "/") if path.startswith(base + "/") else None
        if rest is None:
            return NOT_FOUND
        for pattern, answer in self._routes(observer):
            match = re.fullmatch(pattern, rest)
            if match:
                return answer(*match.groups())
        return NOT_FOUND

    def _routes(self, observer: bool) -> list[tuple[str, Any]]:
        return [
            (r"git/ref/(heads/witness/[a-z0-9-]+)", self._ref),
            (r"git/commits/([0-9a-f]{40})", self._commit),
            (r"git/trees/([0-9a-f]{40})", self._tree),
            (r"git/blobs/([0-9a-f]{40})", self._blob),
            (r"rulesets", self._listing),
            (r"rulesets/([0-9]+)", lambda i: self._ruleset(int(i), observer)),
            (r"rules/branches/(witness/[a-z0-9-]+)", self._effective),
        ]

    def _reach(self, method: str, path: str, payload: Any) -> None:
        self.requests.append((method, path, payload))
        if not self.reachable:
            raise PinAuthorityUnavailableError(f"{path}: stub GitHub unreachable")

    def _ref(self, name: str) -> tuple[int, Any]:
        ref = f"refs/{name}"
        if ref not in self.refs:
            return NOT_FOUND
        return 200, {"ref": ref, "object": {"sha": self.refs[ref], "type": "commit"}}

    def _commit(self, oid: str) -> tuple[int, Any]:
        if oid not in self.commits:
            return NOT_FOUND
        tree, parents = self.commits[oid]
        return 200, {"sha": oid, "tree": {"sha": tree}, "parents": [{"sha": p} for p in parents]}

    def _tree(self, oid: str) -> tuple[int, Any]:
        if oid not in self.trees:
            return NOT_FOUND
        entries = [
            {"path": p, "mode": "100644", "type": "blob", "sha": b}
            for p, b in sorted(self.trees[oid].items())
        ]
        return 200, {"sha": oid, "truncated": False, "tree": entries}

    def _blob(self, oid: str) -> tuple[int, Any]:
        if oid not in self.blobs:
            return NOT_FOUND
        content = base64.encodebytes(self.blobs[oid]).decode("ascii")
        return 200, {"sha": oid, "encoding": "base64", "content": content}

    def _listing(self) -> tuple[int, Any]:
        keep = ("id", "name", "target", "source_type", "source", "enforcement", "updated_at")
        return 200, [{key: r[key] for key in keep} for r in self.rulesets]

    def _ruleset(self, ruleset_id: int, observer: bool) -> tuple[int, Any]:
        found = [copy.deepcopy(r) for r in self.rulesets if r["id"] == ruleset_id]
        if not found:
            return NOT_FOUND
        if not observer:
            found[0].pop("bypass_actors", None)
        return 200, found[0]

    def _effective(self, branch: str) -> tuple[int, Any]:
        applied = [
            {"type": rule["type"], "ruleset_source_type": "Repository", "ruleset_source": PIN_REPO}
            | {"ruleset_id": r["id"]}
            for r in self.rulesets
            if r["enforcement"] == "active"
            and "refs/heads/witness/*" in r["conditions"]["ref_name"]["include"]
            and branch.startswith("witness/")
            for rule in r["rules"]
        ]
        return 200, applied

    # --- the witness -----------------------------------------------------------------------------

    def post(self, path: str, payload: dict[str, Any]) -> tuple[int, Any]:
        self._reach("POST", path, payload)
        if path in self.override:
            return self.override.pop(path)
        if path == "/graphql":
            return 200, self._graphql(payload)
        writers = {"blobs": self._new_blob, "trees": self._new_tree, "commits": self._new_commit}
        kind = path.removeprefix(f"/repos/{PIN_REPO}/git/")
        return (201, writers[kind](payload)) if kind in writers else NOT_FOUND

    def _new_blob(self, payload: dict[str, Any]) -> dict[str, Any]:
        data = base64.b64decode(payload["content"])
        oid = git_hash("blob", data)
        self.blobs[oid] = data
        return {"sha": oid}

    def _new_tree(self, payload: dict[str, Any]) -> dict[str, Any]:
        entries = {item["path"]: item["sha"] for item in payload["tree"]}
        oid = tree_hash(entries)
        self.trees[oid] = entries
        return {"sha": oid}

    def _new_commit(self, payload: dict[str, Any]) -> dict[str, Any]:
        oid = self.commit_of(payload["tree"], tuple(payload["parents"]), payload["message"])
        return {
            "sha": oid,
            "tree": {"sha": payload["tree"]},
            "parents": [{"sha": p} for p in payload["parents"]],
        }

    def commit_of(self, tree: str, parents: tuple[str, ...], message: str) -> str:
        """Store a commit under the id of its Git commit object."""
        lines = [f"tree {tree}", *(f"parent {p}" for p in parents)]
        lines += ["author w <w@invalid> 0 +0000", "committer w <w@invalid> 0 +0000", "", message]
        oid = git_hash("commit", "\n".join(lines).encode())
        self.commits[oid] = (tree, parents)
        return oid

    def _graphql(self, payload: dict[str, Any]) -> dict[str, Any]:
        given = payload["variables"]["input"]
        if "createRef" in payload["query"]:
            return self._create_ref(given)
        if "createCommitOnBranch" in payload["query"]:
            return self._commit_on_branch(given)
        return {"errors": [{"type": "UNKNOWN", "message": "not served by the stub"}]}

    def _create_ref(self, given: dict[str, Any]) -> dict[str, Any]:
        name, oid = given["name"], given["oid"]
        if given["repositoryId"] != PIN_NODE_ID or oid not in self.commits:
            return {"data": {"createRef": None}, "errors": [{"type": "NOT_FOUND", "message": "x"}]}
        if name in self.refs:
            message = f'A ref named "{name}" already exists in the repository.'
            return {
                "data": {"createRef": None},
                "errors": [{"type": "UNPROCESSABLE", "message": message}],
            }
        self.refs[name] = oid
        return {"data": {"createRef": {"ref": {"name": name, "target": {"oid": oid}}}}}

    def _commit_on_branch(self, given: dict[str, Any]) -> dict[str, Any]:
        branch = given["branch"]
        ref = f"refs/heads/{branch['branchName']}"
        head = self.refs.get(ref)
        if branch["repositoryNameWithOwner"] != PIN_REPO or head is None:
            return {
                "data": {"createCommitOnBranch": None},
                "errors": [{"type": "NOT_FOUND", "message": "x"}],
            }
        if head != given["expectedHeadOid"]:
            message = f'Expected branch to point to "{given["expectedHeadOid"]}" but it did not'
            return {
                "data": {"createCommitOnBranch": None},
                "errors": [{"type": "STALE_DATA", "message": message}],
            }
        files = dict(self.trees[self.commits[head][0]])
        for addition in given["fileChanges"]["additions"]:
            files[addition["path"]] = self._new_blob({"content": addition["contents"]})["sha"]
        for deletion in given["fileChanges"]["deletions"]:
            files.pop(deletion["path"], None)
        tree = self._new_tree({"tree": [{"path": p, "sha": b} for p, b in files.items()]})["sha"]
        message = given["message"]["headline"] + "\n\n" + given["message"]["body"]
        oid = self.commit_of(tree, (head,), message)
        self.refs[ref] = oid
        return {"data": {"createCommitOnBranch": {"commit": {"oid": oid}}}}
