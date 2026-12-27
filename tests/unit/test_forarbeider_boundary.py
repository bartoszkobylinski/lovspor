"""Forarbeider stay offline and out of every existing law path (#738)."""

import ast
from pathlib import Path

import pytest

import lovspor
from lovspor.forarbeider.publication_render_innst import SOURCE_TERMS
from lovspor.forarbeider.quotation_announcement_models import Attribution

SOURCE = Path(lovspor.__file__).parent
PACKAGE = SOURCE / "forarbeider"
FORBIDDEN_IN_PACKAGE = {
    "httpx",
    "requests",
    "urllib.request",
    "socket",
    "subprocess",
    "aiohttp",
    "http",
    "ssl",
}
#: AR7c-3 (#1046): the one module that reaches the network, and exactly what it may use. The
#: trusted send recheck must read GitHub itself, over verified TLS, and nothing else in the
#: package may. A deliberate, reviewed exception to "forarbeider stay offline".
NETWORK_EXCEPTION = {"github_transport.py": {"socket", "ssl", "http.client"}}
LICENCE_WORDS = ("NLOD", "CC0", "CC-BY")
#: The one licence name the package may state (D10 Innst. L Q1, owner decision O1, #1373):
#: the Storting API's terms, as the value of an Innst. L's ``source_terms`` field, never
#: as its ``basis`` or ``source_license`` (``test_forarbeider_innst_l_publish``).
SOURCE_TERMS_EXCEPTION = {
    "publication_render_innst.py": (
        "Norsk lisens for offentlige data (NLOD), data.stortinget.no bruksvilkår"
    )
}
#: The licence of Lovtidend avd. I 2001-2025 (owner decision 2026-12-22, #1391 variant D):
#: stated only as the ``licence`` of an origin proof's attribution, never as a document's
#: ``basis`` or ``source_license`` (``test_forarbeider_innst_l_announcements``).
LOVTIDEND_EXCEPTION = {"quotation_announcement_models.py": "NLOD 2.0"}

# Every test here reads src/ as text: none can kill a mutant (pyproject [tool.mutmut]).
pytestmark = pytest.mark.structural


def _imports(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
            names.update(f"{node.module}.{alias.name}" for alias in node.names)
    return names


def _string_literals(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings = {
        node.body[0].value
        for node in ast.walk(tree)
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef)
        and node.body
        and isinstance(node.body[0], ast.Expr)
    }
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node not in docstrings
    ]


def test_package_cannot_reach_the_network() -> None:
    for path in PACKAGE.glob("*.py"):
        reached = {name for name in _imports(path) if name.split(".")[0] in FORBIDDEN_IN_PACKAGE}
        assert reached == NETWORK_EXCEPTION.get(path.name, set()), path


def test_only_the_trusted_recheck_imports_the_network_transport() -> None:
    """The engine's recheck (AR7c-3), the runner's own report reads (AR7c-7) and the GitHub
    pin repository's reader and witness clients (M9-2), nothing else."""
    importers = {
        path.name
        for path in PACKAGE.glob("*.py")
        if any(name.startswith("lovspor.forarbeider.github_transport") for name in _imports(path))
    }
    assert importers == {"github_recheck.py", "github_runner_report.py", "github_pin_transport.py"}


def test_no_existing_module_but_the_ops_mount_imports_the_package() -> None:
    importers = {
        path.relative_to(SOURCE).as_posix()
        for path in SOURCE.rglob("*.py")
        if PACKAGE not in path.parents
        and any(name.startswith("lovspor.forarbeider") for name in _imports(path))
    }
    assert importers == {"ops_cli.py"}


def test_package_states_no_licence_in_any_value() -> None:
    for path in PACKAGE.glob("*.py"):
        allowed = {SOURCE_TERMS_EXCEPTION.get(path.name), LOVTIDEND_EXCEPTION.get(path.name)}
        for literal in _string_literals(path):
            if literal in allowed:
                continue
            assert not any(word in literal for word in LICENCE_WORDS), (path, literal)


def test_the_one_licence_name_is_the_api_terms_stated_once() -> None:
    ((name, terms),) = SOURCE_TERMS_EXCEPTION.items()
    assert terms == SOURCE_TERMS["terms"]
    assert _string_literals(PACKAGE / name).count(terms) == 1


def test_the_lovtidend_licence_is_the_origin_attribution_only() -> None:
    """Stated in the attribution model's one field, as its type and its default."""
    ((name, licence),) = LOVTIDEND_EXCEPTION.items()
    assert Attribution().licence == licence
    tree = ast.parse((PACKAGE / name).read_text(encoding="utf-8"))
    holders = {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ClassDef)
        for item in ast.walk(node)
        if isinstance(item, ast.Constant) and item.value == licence
    }
    assert holders == {"Attribution"}
    assert _string_literals(PACKAGE / name).count(licence) == 2


def test_only_the_announcement_reader_reads_legal_time() -> None:
    """#1391 variant D: one read-only adapter imports ``lovspor.legaltime``, and legal time
    never imports the package, so a quotation proof can never become a replay state."""
    importers = {
        path.name
        for path in PACKAGE.glob("*.py")
        if any(name.startswith("lovspor.legaltime") for name in _imports(path))
    }
    assert importers == {"quotation_announcements.py"}
    legaltime = SOURCE / "legaltime"
    assert not [
        path.name
        for path in legaltime.glob("*.py")
        if any(name.startswith("lovspor.forarbeider") for name in _imports(path))
    ]


def _imports_git_reader(path: Path) -> bool:
    return any(name.split(".")[:2] == ["lovspor", "git_read"] for name in _imports(path))


def test_only_the_release_checkout_guard_imports_the_git_reader() -> None:
    """The one process the package may cause is read-only Git, from one module (#738, B1a)."""
    importers = {
        path.relative_to(SOURCE).as_posix()
        for path in SOURCE.rglob("*.py")
        if _imports_git_reader(path)
    }
    assert importers == {"forarbeider/release_checkout.py"}
