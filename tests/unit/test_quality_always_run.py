"""The always-run list (D10): every repository-wide unit test is on it, and nothing stale."""

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts" / "quality"))

import unit_scope  # noqa: E402

FAMILIES = re.compile(
    r"test_(quality_|agentic_ci|add_only_contract|release_contracts|.*boundar|security_)"
)


def _repository_wide(path: Path) -> str | None:
    """Why a unit test file judges the repository as a whole, by the rules of §8."""
    text = path.read_text(encoding="utf-8")
    if "pytest.mark.structural" in text:
        return "marked structural"
    if re.search(r"(rglob|\.glob|os\.walk)\(", text) and re.search(
        r"[\"']src[\"']|\"src/lovspor", text
    ):
        return "walks src/"
    if "scripts/quality" in text or '"scripts" / "quality"' in text:
        return "runs scripts/quality/"
    if FAMILIES.match(path.name):
        return "a repository-gate family"
    return None


def test_every_repository_wide_test_is_on_the_list() -> None:
    listed = set(unit_scope.always_run(REPO))
    missing = [
        f"{path.relative_to(REPO)} ({why})"
        for path in sorted((REPO / "tests" / "unit").glob("test_*.py"))
        if (why := _repository_wide(path)) and str(path.relative_to(REPO)) not in listed
    ]

    assert missing == [], f"add to {unit_scope.ALWAYS_RUN}: {missing}"


def test_every_listed_file_exists_and_appears_once() -> None:
    listed = unit_scope.always_run(REPO)

    assert [p for p in listed if not (REPO / p).is_file()] == []
    assert len(listed) == len(set(listed))
    assert all(p.startswith("tests/unit/test_") and p.endswith(".py") for p in listed)


def test_the_ratchet_test_that_history_missed_is_listed() -> None:
    """The one real selector miss on four months of failures (docs/ci-performance.md §8)."""
    assert "tests/unit/test_quality_ratchets.py" in unit_scope.always_run(REPO)


def test_the_author_prompt_reserves_every_repository_wide_name() -> None:
    """#1273: the CI test author is told every name and trait that makes a file repository-wide."""
    prompt = (REPO / ".github" / "codex" / "pr-tests.md").read_text(encoding="utf-8")
    families = FAMILIES.pattern.removeprefix("test_(").removesuffix(")").split("|")
    assert [f for f in families if f.replace(".*", "") not in prompt] == []
    assert all(trait in prompt for trait in ("pytest.mark.structural", "`src/`", "always_run.txt"))
