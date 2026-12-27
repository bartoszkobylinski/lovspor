#!/usr/bin/env python
"""Which unit test files a push has to run (issue #864).

The deep gate used to run the whole unit suite (~19k tests, ~15 min on one
core) on every push. With several agent sessions pushing at once on one Mac
that also hosts the CI runners, that took an hour. CI runs the whole suite on
every PR and stays authoritative; locally a push runs the tests its diff can
reach:

- a changed ``tests/unit/test_*.py`` runs itself;
- a changed ``src/lovspor`` module runs every test file that imports it,
  directly or through other modules and test helpers (the static import graph,
  read with ``ast``; a dotted module name in a string counts, for
  ``importlib.import_module`` and monkeypatch targets);
- a changed data file under ``src/lovspor`` counts as a change to its package;
- any other changed file runs the test files that name it, and the tests of the
  unit helpers that name it: by its basename, or by a filename pattern the file
  builds (an f-string, with module-level string constants filled in, or a glob
  literal), so a reader of ``f"lovverk-first-{name}.csv"`` or ``rglob("*.toml")``
  is selected too (#1188). A pattern with little literal text counts only when
  the reader also names one of the changed file's directories. A basename the
  repository tracks at several paths (``README.md``, ``__init__.py``) names a
  nested file only for a reader that also names one of its directories (#1187).

- a changed unit helper module runs the test files that import it (D10); an
  integration or property file runs the unit tests that name it, since CI runs
  those suites whole.

The whole suite runs when the diff touches shared infrastructure (dependencies,
a conftest, a test fixture or data file, a test module outside ``tests/unit``
and the two suites above, the quality scripts, the hook config), when a source
file does not parse, when a Python change reaches no test, when a changed unit
helper is imported by no test, when git cannot say what changed, and when
``VERIFY_DEEP_FULL=1``.

Usage::

    uv run python scripts/quality/unit_scope.py   # prints the scope
"""

from __future__ import annotations

import ast
import glob
import os
import re
import shutil
import subprocess
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path

_GIT = shutil.which("git") or "git"
_GIT_TIMEOUT = 60
SHARED_FILES = frozenset({"pyproject.toml", "uv.lock", ".pre-commit-config.yaml", "conftest.py"})
SRC = "src/lovspor/"
UNIT = "tests/unit/"
CONFTESTS = ("tests/conftest.py", "tests/unit/conftest.py")
# Suites CI runs whole on every interpreter; a change to them reaches no unit test
# except one that names the file (D10, docs/ci-performance.md §8).
NON_UNIT_TESTS = ("tests/integration/", "tests/property/")


@dataclass(frozen=True)
class Scope:
    full: str | None
    tests: tuple[str, ...]
    changed: int
    python_changed: bool


@dataclass(frozen=True)
class Graph:
    imports: dict[str, set[str]]
    files: dict[str, str]
    broken: frozenset[str]


def full_trigger(path: str) -> str | None:
    """Why a changed path runs the whole suite, or None."""
    name = path.rsplit("/", 1)[-1]
    if name in SHARED_FILES or path.startswith("scripts/quality/"):
        return f"{path} is shared infrastructure"
    if path.endswith(".py") and path.startswith((UNIT, *NON_UNIT_TESTS)):
        # A unit helper is a module of the import graph (unreached ones run
        # everything, in compute_scope); integration and property files reach
        # the unit tests that name them.
        return None
    if path.startswith("tests/"):
        return f"{path} is a test helper or fixture"
    return None


def module_name(path: str) -> str | None:
    """The dotted module a repo-relative ``.py`` path defines, for src and unit tests."""
    if not path.endswith(".py") or not path.startswith((SRC, UNIT)):
        return None
    relative = path[len("src/") :] if path.startswith(SRC) else path
    parts = relative[: -len(".py")].split("/")
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def package_of(module: str, path: str) -> list[str]:
    parts = module.split(".")
    return parts if path.endswith("__init__.py") else parts[:-1]


def _from_targets(node: ast.ImportFrom, package: list[str]) -> set[str]:
    base = package[: len(package) - node.level + 1] if node.level else []
    stem = ".".join([*base, *([node.module] if node.module else [])])
    return {stem} | {f"{stem}.{alias.name}" for alias in node.names}


def _strings(tree: ast.Module) -> set[str]:
    return {
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and node.value.startswith(("lovspor.", "tests.unit."))
    }


def imports_of(tree: ast.Module, package: list[str]) -> set[str]:
    """Every dotted name the module imports or names, with all its parent packages."""
    found = _strings(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            found |= _from_targets(node, package)
    return {
        ".".join(name.split(".")[:end]) for name in found for end in range(1, name.count(".") + 2)
    }


def _parse(root: Path, path: str) -> ast.Module | None:
    try:
        return ast.parse((root / path).read_text(encoding="utf-8"), filename=path)
    except (SyntaxError, ValueError, OSError):
        return None


def _python_files(root: Path) -> list[str]:
    found = [*(root / "src" / "lovspor").rglob("*.py"), *(root / "tests" / "unit").rglob("*.py")]
    return sorted(path.relative_to(root).as_posix() for path in found)


def _shared_imports(root: Path) -> set[str]:
    trees = [_parse(root, path) for path in CONFTESTS if (root / path).is_file()]
    return set().union(*(imports_of(tree, []) for tree in trees if tree is not None))


def build_graph(root: Path) -> Graph:
    """Each src and unit-test module's imports; conftest imports reach every test."""
    shared = _shared_imports(root)
    imports: dict[str, set[str]] = {}
    files: dict[str, str] = {}
    broken: set[str] = set()
    for path in _python_files(root):
        module, tree = module_name(path), _parse(root, path)
        if module is None or path.endswith("conftest.py"):
            continue
        if tree is None:
            broken.add(path)
            continue
        extra = shared if path.startswith(UNIT) else set()
        imports[module] = (imports_of(tree, package_of(module, path)) - {module}) | extra
        files[module] = path
    return Graph(imports, files, frozenset(broken))


def reverse_closure(imports: Mapping[str, set[str]], seeds: Iterable[str]) -> set[str]:
    """The seeds and every module that imports one of them, directly or not."""
    importers: dict[str, set[str]] = {}
    for module, names in imports.items():
        for name in names:
            importers.setdefault(name, set()).add(module)
    reached, frontier = set(seeds), list(seeds)
    while frontier:
        for importer in importers.get(frontier.pop(), set()) - reached:
            reached.add(importer)
            frontier.append(importer)
    return reached


def seed_module(path: str) -> str | None:
    """The module a changed src or unit-test path stands for; data files stand for their package."""
    if path.endswith(".py"):
        return module_name(path)
    if path.startswith(SRC):
        return ".".join(path[len("src/") :].split("/")[:-1])
    return None


def _is_test_file(path: str) -> bool:
    return path.startswith(UNIT) and path.rsplit("/", 1)[-1].startswith("test_")


# A filename pattern needs this many letters or digits outside its extension to
# name a file on its own; "*.toml" or f"{stem}.md" also need the reader to name
# one of the file's directories, and only a directory few modules name says
# anything ("docs" or "evidence" appear in dozens of fixtures) (#1188).
_SPECIFIC = 6
_RARE = 10
_GLOB_LITERAL = re.compile(r"^[\w.*?/-]*[*?][\w.*?/-]*$")


@dataclass(frozen=True)
class Reader:
    """What a unit module's source says about the repository files it reads."""

    text: str
    patterns: frozenset[str]
    segments: frozenset[str]


def _constants(tree: ast.Module) -> dict[str, str]:
    found: dict[str, str] = {}
    for node in tree.body:
        target = (
            node.targets[0] if isinstance(node, ast.Assign) and len(node.targets) == 1 else None
        )
        target = node.target if isinstance(node, ast.AnnAssign) else target
        value = getattr(node, "value", None)
        if (
            isinstance(target, ast.Name)
            and isinstance(value, ast.Constant)
            and isinstance(value.value, str)
        ):
            found[target.id] = value.value
    return found


def _fstring_pattern(node: ast.JoinedStr, constants: Mapping[str, str]) -> str:
    parts = []
    for part in node.values:
        if isinstance(part, ast.Constant) and isinstance(part.value, str):
            parts.append(glob.escape(part.value))
            continue
        value = part.value if isinstance(part, ast.FormattedValue) else None
        plain = (
            isinstance(part, ast.FormattedValue) and part.conversion == -1 and not part.format_spec
        )
        known = isinstance(value, ast.Name) and value.id in constants and plain
        parts.append(glob.escape(constants[value.id]) if known else "*")  # type: ignore[union-attr]
    return "".join(parts)


def reader_of(text: str) -> Reader:
    """The patterns and path segments in a unit module's source (unparsable: text only)."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return Reader(text, frozenset(), frozenset())
    constants = _constants(tree)
    strings = [
        n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)
    ]
    patterns = {
        _fstring_pattern(n, constants) for n in ast.walk(tree) if isinstance(n, ast.JoinedStr)
    }
    patterns |= {value for value in strings if _GLOB_LITERAL.match(value)}
    patterns = {p for p in patterns if re.search(r"[\w-]", p.replace("[*]", "").replace("[?]", ""))}
    segments = {part for value in strings for part in value.split("/") if part}
    return Reader(text, frozenset(patterns), frozenset(segments))


def _specific(pattern: str) -> bool:
    """Whether the file-name part of ``pattern`` names a file without a telling directory."""
    literal = re.sub(r"\[.\]", "x", pattern.rsplit("/", 1)[-1]).replace("*", "").replace("?", "")
    stem = literal.rsplit(".", 1)[0] if "." in literal else literal
    return len(re.findall(r"[A-Za-z0-9]", stem)) >= _SPECIFIC


@dataclass
class Readers:
    """Each unit module's :class:`Reader`, built once, and the basenames at several paths."""

    cache: dict[str, Reader]
    shared: frozenset[str]


def _by_basename(reader: Reader, path: str, shared: frozenset[str]) -> bool:
    """A shared basename (``README.md``) names a nested file only beside one of its directories."""
    *directories, name = path.split("/")
    if name not in reader.text:
        return False
    return name not in shared or not directories or bool(reader.segments.intersection(directories))


def names(reader: Reader, path: str, rare: frozenset[str], shared: frozenset[str]) -> bool:
    """Whether ``reader`` names ``path``; ``rare``, ``shared``: see _named_by and Readers."""
    name = path.rsplit("/", 1)[-1]
    if _by_basename(reader, path, shared):
        return True
    near = bool(reader.segments & rare)
    for pattern in reader.patterns:
        hit = fnmatchcase(path, f"*{pattern}") if "/" in pattern else fnmatchcase(name, pattern)
        if hit and (near or _specific(pattern)):
            return True
    return False


def shared_basenames(root: Path) -> frozenset[str]:
    """Basenames at two or more paths: tracked ones in a repository, else every file under root."""
    listed = _git(root, "ls-files")
    paths = listed.splitlines() if listed is not None else _walk(root)
    seen: dict[str, int] = {}
    for path in paths:
        name = path.rsplit("/", 1)[-1]
        seen[name] = seen.get(name, 0) + 1
    return frozenset(name for name, count in seen.items() if count > 1)


def _walk(root: Path) -> list[str]:
    found = (p.relative_to(root) for p in root.rglob("*") if p.is_file())
    return [p.as_posix() for p in found if not any(part.startswith(".") for part in p.parts)]


def _named_by(root: Path, graph: Graph, path: str, readers: Readers) -> set[str]:
    """The test files that name ``path``, directly or through a unit helper they import."""
    modules = {module: file for module, file in graph.files.items() if file.startswith(UNIT)}
    cache = readers.cache
    for file in modules.values():
        if file not in cache:
            cache[file] = reader_of((root / file).read_text(encoding="utf-8"))
    directories = path.split("/")[:-1]
    counts = {d: sum(d in cache[file].segments for file in modules.values()) for d in directories}
    rare = frozenset(d for d, count in counts.items() if count < _RARE)
    named = {m for m, file in modules.items() if names(cache[file], path, rare, readers.shared)}
    reached = reverse_closure(graph.imports, named)
    return {file for module, file in modules.items() if module in reached and _is_test_file(file)}


def _selection(root: Path, graph: Graph, changed: list[str]) -> tuple[set[str], list[str]]:
    """The selected test files, and the paths elsewhere that selected none."""
    seeds = {seed for seed in map(seed_module, changed) if seed is not None}
    reached = reverse_closure(graph.imports, seeds)
    tests = {path for module, path in graph.files.items() if module in reached}
    tests = {path for path in tests if _is_test_file(path)}
    tests |= {path for path in changed if _is_test_file(path) and (root / path).is_file()}
    elsewhere = [p for p in changed if not p.startswith((SRC, UNIT))]
    readers = Readers({}, shared_basenames(root) if elsewhere else frozenset())
    unmapped: list[str] = []
    for path in elsewhere:
        named = _named_by(root, graph, path, readers)
        tests |= named
        if not named and path.endswith(".py") and not path.startswith(NON_UNIT_TESTS):
            unmapped.append(path)
    return tests, unmapped


def unreached_helpers(root: Path, graph: Graph, changed: list[str]) -> list[str]:
    """Changed unit helper modules that no unit test reaches through the import graph."""
    unreached = []
    for path in changed:
        module = module_name(path)
        if module is None or not path.startswith(UNIT) or _is_test_file(path):
            continue
        if not (root / path).is_file():
            continue
        reached = reverse_closure(graph.imports, {module})
        if not any(_is_test_file(graph.files[m]) for m in reached if m in graph.files):
            unreached.append(path)
    return unreached


def _full(changed: list[str], reason: str) -> Scope:
    return Scope(full=reason, tests=(), changed=len(changed), python_changed=True)


def compute_scope(root: Path, changed: list[str]) -> Scope:
    """The test files a set of changed repo-relative paths reaches, or why it is everything."""
    reasons = [reason for reason in map(full_trigger, changed) if reason is not None]
    if reasons:
        return _full(changed, reasons[0])
    graph = build_graph(root)
    broken = sorted(path for path in graph.broken & set(changed) if path.startswith(SRC))
    if broken:
        return _full(changed, f"{broken[0]} does not parse")
    tests, unmapped = _selection(root, graph, changed)
    if unmapped:
        return _full(changed, f"no unit test names {unmapped[0]}")
    lonely = unreached_helpers(root, graph, changed)
    if lonely:
        return _full(changed, f"no unit test imports {lonely[0]}")
    python_changed = any(path.endswith(".py") for path in changed)
    if not tests and any(path.startswith(SRC) for path in changed):
        return _full(changed, "no unit test imports the changed source")
    return Scope(None, tuple(sorted(tests)), len(changed), python_changed)


ALWAYS_RUN = Path("scripts/quality/always_run.txt")


def always_run(root: Path) -> tuple[str, ...]:
    """The repository-wide unit test files fast-ci adds to any non-docs scope (D10)."""
    lines = (root / ALWAYS_RUN).read_text(encoding="utf-8").splitlines()
    return tuple(line.strip() for line in lines if line.strip() and not line.startswith("#"))


def docs_only(changed: Iterable[str]) -> bool:
    """Whether every changed path is documentation, which no test reads as code."""
    paths = list(changed)
    return bool(paths) and all(p.endswith(".md") or p.startswith("docs/") for p in paths)


def _git(root: Path, *args: str) -> str | None:
    try:
        result = subprocess.run(  # noqa: S603 -- list argv, no shell
            [_GIT, *args],
            cwd=root,
            check=True,
            text=True,
            capture_output=True,
            timeout=_GIT_TIMEOUT,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip()


def diff_base(root: Path, env: Mapping[str, str]) -> str | None:
    """pre-commit's from-ref, unless absent or all zeros (a branch new on the remote)."""
    from_ref = env.get("PRE_COMMIT_FROM_REF", "")
    if from_ref and from_ref.strip("0"):
        return from_ref
    return _git(root, "merge-base", "HEAD", "origin/main")


def changed_paths(root: Path, env: Mapping[str, str]) -> list[str] | None:
    """The paths the push changes, or None when git cannot say."""
    base = diff_base(root, env)
    head = env.get("PRE_COMMIT_TO_REF") or "HEAD"
    if base is None:
        return None
    out = _git(root, "diff", "--name-only", "--no-renames", f"{base}...{head}")
    return None if out is None else [line for line in out.splitlines() if line]


def scope_for_push(root: Path, env: Mapping[str, str]) -> Scope:
    if env.get("VERIFY_DEEP_FULL") == "1":
        return _full([], "VERIFY_DEEP_FULL=1")
    changed = changed_paths(root, env)
    if changed is None:
        return _full([], "git could not list the changed paths")
    return compute_scope(root, changed)


if __name__ == "__main__":
    print(scope_for_push(Path(__file__).resolve().parents[2], os.environ))
