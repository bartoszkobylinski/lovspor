"""Every `not` / `~` mutant mutmut 3.8.0 generates from src/ is valid Python (#1221).

mutmut's ``operator_remove_unary_ops`` replaces ``not x`` with ``x`` and keeps
none of the parentheses written around the ``not`` expression. When those
parentheses are what lets the operand span lines, the mutated file does not
parse, ``create_mutants`` raises ``InvalidGeneratedSyntaxException`` and the
whole night ends as tool_failure: from 2026-11-30 that was
``if (\\n not a\\n <= b\\n ...):`` in forarbeider/github_runner_identity.py.
"""

import ast
from pathlib import Path

import libcst as cst
from libcst.metadata import MetadataWrapper, PositionProvider
from mutmut.mutation.mutators import operator_remove_unary_ops

SRC = Path(__file__).resolve().parents[2] / "src" / "lovspor"


class _ParenthesisedUnary(cst.CSTVisitor):
    METADATA_DEPENDENCIES = (PositionProvider,)

    def __init__(self) -> None:
        self.found: list[tuple[int, cst.UnaryOperation]] = []

    def on_visit(self, node: cst.CSTNode) -> bool:
        if (
            isinstance(node, cst.UnaryOperation)
            and node.lpar
            and isinstance(node.operator, cst.Not | cst.BitInvert)
        ):
            self.found.append((self.get_metadata(PositionProvider, node).start.line, node))
        return True


def _broken_mutants(source: str) -> list[int]:
    """The lines whose unary-removal mutant, as mutmut builds it, does not parse."""
    wrapper = MetadataWrapper(cst.parse_module(source))
    visitor = _ParenthesisedUnary()
    wrapper.visit(visitor)
    broken = []
    for line, node in visitor.found:
        (mutant,) = operator_remove_unary_ops(node)
        try:
            ast.parse(wrapper.module.deep_replace(node, mutant).code)
        except SyntaxError:
            broken.append(line)
    return broken


MULTI_LINE_NOT = "if (\n    not a\n    <= b\n):\n    pass\n"


def test_mutmut_still_drops_the_parentheses_around_a_removed_not() -> None:
    """The assumption this guard rests on; when it fails, mutmut was fixed and
    the guard can go."""
    assert _broken_mutants(MULTI_LINE_NOT) == [2]


def test_a_not_around_parenthesised_operands_gives_a_valid_mutant() -> None:
    assert _broken_mutants("if not (\n    a\n    <= b\n):\n    pass\n") == []


def _has_multi_line_unary(source: str) -> bool:
    """A cheap pre-filter: only a `not`/`~` spanning lines can lose the
    parentheses that hold it together; libcst on all of src/ takes a minute."""
    return any(
        isinstance(node, ast.UnaryOp)
        and isinstance(node.op, ast.Not | ast.Invert)
        and node.end_lineno != node.lineno
        for node in ast.walk(ast.parse(source))
    )


def test_the_pre_filter_sees_the_multi_line_not() -> None:
    assert _has_multi_line_unary(MULTI_LINE_NOT)
    assert not _has_multi_line_unary("if (not a) <= b:\n    pass\n")


def test_no_source_file_makes_mutmut_generate_invalid_syntax() -> None:
    broken = [
        f"{path.relative_to(SRC.parent)}:{line}"
        for path in sorted(SRC.rglob("*.py"))
        if _has_multi_line_unary(text := path.read_text(encoding="utf-8"))
        for line in _broken_mutants(text)
    ]

    assert broken == [], (
        "mutmut 3.8.0 drops the parentheses of a removed `not`/`~`, so these "
        "mutants do not parse and stop the nightly run; write `not (...)` "
        f"around the multi-line operand instead: {broken}"
    )
