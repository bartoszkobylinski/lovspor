"""JUnit crash evidence must prevent an incomplete suite becoming a verdict."""

from pathlib import Path

from tests.unit.test_codex_tests_timeout import cc


def test_worker_crash_in_error_body_is_a_pipeline_error(tmp_path: Path) -> None:
    report = tmp_path / "junit.xml"
    report.write_text(
        '<testsuites><testsuite><testcase classname="tests.unit.test_a" name="test_a">'
        "<error message=\"setup failed\">worker 'gw2' crashed while running test_a</error>"
        "</testcase></testsuite></testsuites>",
        encoding="utf-8",
    )

    problem = cc.junit_problem(report)
    verdict = cc.classify(
        round_number=1,
        cap=3,
        failures=[cc.TestId("tests/unit/test_a.py", "test_a")],
        added=set(),
        repo=tmp_path,
        pytest_status=1,
        junit_problem=problem,
    )

    assert problem is not None and "worker crashed" in problem
    assert verdict.blocks
    comment = cc.render_comment(verdict, "https://run")
    assert comment.startswith("codex-tests PIPELINE ERROR")
    assert cc.BLOCKED_PHRASE not in comment
