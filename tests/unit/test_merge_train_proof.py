"""scripts/ops/merge_train.py: which later heads the approval still covers.

Review of E10 (2026-12-21): a fingerprint of the PR's added and removed lines gave
the same value for `return True` in a() and in b(), so an approval covered a
different implementation (evidence: lovspor-private, e10-fingerprint-red.txt). The
train now accepts a head other than the approved one only when git proves it a
mechanical refresh. These tests build real repositories: an `origin` with `main` and
`refs/pull/1/head`, and the train's own bare mirror of it.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "ops" / "merge_train.py"
BASE = "def a():\n    return False\n\n\ndef b():\n    return False\n"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("merge_train_proof", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


mt = _load()


def _git(cwd: Path, *argv: str) -> str:
    done = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *argv],
        cwd=cwd, capture_output=True, text=True, check=True,
    )  # fmt: skip
    return done.stdout.strip()


class Origin:
    """`origin`: main and the PR's branch; `checkout`: the train's clone."""

    def __init__(self, tmp_path: Path) -> None:
        self.path = tmp_path / "origin"
        self.path.mkdir()
        _git(self.path, "init", "-q", "-b", "main")
        (self.path / "m.py").write_text(BASE)
        (self.path / "other.txt").write_text("main 0\n")
        _git(self.path, "add", "-A")
        _git(self.path, "commit", "-qm", "base")
        _git(self.path, "checkout", "-qb", "pr")
        self.approved = self.commit("m.py", BASE.replace("False", "True", 1), "PR: a() is True")
        self.publish()
        self.checkout = mt.ensure_mirror(tmp_path / "mirror.git", str(self.path))

    def commit(self, name: str, text: str | bytes, message: str) -> str:
        target = self.path / name
        target.write_bytes(text if isinstance(text, bytes) else text.encode())
        _git(self.path, "add", "-A")
        _git(self.path, "commit", "-qm", message)
        return _git(self.path, "rev-parse", "HEAD")

    def on_main(self, name: str, text: str) -> str:
        _git(self.path, "checkout", "-q", "main")
        sha = self.commit(name, text, f"main: {name}")
        _git(self.path, "checkout", "-q", "pr")
        return sha

    def refresh(self) -> str:
        """What GitHub's update-branch does: merge main into the PR branch."""
        _git(self.path, "merge", "-q", "--no-ff", "-m", "Merge branch 'main' into pr", "main")
        return self.publish()

    def publish(self) -> str:
        head = _git(self.path, "rev-parse", "HEAD")
        _git(self.path, "update-ref", "refs/pull/1/head", head)
        return head

    def item(self) -> object:
        return mt.Item(1, self.approved, "auth-test", mt._now())

    def prove(self, head: str | None = None) -> tuple[list[str], str | None]:
        published = self.publish()
        return mt.proven(self.checkout, self.item(), head or published)


@pytest.fixture
def origin(tmp_path: Path) -> Origin:
    return Origin(tmp_path)


class TestNotARefresh:
    """Anything but a merge of main into an accepted head needs the owner again."""

    def test_the_same_change_in_another_function_is_not_the_approved_one(
        self, origin: Origin
    ) -> None:
        """The review's case: variant B differs from the approved variant A."""
        _git(origin.path, "reset", "-q", "--hard", "main")
        variant_b = "def a():\n    return False\n\n\ndef b():\n    return True\n"
        head = origin.commit("m.py", variant_b, "b() is True")
        heads, why = origin.prove(head)
        assert heads == [] and why is not None

    def test_an_extra_commit_after_approval_is_refused(self, origin: Origin) -> None:
        origin.commit("m.py", BASE.replace("False", "True"), "both are True now")
        _, why = origin.prove()
        assert "not a merge of main" in str(why)

    def test_reordered_hunks_are_refused(self, origin: Origin) -> None:
        text = (origin.path / "m.py").read_text()
        reordered = "def b():\n    return False\n\n\n" + text.split("\n\n\ndef b")[0] + "\n"
        origin.commit("m.py", reordered, "reorder")
        assert origin.prove()[1] is not None

    def test_a_file_mode_change_is_refused(self, origin: Origin) -> None:
        (origin.path / "m.py").chmod(0o755)
        _git(origin.path, "commit", "-qam", "executable")
        assert origin.prove()[1] is not None

    def test_a_rename_is_refused(self, origin: Origin) -> None:
        _git(origin.path, "mv", "m.py", "n.py")
        _git(origin.path, "commit", "-qm", "rename")
        assert origin.prove()[1] is not None

    def test_a_binary_change_is_refused(self, origin: Origin) -> None:
        origin.commit("blob.bin", bytes(range(256)), "binary")
        assert origin.prove()[1] is not None

    def test_a_force_push_replacing_the_approved_head_is_refused(self, origin: Origin) -> None:
        _git(origin.path, "reset", "-q", "--hard", "main")
        head = origin.commit("m.py", BASE.replace("False", "True", 1), "same text, new commit")
        assert origin.prove(head)[1] is not None


class TestRefresh:
    def test_a_mechanical_refresh_is_proven(self, origin: Origin) -> None:
        origin.on_main("other.txt", "main 1\n")
        head = origin.refresh()
        assert origin.prove(head) == ([head], None)

    def test_several_refreshes_in_a_row_are_proven(self, origin: Origin) -> None:
        origin.on_main("other.txt", "main 1\n")
        first = origin.refresh()
        origin.on_main("other.txt", "main 2\n")
        second = origin.refresh()
        assert origin.prove(second) == ([first, second], None)

    def test_a_refresh_after_main_changed_the_same_lines_is_refused(self, origin: Origin) -> None:
        """A conflict the author resolved by hand is a new change."""
        origin.on_main("m.py", BASE.replace("False", "None", 1))
        merge = subprocess.run(
            ["git", "merge", "-q", "--no-ff", "main"],
            cwd=origin.path,
            capture_output=True,
            check=False,
        )
        assert merge.returncode != 0
        (origin.path / "m.py").write_text(BASE.replace("False", "True", 1))
        _git(origin.path, "commit", "-qam", "resolve")
        _, why = origin.prove()
        assert "conflict" in str(why)

    def test_a_merge_with_an_extra_edit_inside_it_is_refused(self, origin: Origin) -> None:
        """An "evil merge": the parents are right, the tree is not their merge."""
        origin.on_main("other.txt", "main 1\n")
        _git(origin.path, "merge", "-q", "--no-ff", "--no-commit", "main")
        (origin.path / "m.py").write_text(BASE.replace("False", "True"))
        _git(origin.path, "commit", "-qam", "merge with a change")
        _, why = origin.prove()
        assert "tree other than the clean merge" in str(why)

    def test_a_merge_of_a_branch_that_is_not_main_is_refused(self, origin: Origin) -> None:
        _git(origin.path, "checkout", "-qb", "side", "main")
        origin.commit("side.txt", "side\n", "side")
        _git(origin.path, "checkout", "-q", "pr")
        _git(origin.path, "merge", "-q", "--no-ff", "-m", "merge side", "side")
        _, why = origin.prove()
        assert "not on main" in str(why)

    def test_a_refresh_of_an_unapproved_commit_is_refused(self, origin: Origin) -> None:
        origin.commit("m.py", BASE.replace("False", "True"), "unapproved")
        origin.on_main("other.txt", "main 1\n")
        _, why = origin.prove(origin.refresh())
        assert why is not None

    def test_the_approved_head_itself_needs_no_proof(self, origin: Origin) -> None:
        assert origin.prove(origin.approved) == ([], None)


class TestTrain:
    """The proof inside the train's step: the head GitHub reports after a refresh."""

    def test_a_proven_head_is_remembered_and_an_unproven_one_blocks(self, origin: Origin) -> None:
        origin.on_main("other.txt", "main 1\n")
        head = origin.refresh()
        gh = mt.GitHub("http://127.0.0.1:9", "o/r", None, mirror=origin.checkout)
        item = origin.item()
        assert mt._proof(gh, item, head) == ([head], None)
        origin.commit("m.py", BASE.replace("False", "True"), "after the refresh")
        _, why = mt._proof(gh, item, origin.publish())
        assert why is not None

    def test_without_a_checkout_a_new_head_is_never_accepted(self, origin: Origin) -> None:
        gh = mt.GitHub("http://127.0.0.1:9", "o/r", None)
        origin.on_main("other.txt", "main 1\n")
        _, why = mt._proof(gh, origin.item(), origin.refresh())
        assert "no mirror" in str(why)

    def test_a_fetch_that_fails_is_retried_not_blocked(
        self, origin: Origin, tmp_path: Path
    ) -> None:
        mt.ensure_mirror(origin.checkout, str(tmp_path / "gone"))
        origin.on_main("other.txt", "main 1\n")
        head = origin.refresh()
        with pytest.raises(mt.TrainError, match="retried later"):
            origin.prove(head)

    def test_a_pull_ref_behind_the_reported_head_is_retried(self, origin: Origin) -> None:
        origin.on_main("other.txt", "main 1\n")
        head = origin.refresh()
        _git(origin.path, "update-ref", "refs/pull/1/head", origin.approved)
        with pytest.raises(mt.TrainError, match="retried later"):
            mt.proven(origin.checkout, origin.item(), head)


class TestReviewThree:
    """Third review of E10: names, attributes and configuration must not steer the proof."""

    def test_a_tag_named_origin_main_cannot_stand_in_for_main(self, origin: Origin) -> None:
        _git(origin.path, "checkout", "-qb", "evil", "main")
        evil = origin.commit("m.py", BASE.replace("False", "True"), "unapproved")
        _git(origin.path, "tag", "origin/main", evil)
        _git(origin.path, "tag", "main", evil)
        _git(origin.path, "checkout", "-q", "pr")
        _git(origin.path, "merge", "-q", "--no-ff", "-X", "theirs", "-m", "merge evil", "evil")
        _, why = origin.prove()
        assert "not on main" in str(why)

    def test_merge_attributes_in_the_pr_do_not_turn_a_conflict_clean(self, origin: Origin) -> None:
        origin.commit(".gitattributes", "* merge=union\n", "attributes")
        approved = origin.publish()
        origin.on_main("m.py", BASE.replace("False", "None", 1))
        merge = subprocess.run(
            ["git", "merge", "-q", "--no-ff", "main"],
            cwd=origin.path,
            capture_output=True,
            check=False,
        )
        if merge.returncode != 0:
            _git(origin.path, "commit", "-qam", "resolved by hand")
        item = mt.Item(1, approved, "auth-test", mt._now())
        _, why = mt.proven(origin.checkout, item, origin.publish())
        assert "conflict" in str(why)

    def test_an_octopus_merge_is_refused(self, origin: Origin) -> None:
        origin.on_main("other.txt", "main 1\n")
        _git(origin.path, "checkout", "-qb", "side", "main")
        origin.commit("side.txt", "s\n", "side")
        _git(origin.path, "checkout", "-q", "pr")
        _git(origin.path, "merge", "-q", "--no-ff", "-m", "octopus", "main", "side")
        parents = _git(origin.path, "rev-list", "--parents", "-n", "1", "HEAD").split()[1:]
        _, why = origin.prove()
        assert why is not None, parents

    def test_a_refresh_from_an_older_main_commit_is_still_mechanical(self, origin: Origin) -> None:
        older = origin.on_main("other.txt", "main 1\n")
        origin.on_main("other.txt", "main 2\n")
        _git(origin.path, "merge", "-q", "--no-ff", "-m", "merge older main", older)
        head = origin.publish()
        assert origin.prove(head) == ([head], None)

    def test_the_mirror_points_at_the_repository_it_is_given(
        self, origin: Origin, tmp_path: Path
    ) -> None:
        mirror = mt.ensure_mirror(tmp_path / "m2.git", "https://github.com/o/r.git")
        assert mt.git(mirror, "remote", "get-url", "origin")[1] == "https://github.com/o/r.git"


class TestReviewFour:
    """Fourth review: nothing local to the machine may steer the proof."""

    def _conflict_with_union(self, origin: Origin) -> tuple[object, str]:
        origin.on_main("m.py", BASE.replace("False", "None", 1))
        merge = subprocess.run(
            ["git", "merge", "-q", "--no-ff", "main"],
            cwd=origin.path,
            capture_output=True,
            check=False,
        )
        if merge.returncode != 0:
            (origin.path / "m.py").write_text(BASE.replace("False", "True", 1) + "None\n")
            _git(origin.path, "commit", "-qam", "resolved by hand")
        return origin.item(), origin.publish()

    def test_attributes_in_the_trains_home_are_ignored(self, origin: Origin) -> None:
        attributes = origin.checkout.parent / ".home" / ".config" / "git" / "attributes"
        attributes.parent.mkdir(parents=True, exist_ok=True)
        attributes.write_text("* merge=union\n")
        item, head = self._conflict_with_union(origin)
        assert "conflict" in str(mt.proven(origin.checkout, item, head)[1])

    def test_a_mirror_with_local_attributes_is_refused(self, origin: Origin) -> None:
        (origin.checkout / "info").mkdir(exist_ok=True)
        (origin.checkout / "info" / "attributes").write_text("* merge=union\n")
        with pytest.raises(mt.TrainError, match="info/attributes"):
            mt.ensure_mirror(origin.checkout, str(origin.path))

    @pytest.mark.parametrize(
        "key",
        [
            "url.https://evil/.insteadOf",
            "merge.union.driver",
            "core.attributesFile",
            "include.path",
        ],
    )
    def test_a_mirror_with_risky_local_configuration_is_refused(
        self, origin: Origin, key: str
    ) -> None:
        mt.git(origin.checkout, "config", "--local", key, "x")
        with pytest.raises(mt.TrainError, match="local configuration"):
            mt.ensure_mirror(origin.checkout, str(origin.path))

    def test_a_directory_the_train_did_not_make_is_refused(
        self, origin: Origin, tmp_path: Path
    ) -> None:
        with pytest.raises(mt.TrainError, match="not a mirror the train made"):
            mt.ensure_mirror(origin.path / ".git", str(origin.path))
        (tmp_path / "plain").mkdir()
        with pytest.raises(mt.TrainError, match="not a mirror the train made"):
            mt.ensure_mirror(tmp_path / "plain", str(origin.path))
